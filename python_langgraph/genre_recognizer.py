"""
GenreRecognizer — 独立体裁识别层

支持 25+ 种中国网文体裁，与 GenrePluginRegistry 集成。
识别策略: 关键词匹配(免费) + LLM分类(精确)
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Any
from .core.logger import get_logger as _get_logger
_logger = _get_logger("genre_recognizer")



class WebNovelGenre(str, Enum):
    XUANHUAN = "玄幻"
    XIANXIA = "仙侠"
    DUSHI = "都市"
    DUSHI_XIUXIAN = "都市修仙"
    DUSHI_YINENG = "都市异能"
    XUANYI = "悬疑"
    XINGZHEN = "刑侦"
    TUILI = "推理"
    LISHI = "历史"
    SANGUO = "三国"
    WUXIA = "武侠"
    WUXIANLIU = "无限流"
    KESULU = "克苏鲁"
    XI_FANTASY = "西幻"
    KEHAN = "科幻"
    JIJIA = "机甲"
    MOSHI = "末世"
    ZHONGTIAN = "种田"
    QINGXIAOSHUO = "轻小说"
    XIAOYUAN = "校园"
    LIANAI = "恋爱"
    YULEQUAN = "娱乐圈"
    DIANJING = "电竞"
    SHANGYE = "商业"
    GUANCHANG = "官场"
    OTHER = "其他"


@dataclass
class GenreResult:
    primary_genre: WebNovelGenre
    secondary_genres: List[WebNovelGenre] = field(default_factory=list)
    confidence: float = 0.0
    matched_keywords: List[str] = field(default_factory=list)
    genre_plugin_name: Optional[str] = None


# 体裁 → GenrePlugin 映射
GENRE_TO_PLUGIN: Dict[WebNovelGenre, str] = {
    WebNovelGenre.XIANXIA: "xianxia",
    WebNovelGenre.XUANHUAN: "fantasy",
    WebNovelGenre.DUSHI: "romance",
    WebNovelGenre.DUSHI_XIUXIAN: "xianxia",
    WebNovelGenre.DUSHI_YINENG: "xianxia",
    WebNovelGenre.XUANYI: "mystery",
    WebNovelGenre.XINGZHEN: "mystery",
    WebNovelGenre.TUILI: "mystery",
    WebNovelGenre.LISHI: "historical",
    WebNovelGenre.SANGUO: "historical",
    WebNovelGenre.WUXIA: "xianxia",
    WebNovelGenre.WUXIANLIU: "fantasy",
    WebNovelGenre.KESULU: "mystery",
    WebNovelGenre.XI_FANTASY: "fantasy",
    WebNovelGenre.KEHAN: "scifi",
    WebNovelGenre.JIJIA: "scifi",
    WebNovelGenre.MOSHI: "scifi",
    WebNovelGenre.ZHONGTIAN: "historical",
    WebNovelGenre.QINGXIAOSHUO: "romance",
    WebNovelGenre.XIAOYUAN: "romance",
    WebNovelGenre.LIANAI: "romance",
    WebNovelGenre.YULEQUAN: "romance",
    WebNovelGenre.DIANJING: "romance",
    WebNovelGenre.SHANGYE: "romance",
    WebNovelGenre.GUANCHANG: "historical",
}

# 体裁关键词
GENRE_KEYWORDS: Dict[WebNovelGenre, List[str]] = {
    WebNovelGenre.XUANHUAN: ["玄幻", "异界", "斗气", "魔法", "领主"],
    WebNovelGenre.XIANXIA: ["仙侠", "修仙", "修真", "飞升", "渡劫", "金丹", "元婴", "灵气", "法器"],
    WebNovelGenre.DUSHI: ["都市", "现代", "总裁", "校花", "兵王", "神医"],
    WebNovelGenre.DUSHI_XIUXIAN: ["都市修仙", "都市修真", "城市修仙"],
    WebNovelGenre.DUSHI_YINENG: ["都市异能", "超能力", "觉醒"],
    WebNovelGenre.XUANYI: ["悬疑", "疑案", "密室", "不在场证明", "侦探"],
    WebNovelGenre.XINGZHEN: ["刑侦", "刑警", "破案", "法医", "取证"],
    WebNovelGenre.TUILI: ["推理", "本格", "社会派", "诡计", "线索"],
    WebNovelGenre.LISHI: ["历史", "古代", "王朝", "科举", "权谋", "宫斗"],
    WebNovelGenre.SANGUO: ["三国", "诸葛亮", "曹操", "刘备", "赤壁", "蜀汉"],
    WebNovelGenre.WUXIA: ["武侠", "江湖", "内力", "轻功", "剑客", "侠客"],
    WebNovelGenre.WUXIANLIU: ["无限流", "轮回", "副本", "主神"],
    WebNovelGenre.KESULU: ["克苏鲁", "旧日支配者", "不可名状", "疯狂"],
    WebNovelGenre.XI_FANTASY: ["西幻", "奇幻", "精灵", "矮人", "龙", "魔法师", "骑士"],
    WebNovelGenre.KEHAN: ["科幻", "星际", "银河", "AI", "宇宙", "文明"],
    WebNovelGenre.JIJIA: ["机甲", "高达", "外骨骼"],
    WebNovelGenre.MOSHI: ["末世", "丧尸", "末日", "废土", "变异"],
    WebNovelGenre.ZHONGTIAN: ["种田", "农耕", "田园", "基建", "攀科技"],
    WebNovelGenre.QINGXIAOSHUO: ["轻小说", "异世界", "转生", "勇者", "魔王"],
    WebNovelGenre.XIAOYUAN: ["校园", "高中", "大学", "青春"],
    WebNovelGenre.LIANAI: ["恋爱", "爱情", "言情", "甜宠", "虐恋"],
    WebNovelGenre.YULEQUAN: ["娱乐圈", "明星", "偶像", "选秀"],
    WebNovelGenre.DIANJING: ["电竞", "比赛", "战队", "冠军", "MVP"],
    WebNovelGenre.SHANGYE: ["商业", "商战", "职场", "创业"],
    WebNovelGenre.GUANCHANG: ["官场", "政治", "体制", "升迁"],
}


class GenreRecognizer:

    def __init__(self, genre_plugin_registry: Optional[Any] = None):
        self._registry = genre_plugin_registry

    async def recognize(
        self, text: str, context: Optional[Dict[str, Any]] = None,
        model_config: Optional[Dict] = None,
    ) -> GenreResult:
        # 1. 从 context 中获取已设置的 genre
        ctx_genre = (context or {}).get("novel_genre", "")
        if ctx_genre and ctx_genre != "其他":
            kw = self._keyword_match(ctx_genre)
            if kw.confidence > 0:
                self._resolve_plugin(kw)
                return kw

        # 2. 关键词匹配
        kw_result = self._keyword_match(text)
        if kw_result.confidence >= 0.8:
            self._resolve_plugin(kw_result)
            return kw_result

        # 3. LLM 分类 (需要 API key)
        if model_config and model_config.get("api_key") and kw_result.confidence < 0.6:
            try:
                llm_result = await self._llm_classify(text, model_config)
                if llm_result and llm_result.confidence > kw_result.confidence:
                    self._resolve_plugin(llm_result)
                    return llm_result
            except Exception as e:
                _logger.error(f"LLM failed: {e}")

        self._resolve_plugin(kw_result)
        return kw_result

    def _keyword_match(self, text: str) -> GenreResult:
        matched: Dict[WebNovelGenre, int] = {}
        matched_kw: List[str] = []

        for genre, keywords in GENRE_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw in text)
            if score > 0:
                matched[genre] = score
                matched_kw.extend(kw for kw in keywords if kw in text)

        if not matched:
            return GenreResult(primary_genre=WebNovelGenre.OTHER, confidence=0.0)

        primary = max(matched, key=matched.get)
        max_score = matched[primary]
        confidence = min(0.9, max_score / 5.0)
        secondary = [g for g, s in matched.items() if g != primary and s > 1]

        return GenreResult(
            primary_genre=primary, secondary_genres=secondary,
            confidence=confidence, matched_keywords=list(set(matched_kw)),
        )

    async def _llm_classify(self, text: str, model_config: Dict) -> Optional[GenreResult]:
        from .core.llm import complete

        genre_list = "\n".join(f"- {g.value}" for g in WebNovelGenre if g != WebNovelGenre.OTHER)
        system = "你是一个小说体裁分类器。只返回 JSON。"
        user = (
            f"可选体裁：\n{genre_list}\n- 其他\n\n"
            f"用户输入：{text}\n\n"
            f'返回 JSON：{{"primary_genre": "体裁名", "secondary_genres": ["体裁2"], "confidence": 0.85}}\n'
            f"只返回 JSON。"
        )

        response = complete(
            system=system, user=user,
            provider=model_config.get("provider", "openai_compatible"),
            api_key=model_config.get("api_key", ""),
            base_url=model_config.get("base_url", ""),
            model=model_config.get("model", "gpt-4o-mini"),
            temperature=0.1, proxy=model_config.get("proxy", ""),
        )

        import re, json
        json_match = re.search(r'```json\s*([\s\S]*?)\s*```', response)
        raw = json_match.group(1) if json_match else None
        if not raw:
            obj = re.search(r'\{[\s\S]*\}', response)
            raw = obj.group(0) if obj else None
        if not raw:
            return None

        data = json.loads(raw)
        primary_str = data.get("primary_genre", "")
        primary = self._str_to_genre(primary_str)
        secondary = [
            g for s in data.get("secondary_genres", [])
            if (g := self._str_to_genre(s)) != WebNovelGenre.OTHER
        ]
        return GenreResult(
            primary_genre=primary, secondary_genres=secondary,
            confidence=data.get("confidence", 0.5),
        )

    def _str_to_genre(self, name: str) -> WebNovelGenre:
        for g in WebNovelGenre:
            if g.value == name:
                return g
        return WebNovelGenre.OTHER

    def _resolve_plugin(self, result: GenreResult) -> None:
        plugin_name = GENRE_TO_PLUGIN.get(result.primary_genre)
        if plugin_name:
            result.genre_plugin_name = plugin_name
        elif self._registry:
            plugin = self._registry.get(result.primary_genre.value)
            if plugin:
                result.genre_plugin_name = plugin.genre_name

    @staticmethod
    def to_genre_tags(result: GenreResult) -> List[str]:
        tags = [result.primary_genre.value]
        tags.extend(g.value for g in result.secondary_genres)
        return tags
