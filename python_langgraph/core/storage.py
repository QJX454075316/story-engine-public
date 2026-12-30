"""
存储层 - JSON 文件持久化
对应原 db.ts
"""

import json
import os
import threading
import uuid
import shutil
import tempfile
from datetime import datetime
from typing import Optional, Dict, Any, List
from pathlib import Path
from .logger import get_logger as _get_logger
_logger = _get_logger("core.storage")



# 默认提供者基础 URL
PROVIDER_DEFAULT_BASES = {
    "openai_compatible": "https://api.openai.com/v1",
    "local_openai_compatible": "http://127.0.0.1:11434/v1",
    "qwen_openai_compatible": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "deepseek_openai_compatible": "https://api.deepseek.com/v1",
    "doubao_openai_compatible": "https://ark.cn-beijing.volces.com/api/v3",
    "zhipu_openai_compatible": "https://open.bigmodel.cn/api/paas/v4",
    "moonshot_openai_compatible": "https://api.moonshot.cn/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
}


# 进程内的每作品写锁。
#
# HTTP handler 跑在 http.server 的线程里，WS handler 跑在事件循环协程里，两者活在
# 同一个 Python 进程、写同一个作品目录。单文件写是原子的（tmp + rename），但
# save_work_to_folder 要按顺序写 6+ 个文件、save_generated_chapter 是"扫目录挑
# 序号再写"的读改写——交叉执行会写出彼此矛盾的目录状态，或让两章抢到同一个序号。
#
# WorkspaceLock（core/workspace_lock.py）解决的是跨进程互斥，且争用时直接抛错，
# 不适合放在这条用户随时触发的热路径上；这里要的是同进程内串行化。
_WORK_WRITE_LOCKS: Dict[str, threading.RLock] = {}
_WORK_WRITE_LOCKS_GUARD = threading.Lock()


def work_write_lock(work_path: str) -> threading.RLock:
    """返回该作品目录的进程内写锁（可重入，同一路径始终同一把）。"""
    try:
        key = str(Path(work_path).expanduser().resolve())
    except OSError:
        key = str(work_path)
    with _WORK_WRITE_LOCKS_GUARD:
        lock = _WORK_WRITE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _WORK_WRITE_LOCKS[key] = lock
        return lock


def uid(prefix: str) -> str:
    """生成唯一 ID"""
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    random_suffix = uuid.uuid4().hex[:6]
    return f"{prefix}_{timestamp}_{random_suffix}"


def get_user_data_dir() -> Path:
    """获取用户数据目录（共享目录）。

    支持 AI_NOVEL_HOME 覆盖：测试用它把配置/最近作品写到临时目录，
    否则每次跑测试都会往用户真实的 ~/.ai-novel-agent 里追加假记录。
    """
    override = os.environ.get("AI_NOVEL_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".ai-novel-agent"


def data_file_path() -> Path:
    """获取数据存储文件路径"""
    return get_user_data_dir() / "novel-store.json"


def model_config_file_path() -> Path:
    """获取模型配置文件路径"""
    return get_user_data_dir() / "model-config.json"


def recent_works_file_path() -> Path:
    """获取最近作品列表文件路径"""
    return get_user_data_dir() / "recent-works.json"


# ========== 作品文件夹管理 ==========

def is_valid_work_folder(work_path: str) -> bool:
    """检查是否是有效的作品文件夹"""
    p = Path(work_path)
    if not p.exists() or not p.is_dir():
        return False
    meta_path = p / ".novel" / "meta.json"
    return meta_path.exists()


def is_empty_folder(work_path: str) -> bool:
    """检查是否是空文件夹"""
    p = Path(work_path)
    if not p.exists():
        return True
    if not p.is_dir():
        return False
    # 忽略隐藏文件
    visible_files = [f for f in p.iterdir() if not f.name.startswith('.')]
    return len(visible_files) == 0


def sanitize_filename(name: str) -> str:
    """清理文件名"""
    import re
    name = re.sub(r'[<>:"/\\|?*]', '_', name)
    return name[:50]


def strip_leading_title(title: str, content: str) -> str:
    """剥离正文首行的重复标题——chapter_content_with_title 的逆运算。

    规则：content 的首个非空行，去掉前导 `#` 与空白后，与 title（strip 后）
    相等 → 删除该行（及其之前的任何空行）以及其后紧随的空行；否则 content
    原样返回。空正文 / 空标题 / 首行非标题一律原样返回。剥离后不残留前导
    空行。

    用于导出/发布等「标题由渲染层单独输出」的场景，避免标题出现两次。
    """
    title = str(title or "").strip()
    content = str(content or "")
    if not title or not content.strip():
        return content

    lines = content.splitlines()
    idx = 0
    while idx < len(lines) and lines[idx].strip() == "":
        idx += 1

    first_line = lines[idx].strip()
    if first_line.startswith("#"):
        first_line = first_line.lstrip("#").strip()
    if first_line != title:
        return content

    j = idx + 1
    while j < len(lines) and lines[j].strip() == "":
        j += 1

    return "\n".join(lines[j:])


def chapter_content_with_title(title: str, content: str) -> str:
    """Ensure chapter body starts with its title without duplicating it."""
    title = str(title or "").strip()
    content = str(content or "")
    if not title or not content.strip():
        return content

    first_line = content.lstrip().splitlines()[0].strip()
    if first_line.startswith("#"):
        first_line = first_line.lstrip("#").strip()
    if first_line == title:
        return content

    return f"{title}\n\n{content}"


def init_work_folder(work_path: str, title: str, genre: str = "其他") -> Dict[str, Any]:
    """初始化作品文件夹"""
    p = Path(work_path)
    p.mkdir(parents=True, exist_ok=True)

    # 创建 .novel 目录
    novel_dir = p / ".novel"
    novel_dir.mkdir(parents=True, exist_ok=True)

    # 创建章节目录
    chapters_dir = p / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)

    # 创建版本目录
    versions_dir = p / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)

    work_id = uid("work")
    now = datetime.now().isoformat()

    # 创建 meta.json
    meta = {
        "id": work_id,
        "title": title or "新作品",
        "genre": genre or "其他",
        "createdAt": now,
        "updatedAt": now,
    }
    _atomic_json_dump(novel_dir / "meta.json", meta, ensure_ascii=False, indent=2)
    _atomic_json_dump(p / "characters.json", {})
    _atomic_json_dump(p / "worldviews.json", {})
    _atomic_json_dump(p / "timelines.json", {})
    _atomic_json_dump(p / "outline.json", {"items": []}, ensure_ascii=False, indent=2)

    work = {
        "id": work_id,
        "title": meta["title"],
        "genre": meta["genre"],
        "chapters": [],
        "volumes": [],
        "versions": [],
        "characters": {},
        "worldviews": {},
        "timelines": {},
        "path": work_path,
    }

    # 添加到最近列表
    add_recent_work(work_path, work)

    return work


def save_chapter(work_path: str, chapter: Dict[str, Any]) -> Path:
    """保存章节，返回写入的文件路径"""
    with work_write_lock(work_path):
        chapters_dir = Path(work_path) / "chapters"
        chapters_dir.mkdir(parents=True, exist_ok=True)

        order = chapter.get("order", 1)
        order_str = str(order).zfill(3)
        safe_title = sanitize_filename(chapter.get("title", "未命名"))
        file_name = f"{order_str}_{safe_title}.json"
        file_path = chapters_dir / file_name

        chapter["updatedAt"] = datetime.now().isoformat()
        if not chapter.get("createdAt"):
            chapter["createdAt"] = chapter["updatedAt"]
        chapter["content"] = chapter_content_with_title(chapter.get("title", "未命名"), chapter.get("content", ""))

        _atomic_json_dump(file_path, chapter, ensure_ascii=False, indent=2)
        return file_path


def load_chapters(work_path: str) -> List[Dict[str, Any]]:
    """加载所有章节"""
    chapters_dir = Path(work_path) / "chapters"
    if not chapters_dir.exists():
        return []

    chapters = []
    for file_path in chapters_dir.glob("*.json"):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                chapter = json.load(f)
                # 确保每个章节都有 volume 字段
                if "volume" not in chapter:
                    chapter["volume"] = "第一卷"
                # 确保每个章节都有 summary 字段
                if "summary" not in chapter:
                    chapter["summary"] = ""
                chapters.append(chapter)
        except Exception as e:
            _logger.error("Failed to load chapter %s: %s", file_path, e)

    # 按 order 排序
    chapters.sort(key=lambda x: x.get("order", 0))
    return chapters


def load_versions(work_path: str) -> List[Dict[str, Any]]:
    """加载所有版本"""
    versions_dir = Path(work_path) / "versions"
    if not versions_dir.exists():
        return []

    versions = []
    for file_path in versions_dir.glob("*.json"):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                version = json.load(f)
                versions.append(version)
        except Exception as e:
            _logger.error("Failed to load version %s: %s", file_path, e)

    # 按创建时间倒序
    versions.sort(key=lambda x: x.get("createdAt", ""), reverse=True)
    return versions


def load_facts(work_path: str) -> Dict[str, Any]:
    """读取事实账本 `.novel/facts.json`（日期/金额/时刻/物件/承诺）。

    账本是独立维护的文件，不参与 ``save_work_to_folder`` 的整体覆写：读不到就是
    「这个作品还没启用数字对账」，返回空 dict，不抛错、不写盘。

    它存在的理由：正文章节是有损的（摘要会截断、跨三章以上的细节进不了上下文），
    每章都在凭记忆重造数字，于是「第 2 章到家十一点四十」和「第 4 章二十三点
    四十七出楼」能同时存在。账本把这些数抽出来单独存一份，供 numeric_drift 对账。
    """
    if not work_path:
        return {}
    path = Path(work_path) / ".novel" / "facts.json"
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        _logger.error("Failed to load facts: %s", e)
        return {}
    if not isinstance(data, dict):
        return {}
    # 兼容 {"facts": {...}} 包一层
    if isinstance(data.get("facts"), dict) and "story_clock" not in data:
        data = data["facts"]
    return data


def load_work_from_folder(work_path: str) -> Optional[Dict[str, Any]]:
    """从文件夹加载作品"""
    if not is_valid_work_folder(work_path):
        return None

    novel_dir = Path(work_path) / ".novel"
    meta_path = novel_dir / "meta.json"

    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)

        # 加载角色
        characters = {}
        characters_path = Path(work_path) / "characters.json"
        if characters_path.exists():
            try:
                with open(characters_path, "r", encoding="utf-8") as f:
                    characters = json.load(f)
            except Exception as e:
                _logger.error("Failed to load characters: %s", e)

        # 加载世界观
        worldviews = {}
        worldviews_path = Path(work_path) / "worldviews.json"
        if worldviews_path.exists():
            try:
                with open(worldviews_path, "r", encoding="utf-8") as f:
                    worldviews = json.load(f)
            except Exception as e:
                _logger.error("Failed to load worldviews: %s", e)

        # 加载时间线
        timelines = {}
        timelines_path = Path(work_path) / "timelines.json"
        if timelines_path.exists():
            try:
                with open(timelines_path, "r", encoding="utf-8") as f:
                    timelines = json.load(f)
            except Exception as e:
                _logger.error("Failed to load timelines: %s", e)

        # 加载大纲
        outline = {"items": []}
        outline_path = Path(work_path) / "outline.json"
        if outline_path.exists():
            try:
                with open(outline_path, "r", encoding="utf-8") as f:
                    outline = json.load(f)
            except Exception as e:
                _logger.error("Failed to load outline: %s", e)

        # 加载章节
        chapters = load_chapters(work_path)

        # 加载版本
        versions = load_versions(work_path)

        # 加载卷（从 meta.json 或从章节中提取）
        volumes = meta.get("volumes", [])
        if not volumes:
            # 从章节中提取卷名
            volume_names = set()
            for ch in chapters:
                if ch.get("volume"):
                    volume_names.add(ch["volume"])
            if volume_names:
                volumes = [{"id": f"vol_{i}", "title": name, "order": i + 1}
                           for i, name in enumerate(sorted(volume_names))]
            else:
                volumes = [{"id": uid("vol"), "title": "第一卷", "order": 1}]

        work = {
            "id": meta.get("id"),
            "title": meta.get("title"),
            "genre": meta.get("genre", "其他"),
            "outline": outline,
            "chapters": chapters,
            "volumes": volumes,
            "versions": versions,
            "characters": characters,
            "worldviews": worldviews,
            "timelines": timelines,
            "facts": load_facts(work_path),
            "path": work_path,
        }

        # 更新最近列表
        add_recent_work(work_path, work)

        return work
    except Exception as e:
        _logger.error("Failed to load work from folder: %s", e)
        return None


def save_work_to_folder(work: Dict[str, Any], work_path: str) -> None:
    """保存作品到文件夹（整次保存对同进程其它写入者串行）。"""
    with work_write_lock(work_path):
        _save_work_to_folder_unlocked(work, work_path)


def _save_work_to_folder_unlocked(work: Dict[str, Any], work_path: str) -> None:
    """保存作品到文件夹"""
    novel_dir = Path(work_path) / ".novel"
    novel_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now().isoformat()

    # 保存 meta.json
    meta = {
        "id": work.get("id"),
        "title": work.get("title"),
        "genre": work.get("genre"),
        "volumes": work.get("volumes", []),
        "updatedAt": now,
    }
    _atomic_json_dump(novel_dir / "meta.json", meta, ensure_ascii=False, indent=2)

    def merge_save_json(file_path: Path, new_data: Any) -> None:
        """合并保存 JSON，如果新数据为空则保留已有数据"""
        if new_data and (isinstance(new_data, dict) and len(new_data) > 0 or
                         isinstance(new_data, list) and len(new_data) > 0):
            _atomic_json_dump(file_path, new_data, ensure_ascii=False, indent=2)
        elif file_path.exists():
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    existing = json.load(f)
            except Exception as e:
                # 读不出来不等于没数据。继续往下写会用 {} 覆盖掉用户的角色/世界观/时间线，
                # 而且是原子写，旧内容一点不剩。
                _logger.error("Refusing to overwrite unreadable %s: %s", file_path.name, e)
                return
            if isinstance(existing, (dict, list)) and len(existing) > 0:
                _logger.info(f"Preserving existing data in {file_path.name}")
                return
            _atomic_json_dump(file_path, new_data if new_data else {}, ensure_ascii=False, indent=2)
        else:
            _atomic_json_dump(file_path, new_data if new_data else {}, ensure_ascii=False, indent=2)

    # 保存角色（合并模式）
    merge_save_json(Path(work_path) / "characters.json", work.get("characters"))

    # 保存世界观（合并模式）
    merge_save_json(Path(work_path) / "worldviews.json", work.get("worldviews"))

    # 保存时间线（合并模式）
    merge_save_json(Path(work_path) / "timelines.json", work.get("timelines"))

    # 保存大纲（合并模式）
    outline_data = work.get("outline")
    outline_path = Path(work_path) / "outline.json"
    if outline_data:
        if isinstance(outline_data, str):
            outline_data = {"items": [], "rawText": outline_data}
        _atomic_json_dump(outline_path, outline_data, ensure_ascii=False, indent=2)
    elif outline_path.exists():
        # 检查已有数据
        try:
            with open(outline_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception as e:
            _logger.error("Refusing to overwrite unreadable outline.json: %s", e)
            existing = None
        if isinstance(existing, dict):
            if existing.get("items") or existing.get("rawText") or existing.get("volumes"):
                _logger.info("Preserving existing outline data")
            else:
                _atomic_json_dump(outline_path, {"items": []}, ensure_ascii=False, indent=2)

    # 保存章节：必须先写全部新文件，再清理陈旧文件。
    # 反过来做会在删除与写入之间留出一个"章节目录为空"的窗口，此时崩溃即全书丢失。
    chapters = work.get("chapters", [])
    chapters_dir = Path(work_path) / "chapters"

    written: set = set()
    for idx, chapter in enumerate(chapters):
        chapter["order"] = idx + 1
        written.add(save_chapter(work_path, chapter).resolve())

    if chapters_dir.exists():
        for old_file in chapters_dir.glob("*.json"):
            if old_file.resolve() in written:
                continue
            # 解析不了的文件不能认定为陈旧——load_chapters 会跳过它，
            # 于是它不在 written 里，删掉就等于永久销毁一章用户稿件。
            try:
                json.loads(old_file.read_text(encoding="utf-8"))
            except Exception as e:
                _logger.error("Keeping unreadable chapter file %s: %s", old_file, e)
                continue
            old_file.unlink()


# ========== 最近作品列表管理 ==========

def read_recent_works_safe() -> List[Dict[str, Any]]:
    """安全读取最近作品列表"""
    try:
        with open(recent_works_file_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("works", [])
    except:
        return []


def write_recent_works(works: List[Dict[str, Any]]) -> None:
    """写入最近作品列表"""
    _atomic_json_dump(recent_works_file_path(), {"works": works}, ensure_ascii=False, indent=2)


def get_recent_works() -> List[Dict[str, Any]]:
    """获取最近作品列表"""
    return read_recent_works_safe()


def add_recent_work(work_path: str, work: Dict[str, Any]) -> None:
    """添加到最近列表"""
    works = read_recent_works_safe()

    # 移除已存在的相同路径
    works = [w for w in works if w.get("path") != work_path]

    # 添加到开头
    meta = {
        "id": work.get("id"),
        "title": work.get("title"),
        "genre": work.get("genre"),
        "path": work_path,
        "lastOpenedAt": datetime.now().isoformat(),
    }
    works.insert(0, meta)

    # 最多保留 20 个
    if len(works) > 20:
        works = works[:20]

    try:
        write_recent_works(works)
    except Exception as e:
        _logger.warning(f"Skipping recent work update: {e}")


def remove_recent_work(work_path: str) -> None:
    """从最近列表移除"""
    works = read_recent_works_safe()
    works = [w for w in works if w.get("path") != work_path]
    try:
        write_recent_works(works)
    except Exception as e:
        _logger.warning(f"Skipping recent work update: {e}")


def has_legacy_data() -> bool:
    """检查是否有旧数据"""
    legacy_path = data_file_path()
    if not legacy_path.exists():
        return False
    try:
        with open(legacy_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return bool(data and (data.get("works") or data.get("title")))
    except:
        return False


def read_legacy_data() -> Optional[Dict[str, Any]]:
    """读取旧数据"""
    try:
        with open(data_file_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return None


def normalize_chapter(ch: Optional[Dict], idx: int = 0) -> Dict[str, Any]:
    """规范化章节数据"""
    if ch is None:
        ch = {}

    return {
        "id": ch.get("id") or uid("c"),
        "title": ch.get("title") or f"第 {idx + 1} 章",
        "content": ch.get("content") or "",
        "summary": ch.get("summary") or "",  # 章节摘要
        "volume": ch.get("volume") or "第一卷",  # 默认归入第一卷
        "order": ch.get("order") or idx + 1,
        "createdAt": ch.get("createdAt") or datetime.now().isoformat(),
        "updatedAt": ch.get("updatedAt") or datetime.now().isoformat(),
    }


def normalize_volume(v: Optional[Dict], idx: int = 0) -> Dict[str, Any]:
    """规范化卷数据"""
    if v is None:
        v = {}

    return {
        "id": v.get("id") or uid("vol"),
        "title": v.get("title") or f"第 {idx + 1} 卷",
        "outline": v.get("outline") or "",  # 卷大纲
        "order": v.get("order") or idx + 1,
    }


def normalize_version(v: Optional[Dict], idx: int = 0) -> Dict[str, Any]:
    """规范化版本数据"""
    if v is None:
        v = {}

    raw_snapshot = v.get("snapshot", {})
    chapters = raw_snapshot.get("chapters", [])
    if isinstance(chapters, list):
        chapters = [normalize_chapter(ch, i) for i, ch in enumerate(chapters)]

    return {
        "id": v.get("id") or uid("v"),
        "label": v.get("label") or f"版本 {idx + 1}",
        "created_at": v.get("createdAt") or datetime.now().isoformat(),
        "snapshot": {
            "roles": raw_snapshot.get("roles", ""),
            "settings": raw_snapshot.get("settings", ""),
            "background": raw_snapshot.get("background", ""),
            "worldview": raw_snapshot.get("worldview", ""),
            "timeview": raw_snapshot.get("timeview", ""),
            "timeline": raw_snapshot.get("timeline", ""),
            "outline": raw_snapshot.get("outline", ""),
            "chapters": chapters,
            "characters": raw_snapshot.get("characters") or {},
            "worldviews": raw_snapshot.get("worldviews") or {},
            "timelines": raw_snapshot.get("timelines") or {},
        },
    }


def normalize_work(work: Optional[Dict], idx: int = 0) -> Dict[str, Any]:
    """规范化作品数据"""
    if work is None:
        work = {}

    chapters = work.get("chapters", [])
    if isinstance(chapters, list):
        chapters = [normalize_chapter(ch, i) for i, ch in enumerate(chapters)]

    versions = work.get("versions", [])
    if isinstance(versions, list):
        versions = [normalize_version(v, i) for i, v in enumerate(versions)]

    volumes = work.get("volumes", [])
    if isinstance(volumes, list) and volumes:
        volumes = [normalize_volume(v, i) for i, v in enumerate(volumes)]
    else:
        # 默认第一卷
        volumes = [{"id": uid("vol"), "title": "第一卷", "order": 1}]

    return {
        "id": work.get("id") or uid("w"),
        "title": work.get("title") or f"作品 {idx + 1}",
        "genre": work.get("genre") or "其他",
        "roles": work.get("roles") or "",
        "settings": work.get("settings") or "",
        "background": work.get("background") or "",
        "worldview": work.get("worldview") or "",
        "timeview": work.get("timeview") or "",
        "timeline": work.get("timeline") or "",
        "outline": work.get("outline") or "",
        "chapters": chapters,
        "volumes": volumes,
        "versions": versions,
        "characters": work.get("characters") or {},
        "worldviews": work.get("worldviews") or {},
        "timelines": work.get("timelines") or {},
    }


def normalize_workspace(raw: Optional[Dict]) -> Dict[str, Any]:
    """规范化工作区数据"""
    if raw is None:
        first = normalize_work({"title": "新作品"}, 0)
        return {"activeWorkId": first["id"], "works": [first]}

    # 兼容旧结构：{ title, chapters, characters, worldviews, timelines, ... }
    if not isinstance(raw.get("works"), list):
        migrated = normalize_work(
            {
                "title": raw.get("title") or "新作品",
                "chapters": raw.get("chapters") or [],
                "roles": raw.get("roles") or "",
                "worldview": raw.get("worldview") or "",
                "timeline": raw.get("timeline") or "",
                "outline": raw.get("outline") or "",
                "characters": raw.get("characters") or {},
                "worldviews": raw.get("worldviews") or {},
                "timelines": raw.get("timelines") or {},
                "versions": raw.get("versions") or [],
            },
            0,
        )
        return {"activeWorkId": migrated["id"], "works": [migrated]}

    works = [normalize_work(w, i) for i, w in enumerate(raw.get("works", []))]
    active_work_id = raw.get("activeWorkId")

    if not any(w["id"] == active_work_id for w in works):
        active_work_id = works[0]["id"] if works else None

    if not works:
        first = normalize_work({"title": "新作品"}, 0)
        return {"activeWorkId": first["id"], "works": [first]}

    return {"activeWorkId": active_work_id, "works": works}


def _atomic_json_dump(path, data, **kwargs) -> None:
    """Atomic JSON write for inline use: write to temp then rename."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, **kwargs)
        os.replace(tmp, str(p))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_file_safe(path: Path) -> Optional[Dict]:
    """安全读取文件"""
    try:
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return None


def write_file(path: Path, data: Dict) -> None:
    """Atomic write: write to temp file then rename to avoid corruption on crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


async def get_novel() -> Dict[str, Any]:
    """获取小说数据"""
    return normalize_workspace(read_file_safe(data_file_path()))


async def set_novel(workspace: Dict[str, Any]) -> None:
    """设置小说数据"""
    # 直接写入，不要再次 normalize（前端已经处理好了）
    write_file(data_file_path(), workspace)


async def append_chapter(title: str, content: str) -> Dict[str, Any]:
    """向当前作品追加章节"""
    ws = normalize_workspace(read_file_safe(data_file_path()))
    work = None
    for w in ws["works"]:
        if w["id"] == ws["activeWorkId"]:
            work = w
            break

    if work is None:
        work = ws["works"][0]

    work["chapters"].append({
        "id": uid("c"),
        "title": title or f"第 {len(work['chapters']) + 1} 章",
        "content": content or "",
    })

    write_file(data_file_path(), ws)
    return ws


class ModelConfig:
    """模型配置类"""

    provider: str
    api_key: str
    base_url: str
    model: str
    chat_path: str
    models_path: str
    anthropic_version: str


async def get_model_config() -> Dict[str, Any]:
    """获取模型配置"""
    cfg = read_file_safe(model_config_file_path()) or {}
    provider = cfg.get("provider") or "openai_compatible"
    chapter_word_min = cfg.get("chapter_word_min", cfg.get("chapterWordMin", 600))
    chapter_word_max = cfg.get("chapter_word_max", cfg.get("chapterWordMax", 1200))
    summary_word_min = cfg.get("summary_word_min", cfg.get("summaryWordMin", 100))
    summary_word_max = cfg.get("summary_word_max", cfg.get("summaryWordMax", 200))

    # Start from the raw config so tuning keys (timeout, max_tokens,
    # temperature, stage_model_profile, novel_budget, ...) pass through —
    # the previous whitelist silently dropped them, so e.g. a configured
    # "timeout" never reached WriterAgent and LLM calls used fallbacks.
    # 密钥优先取环境变量：Electron 侧账号库把凭据加密存在 accounts.json，
    # spawn 本进程时解密后经 AI_NOVEL_API_KEY 注入，model-config.json 里不再保留
    # 明文 apiKey。保留对 cfg["apiKey"] 的读取是为了兼容命令行/测试等无 Electron 场景。
    env_api_key = os.environ.get("AI_NOVEL_API_KEY") or ""
    api_key = env_api_key or cfg.get("apiKey", "")

    return {
        **cfg,
        "provider": provider,
        "apiKey": api_key,
        "baseUrl": cfg.get("baseUrl") or PROVIDER_DEFAULT_BASES.get(
            provider, "https://api.openai.com/v1"
        ),
        "model": cfg.get("model") or "gpt-4o-mini",
        "chatPath": cfg.get("chatPath", ""),
        "modelsPath": cfg.get("modelsPath", ""),
        "anthropicVersion": cfg.get("anthropicVersion") or "2023-06-01",
        "proxy": cfg.get("proxy", ""),
        "style_profile": str(cfg.get("style_profile", cfg.get("styleProfile", "")) or ""),
        # 写作配置（区间）
        "chapter_word_min": chapter_word_min,
        "chapter_word_max": chapter_word_max,
        "summary_word_min": summary_word_min,
        "summary_word_max": summary_word_max,
        "chapterWordMin": chapter_word_min,
        "chapterWordMax": chapter_word_max,
        "summaryWordMin": summary_word_min,
        "summaryWordMax": summary_word_max,
    }


async def set_model_config(cfg: Dict[str, Any]) -> None:
    """设置模型配置"""
    provider = cfg.get("provider") or "openai_compatible"
    chapter_word_min = cfg.get("chapter_word_min", cfg.get("chapterWordMin", 600))
    chapter_word_max = cfg.get("chapter_word_max", cfg.get("chapterWordMax", 1200))
    summary_word_min = cfg.get("summary_word_min", cfg.get("summaryWordMin", 100))
    summary_word_max = cfg.get("summary_word_max", cfg.get("summaryWordMax", 200))

    # 保留白名单之外的用户调优键（planner_mode / stage_model_profile / timeout /
    # novel_budget 等）。此前整体覆盖式写回会把这些键静默冲掉：在 UI 里换一次模型，
    # 手写在 model-config.json 的调优项就全没了。读取侧 get_model_config 已经是
    # **cfg 透传，写入侧必须对齐，否则两边语义不一致。
    existing = read_file_safe(model_config_file_path()) or {}

    write_file(model_config_file_path(), {
        **existing,
        "provider": provider,
        "apiKey": cfg.get("apiKey", ""),
        "baseUrl": cfg.get("baseUrl") or PROVIDER_DEFAULT_BASES.get(
            provider, "https://api.openai.com/v1"
        ),
        "model": cfg.get("model") or "gpt-4o-mini",
        "chatPath": cfg.get("chatPath", ""),
        "modelsPath": cfg.get("modelsPath", ""),
        "anthropicVersion": cfg.get("anthropicVersion") or "2023-06-01",
        "proxy": cfg.get("proxy", ""),
        "style_profile": str(cfg.get("style_profile", cfg.get("styleProfile", "")) or ""),
        # 写作配置（区间）
        "chapter_word_min": chapter_word_min,
        "chapter_word_max": chapter_word_max,
        "summary_word_min": summary_word_min,
        "summary_word_max": summary_word_max,
        "chapterWordMin": chapter_word_min,
        "chapterWordMax": chapter_word_max,
        "summaryWordMin": summary_word_min,
        "summaryWordMax": summary_word_max,
    })


# ========== WorldStateDB 集成 ==========

def get_world_state_db_path() -> Path:
    """获取 WorldStateDB 数据库路径"""
    return get_user_data_dir() / "world_state.db"


def init_world_state_db() -> Any:
    """初始化 WorldStateDB 单例"""
    from ..world.world_state_db import init_world_state_db as _init
    return _init(str(get_world_state_db_path()))


def get_world_state_db() -> Any:
    """获取 WorldStateDB 单例"""
    from ..world.world_state_db import get_world_state_db as _get
    return _get(str(get_world_state_db_path()))


def migrate_work_to_db(work_path: str) -> dict:
    """将作品文件夹 JSON 数据迁移到 WorldStateDB"""
    from ..world.world_state_db import WorldStateDB
    db = WorldStateDB(str(get_world_state_db_path()))
    return db.migrate_from_json(work_path)


# 导出所有函数
__all__ = [
    "get_novel",
    "set_novel",
    "append_chapter",
    "get_model_config",
    "set_model_config",
    # 作品文件夹管理
    "get_recent_works",
    "add_recent_work",
    "remove_recent_work",
    "is_valid_work_folder",
    "is_empty_folder",
    "init_work_folder",
    "load_work_from_folder",
    "save_work_to_folder",
    "has_legacy_data",
    "read_legacy_data",
    "load_chapters",
    "load_versions",
    "save_chapter",
    # WorldStateDB 集成
    "get_world_state_db_path",
    "init_world_state_db",
    "get_world_state_db",
    "migrate_work_to_db",
]
