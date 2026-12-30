"""
AI Novel Agent - Chroma 记忆系统
使用向量数据库存储和检索小说创作上下文
"""

import os
import uuid
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from datetime import datetime
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("memory.memory")


# ChromaDB
import chromadb
from chromadb.config import Settings


def _new_memory_id(work_id: str, memory_type: str, suffix: str = "") -> str:
    """生成全局唯一的记忆 ID（时间戳只用于可读性，唯一性靠随机后缀）。"""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    parts = [work_id, memory_type, stamp]
    if suffix:
        parts.append(suffix)
    parts.append(uuid.uuid4().hex[:8])
    return "_".join(str(p) for p in parts)


def _normalize_chapter_id(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """把各种写法的章节标识收敛成 metadata["chapter_id"]（字符串）。

    章节删除/回滚要按章清理向量记忆，只有元数据里带稳定的 chapter_id 才做得到；
    Chroma 的 metadata 只接受标量，所以统一转成字符串。
    """
    for key in ("chapter_id", "chapterId"):
        value = metadata.get(key)
        if value in (None, ""):
            continue
        metadata["chapter_id"] = str(value)
        return metadata
    return metadata


@dataclass
class MemoryEntry:
    """记忆条目"""
    id: str
    work_id: str
    memory_type: str  # role, worldview, timeline, chapter_summary, event, setting
    content: str
    metadata: Dict[str, Any]
    created_at: str


class MemorySystem:
    """
    Chroma 向量记忆系统

    支持的记忆类型：
    - role: 角色设定
    - worldview: 世界观设定
    - timeline: 时间线事件
    - chapter_summary: 章节摘要
    - setting: 其他设定
    - context: 写作上下文（用于检索）
    """

    # 记忆类型定义
    TYPE_ROLE = "role"
    TYPE_WORLDVIEW = "worldview"
    TYPE_TIMELINE = "timeline"
    TYPE_CHAPTER_SUMMARY = "chapter_summary"
    TYPE_SETTING = "setting"
    TYPE_CONTEXT = "context"

    def __init__(self, persist_dir: Optional[str] = None, embedding_config=None):
        """
        初始化记忆系统

        Args:
            persist_dir: 持久化目录，默认为用户数据目录下的 chroma_db
            embedding_config: 可选的嵌入配置（来自 Task 1 embedding.py）
        """
        if persist_dir is None:
            # 使用 Electron userData 目录
            user_data = os.environ.get("ELECTRON_USER_DATA")
            if user_data:
                persist_dir = os.path.join(user_data, "chroma_db")
            else:
                persist_dir = os.path.join(os.path.expanduser("~"), ".ai-novel-agent", "chroma_db")

        os.makedirs(persist_dir, exist_ok=True)

        # 初始化 Chroma 客户端
        self.client = chromadb.PersistentClient(path=persist_dir)

        # 可插拔 embedding：默认本地 all-MiniLM，可切 API（中文）
        from .embedding import build_embedding_function, collection_name_for
        self.embedding_function = build_embedding_function(embedding_config)
        collection_name = collection_name_for(embedding_config)

        # 获取或创建集合 —— 真正把 embedding_function 传入（修掉此前死代码）
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            embedding_function=self.embedding_function,
            metadata={"description": "AI Novel Agent Memory System"},
        )

        _logger.info(f"Initialized ChromaDB at: {persist_dir} (collection={collection_name})")

    def add_memory(
        self,
        work_id: str,
        memory_type: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
        memory_id: Optional[str] = None,
    ) -> str:
        """
        添加记忆条目

        Args:
            work_id: 作品 ID
            memory_type: 记忆类型
            content: 记忆内容
            metadata: 额外元数据
            memory_id: 自定义 ID（可选）

        Returns:
            记忆条目 ID
        """
        if metadata is None:
            metadata = {}

        # 生成 ID
        # 秒级时间戳会让同一秒内写入的同类型记忆 ID 相撞——Chroma 的 add 是
        # upsert 语义，后写的会静默顶掉先写的（一次生成里多条角色记忆常同秒）。
        # 追加随机后缀保证唯一。
        if memory_id is None:
            memory_id = _new_memory_id(work_id, memory_type)

        # 添加元数据
        metadata["work_id"] = work_id
        metadata["memory_type"] = memory_type
        metadata["created_at"] = datetime.now().isoformat()
        _normalize_chapter_id(metadata)

        # 添加到集合
        self.collection.add(
            ids=[memory_id],
            documents=[content],
            metadatas=[metadata],
        )

        _logger.info(f"Added: {memory_id} (type={memory_type})")
        return memory_id

    def add_memories_batch(
        self,
        work_id: str,
        memory_type: str,
        contents: List[str],
        metadatas: Optional[List[Dict[str, Any]]] = None,
    ) -> List[str]:
        """
        批量添加记忆

        Args:
            work_id: 作品 ID
            memory_type: 记忆类型
            contents: 内容列表
            metadatas: 元数据列表

        Returns:
            记忆 ID 列表
        """
        if not contents:
            return []

        # 批内用序号区分，批间靠随机后缀——否则同一秒的两批会整批互相顶掉。
        ids = [_new_memory_id(work_id, memory_type, suffix=str(i)) for i in range(len(contents))]

        if metadatas is None:
            metadatas = [{} for _ in contents]

        for i, meta in enumerate(metadatas):
            meta["work_id"] = work_id
            meta["memory_type"] = memory_type
            meta["created_at"] = datetime.now().isoformat()
            _normalize_chapter_id(meta)

        self.collection.add(
            ids=ids,
            documents=contents,
            metadatas=metadatas,
        )

        _logger.info(f"Added batch: {len(ids)} entries (type={memory_type})")
        return ids

    def search(
        self,
        query: str,
        work_id: Optional[str] = None,
        memory_types: Optional[List[str]] = None,
        n_results: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        语义搜索记忆

        Args:
            query: 查询文本
            work_id: 限定作品 ID（可选）
            memory_types: 限定记忆类型（可选）
            n_results: 返回结果数量

        Returns:
            匹配的记忆列表
        """
        # 构建过滤条件
        where_filter = None
        if work_id or memory_types:
            conditions = []
            if work_id:
                conditions.append({"work_id": work_id})
            if memory_types:
                conditions.append({"memory_type": {"$in": memory_types}})

            if len(conditions) == 1:
                where_filter = conditions[0]
            else:
                where_filter = {"$and": conditions}

        # 执行搜索
        results = self.collection.query(
            query_texts=[query],
            n_results=n_results,
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )

        # 格式化结果
        memories = []
        if results["documents"] and results["documents"][0]:
            for i, doc in enumerate(results["documents"][0]):
                memories.append({
                    "id": results["ids"][0][i],
                    "content": doc,
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else 0,
                })

        return memories

    def get_relevant_context(
        self,
        work_id: str,
        query: str,
        max_tokens: int = 2000,
    ) -> str:
        """
        获取与查询相关的上下文

        Args:
            work_id: 作品 ID
            query: 查询文本
            max_tokens: 最大 token 数（近似）

        Returns:
            格式化的上下文字符串
        """
        # 搜索各类相关记忆
        memories = self.search(
            query=query,
            work_id=work_id,
            n_results=10,
        )

        if not memories:
            return ""

        # 按类型分组
        grouped = {}
        for mem in memories:
            mem_type = mem["metadata"].get("memory_type", "unknown")
            if mem_type not in grouped:
                grouped[mem_type] = []
            grouped[mem_type].append(mem)

        # 格式化输出
        sections = []
        current_length = 0

        type_labels = {
            self.TYPE_ROLE: "相关角色",
            self.TYPE_WORLDVIEW: "世界观设定",
            self.TYPE_TIMELINE: "时间线事件",
            self.TYPE_CHAPTER_SUMMARY: "章节摘要",
            self.TYPE_SETTING: "设定",
            self.TYPE_CONTEXT: "相关上下文",
        }

        for mem_type, entries in grouped.items():
            label = type_labels.get(mem_type, mem_type)
            section_content = f"\n【{label}】\n"

            for entry in entries:
                content = entry["content"]
                # 简单估算 token 数（中文约 1.5 字/token）
                estimated_tokens = len(content) // 1.5

                if current_length + estimated_tokens > max_tokens:
                    break

                section_content += f"- {content}\n"
                current_length += estimated_tokens

            sections.append(section_content)

        return "\n".join(sections)

    def delete_by_work(self, work_id: str) -> int:
        """
        删除指定作品的所有记忆

        Args:
            work_id: 作品 ID

        Returns:
            删除的条目数
        """
        # 先查询所有该作品的记忆
        results = self.collection.get(
            where={"work_id": work_id},
        )

        if not results["ids"]:
            return 0

        # 删除
        self.collection.delete(ids=results["ids"])
        _logger.info(f"Deleted {len(results['ids'])} entries for work: {work_id}")
        return len(results["ids"])

    def delete_by_type(self, work_id: str, memory_type: str) -> int:
        """
        删除指定作品的指定类型记忆

        Args:
            work_id: 作品 ID
            memory_type: 记忆类型

        Returns:
            删除的条目数
        """
        results = self.collection.get(
            where={"$and": [{"work_id": work_id}, {"memory_type": memory_type}]},
        )

        if not results["ids"]:
            return 0

        self.collection.delete(ids=results["ids"])
        _logger.info(f"Deleted {len(results['ids'])} entries for work={work_id}, type={memory_type}")
        return len(results["ids"])

    def delete_by_chapter(self, work_id: str, chapter_id: str) -> int:
        """删除某一章关联的全部记忆（章节删除/版本回滚的级联清理入口）。

        Returns:
            删除的条目数
        """
        if not work_id or not chapter_id:
            return 0

        results = self.collection.get(
            where={"$and": [{"work_id": work_id}, {"chapter_id": str(chapter_id)}]},
        )

        if not results["ids"]:
            return 0

        self.collection.delete(ids=results["ids"])
        _logger.info(
            f"Deleted {len(results['ids'])} entries for work={work_id}, chapter={chapter_id}"
        )
        return len(results["ids"])

    def list_memories(
        self,
        work_id: str,
        memory_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        列出作品的记忆

        Args:
            work_id: 作品 ID
            memory_type: 记忆类型（可选）

        Returns:
            记忆列表
        """
        where_filter = {"work_id": work_id}
        if memory_type:
            where_filter = {"$and": [{"work_id": work_id}, {"memory_type": memory_type}]}

        results = self.collection.get(
            where=where_filter,
            include=["documents", "metadatas"],
        )

        memories = []
        if results["ids"]:
            for i, id_ in enumerate(results["ids"]):
                memories.append({
                    "id": id_,
                    "content": results["documents"][i] if results["documents"] else "",
                    "metadata": results["metadatas"][i] if results["metadatas"] else {},
                })

        return memories

    def update_memory(
        self,
        memory_id: str,
        content: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        更新记忆条目

        Args:
            memory_id: 记忆 ID
            content: 新内容（可选）
            metadata: 新元数据（可选，会合并）

        Returns:
            是否成功
        """
        # 先获取现有数据
        results = self.collection.get(ids=[memory_id], include=["documents", "metadatas"])

        if not results["ids"]:
            return False

        # 更新
        new_content = content if content is not None else results["documents"][0]
        new_metadata = results["metadatas"][0].copy() if results["metadatas"] else {}
        if metadata:
            new_metadata.update(metadata)

        self.collection.update(
            ids=[memory_id],
            documents=[new_content],
            metadatas=[new_metadata],
        )

        _logger.info(f"Updated: {memory_id}")
        return True

    def get_by_metadata(self, filter_dict: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        按元数据字段查询记忆条目。
        用于多层级记忆系统的情景记忆检索。

        Args:
            filter_dict: 元数据过滤条件，如 {"character_id": "主角", "memory_layer": "episodic"}

        Returns:
            匹配的记忆列表
        """
        # 构建 ChromaDB where 条件
        conditions = []
        for k, v in filter_dict.items():
            conditions.append({k: v})

        if len(conditions) == 1:
            where_filter = conditions[0]
        elif len(conditions) > 1:
            where_filter = {"$and": conditions}
        else:
            where_filter = None

        results = self.collection.get(
            where=where_filter,
            include=["documents", "metadatas"],
        )

        memories = []
        if results["ids"]:
            for i, id_ in enumerate(results["ids"]):
                memories.append({
                    "id": id_,
                    "content": results["documents"][i] if results["documents"] else "",
                    "metadata": results["metadatas"][i] if results["metadatas"] else {},
                })

        return memories

    def get_stats(self, work_id: Optional[str] = None) -> Dict[str, Any]:
        """
        获取记忆系统统计信息

        Args:
            work_id: 作品 ID（可选，不传则返回全局统计）

        Returns:
            统计信息
        """
        if work_id:
            results = self.collection.get(where={"work_id": work_id})
            total = len(results["ids"])

            # 按类型统计
            type_counts = {}
            if results["metadatas"]:
                for meta in results["metadatas"]:
                    mem_type = meta.get("memory_type", "unknown")
                    type_counts[mem_type] = type_counts.get(mem_type, 0) + 1

            return {
                "work_id": work_id,
                "total_memories": total,
                "by_type": type_counts,
            }
        else:
            # 全局统计
            count = self.collection.count()
            return {
                "total_memories": count,
            }


# 全局实例
_memory_instance: Optional[MemorySystem] = None


def _load_saved_embedding_config():
    """从已保存的 model-config.json 解析 embedding 配置。

    无配置的调用方（如 /api/memory/list，作品打开时即触发）不应把记忆单例永久
    锁定为本地默认——否则用户配的 embeddingModel 会被静默忽略（审查 Finding 1）。
    这里统一从落盘配置兜底，使任何首个创建者都得到一致的 embedding 配置。
    """
    try:
        from ..core.storage import model_config_file_path, read_file_safe
        from .embedding import embedding_config_from_model_config
        cfg = read_file_safe(model_config_file_path()) or {}
        return embedding_config_from_model_config(cfg)
    except Exception:
        return None


def get_memory_system(persist_dir: Optional[str] = None, embedding_config=None) -> MemorySystem:
    """
    获取记忆系统单例

    Args:
        persist_dir: 持久化目录
        embedding_config: 可选的嵌入配置；缺省时从落盘 model-config.json 解析，
            避免无配置调用方把单例锁定为本地默认（审查 Finding 1）

    Returns:
        MemorySystem 实例
    """
    global _memory_instance
    if _memory_instance is None:
        if embedding_config is None:
            embedding_config = _load_saved_embedding_config()
        _memory_instance = MemorySystem(persist_dir, embedding_config=embedding_config)
    return _memory_instance
