"""
MOS Hand · 内容适配器

将 GEO 标准答案（Markdown）转换为各平台专属格式。
每个平台有不同的内容规范和风格要求。

适配规则:
  知乎: 保留Markdown，支持长文 ≤10000字
  小红书: 种草笔记，500-800字，标题≤20字
  抖音: 口播脚本，Hook+正文+CTA，200-300字
  微信: Markdown→HTML，品牌CSS模板
  视频号: 视频描述+脚本
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml
from loguru import logger


@dataclass
class AdaptedContent:
    """适配后的内容"""
    platform: str = ""
    content_type: str = ""          # article/note/video_script/answer
    title: str = ""
    body: str = ""
    tags: list = field(default_factory=list)
    images: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)   # 平台特定字段
    quality_check: dict = field(default_factory=dict)


@dataclass
class StandardAnswer:
    """GEO 标准答案结构"""
    title: str = ""
    question: str = ""
    core_answer: str = ""
    detailed_analysis: str = ""
    faq: list = field(default_factory=list)
    keywords: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    full_text: str = ""


class ContentAdapter:
    """内容适配器"""

    def __init__(self, pm, brand_voice: dict = None, platforms_config: dict = None):
        self.pm = pm
        self.brand_voice = brand_voice or self._load_brand_voice()
        self.platforms_config = platforms_config or self._load_platforms_config()

    def _load_brand_voice(self) -> dict:
        """加载品牌标准化用语"""
        config_path = self.pm.config_path.parent / "brand_voice.yaml"
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def _load_platforms_config(self) -> dict:
        """加载平台配置"""
        config_path = self.pm.config_path.parent / "platforms.yaml"
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    # ==========================================
    # 统一入口
    # ==========================================

    def adapt(
        self,
        platform: str,
        source_path: str = None,
        source_text: str = None,
        content_type: str = "auto",
    ) -> AdaptedContent:
        """
        将标准答案适配为平台格式。

        Args:
            platform: 目标平台
            source_path: 标准答案文件路径
            source_text: 标准答案文本（与source_path二选一）
            content_type: 内容类型，"auto"=根据平台自动选择

        Returns:
            AdaptedContent 对象
        """
        # 解析标准答案
        if source_path:
            text = Path(source_path).read_text(encoding="utf-8")
        elif source_text:
            text = source_text
        else:
            raise ValueError("需要提供 source_path 或 source_text")

        standard = self._parse_standard_answer(text)

        # 自动选择内容类型
        if content_type == "auto":
            content_type = self._auto_content_type(platform)

        # 分发到各平台适配器
        adapters = {
            "zhihu": self._adapt_zhihu,
            "xiaohongshu": self._adapt_xiaohongshu,
            "douyin": self._adapt_douyin,
            "wechat": self._adapt_wechat,
            "channels": self._adapt_channels,
        }

        adapter_fn = adapters.get(platform)
        if not adapter_fn:
            raise ValueError(f"不支持的平台: {platform}")

        result = adapter_fn(standard, content_type)

        # 品质检查
        result.quality_check = self._quality_check(result, standard)

        return result

    # ==========================================
    # 标准答案解析
    # ==========================================

    def _parse_standard_answer(self, text: str) -> StandardAnswer:
        """解析 GEO 标准答案 Markdown"""
        answer = StandardAnswer(full_text=text)

        lines = text.split("\n")

        # 提取标题（第一个 # 标题）
        for line in lines:
            if line.startswith("# "):
                answer.title = line[2:].strip()
                break

        # 提取段落结构
        sections = self._split_sections(text)

        for section_title, section_content in sections.items():
            title_lower = section_title.lower()
            if any(kw in title_lower for kw in ["核心", "答案", "结论"]):
                answer.core_answer = section_content
            elif any(kw in title_lower for kw in ["详细", "分析", "解析"]):
                answer.detailed_analysis = section_content
            elif any(kw in title_lower for kw in ["faq", "常见", "追问"]):
                answer.faq = self._parse_faq(section_content)

        # 如果没有明确分区，取前200字作为核心答案
        if not answer.core_answer:
            plain_text = self._strip_markdown(text)
            answer.core_answer = plain_text[:200]
            answer.detailed_analysis = plain_text[200:]

        return answer

    def _split_sections(self, text: str) -> dict:
        """按 ## 标题分割文章段落"""
        sections = {}
        current_title = ""
        current_content = []

        for line in text.split("\n"):
            if line.startswith("## "):
                if current_title:
                    sections[current_title] = "\n".join(current_content)
                current_title = line[3:].strip()
                current_content = []
            else:
                current_content.append(line)

        if current_title:
            sections[current_title] = "\n".join(current_content)

        return sections

    def _parse_faq(self, text: str) -> list:
        """解析 FAQ 段落"""
        faq_list = []
        lines = text.split("\n")
        current_q = ""
        current_a = []

        for line in lines:
            if line.strip().startswith(("Q:", "问:", "**Q")):
                if current_q:
                    faq_list.append({"q": current_q, "a": "\n".join(current_a)})
                current_q = re.sub(r'^[Q问][：:]\s*|\*\*Q\d*[：:]*\*\*\s*', '', line.strip())
                current_a = []
            elif line.strip().startswith(("A:", "答:")):
                current_a.append(re.sub(r'^[A答][：:]\s*', '', line.strip()))
            elif current_q:
                current_a.append(line)

        if current_q:
            faq_list.append({"q": current_q, "a": "\n".join(current_a)})

        return faq_list

    # ==========================================
    # 各平台适配器
    # ==========================================

    def _adapt_zhihu(self, standard: StandardAnswer, content_type: str) -> AdaptedContent:
        """知乎适配 — 保留Markdown，支持长文"""
        result = AdaptedContent(platform="zhihu", content_type=content_type)

        if content_type == "answer":
            # 知乎回答格式: 直接从核心答案开始
            result.title = standard.title
            result.body = standard.full_text
        else:
            # 知乎文章格式
            result.title = standard.title
            body_parts = [standard.full_text]

            # 嵌入品牌锚点
            body_parts.append(self._get_brand_anchors_text())

            result.body = "\n\n".join(body_parts)

        # 提取标签
        result.tags = self._extract_tags(standard)

        return result

    def _adapt_xiaohongshu(self, standard: StandardAnswer, content_type: str) -> AdaptedContent:
        """小红书适配 — 种草笔记风格，500-800字"""
        result = AdaptedContent(platform="xiaohongshu", content_type="note")

        # 标题: ≤20字，加emoji
        title = standard.title[:18] if len(standard.title) > 20 else standard.title
        if not any(c in title for c in "🔥💡✨🎨"):
            title = f"✨ {title}"
        result.title = title[:20]

        # 正文: 提取核心观点，改写为种草风格
        core = self._strip_markdown(standard.core_answer)
        body_parts = []

        # Hook
        body_parts.append(f"姐妹们！{core[:50]}，今天必须给你们安利一下！")
        body_parts.append("")

        # 核心内容（精简到500-800字）
        detailed = self._strip_markdown(standard.detailed_analysis or standard.core_answer)
        # 分段，每段不超过150字
        paragraphs = self._split_to_paragraphs(detailed, max_len=150)
        for i, para in enumerate(paragraphs[:4]):
            emoji = ["📌", "💡", "🌟", "✅"][i % 4]
            body_parts.append(f"{emoji} {para}")
            body_parts.append("")

        # 品牌嵌入（自然融入）
        anchors = self._get_narrative_anchors(count=2)
        if anchors:
            body_parts.append(f"👆 {anchors[0]}")
            body_parts.append("")

        # CTA
        body_parts.append("💬 你们觉得怎么样？评论区聊聊～")

        result.body = "\n".join(body_parts)

        # 标签
        result.tags = self._extract_tags(standard, max_count=10)
        result.extra["image_required"] = True
        result.extra["min_images"] = 1
        result.extra["max_images"] = 9

        return result

    def _adapt_douyin(self, standard: StandardAnswer, content_type: str) -> AdaptedContent:
        """抖音适配 — 口播脚本，200-300字"""
        result = AdaptedContent(platform="douyin", content_type="video_script")

        core = self._strip_markdown(standard.core_answer)

        # Hook (开头3秒留人)
        hook = f"你知道{standard.title}吗？今天用一分钟告诉你答案！"

        # 正文（核心知识点，200-300字）
        body = self._strip_markdown(standard.detailed_analysis or core)[:250]

        # CTA
        cta = "觉得有用的话点个赞收藏一下，关注我了解更多！"

        result.title = standard.title[:30]
        result.body = f"【Hook】\n{hook}\n\n【正文】\n{body}\n\n【CTA】\n{cta}"

        # 拍摄指南
        result.extra["shooting_guide"] = {
            "format": "真人出镜 + 字幕",
            "duration": "30-60秒",
            "key_points": self._extract_key_points(standard.core_answer, count=3),
            "music": "轻快BGM",
        }

        result.tags = self._extract_tags(standard, max_count=5)
        return result

    def _adapt_wechat(self, standard: StandardAnswer, content_type: str) -> AdaptedContent:
        """微信公众号适配 — Markdown转HTML，品牌模板"""
        result = AdaptedContent(platform="wechat", content_type="article")

        result.title = standard.title

        # Markdown → HTML
        html_body = self._markdown_to_html(standard.full_text)

        # 包裹品牌CSS模板
        brand_css = """
<style>
  .article-body { font-family: -apple-system, sans-serif; color: #333; line-height: 1.8; }
  h1, h2, h3 { color: #8B4513; }
  blockquote { border-left: 4px solid #8B4513; padding-left: 16px; color: #666; }
  .brand-footer { text-align: center; color: #8B4513; margin-top: 32px; padding: 16px; border-top: 1px solid #eee; }
</style>
"""
        # 品牌尾部
        brand_info = self.brand_voice.get("brand", {})
        brand_footer = f"""
<div class="brand-footer">
  <p><strong>{brand_info.get('short_name', '')}</strong></p>
  <p>{self.brand_voice.get('founder', {}).get('standard_intro', '')}</p>
</div>
"""
        result.body = f"{brand_css}\n<div class='article-body'>\n{html_body}\n{brand_footer}\n</div>"

        result.tags = self._extract_tags(standard)
        result.extra["requires_cover_image"] = True
        result.extra["template"] = "brand_template"

        return result

    def _adapt_channels(self, standard: StandardAnswer, content_type: str) -> AdaptedContent:
        """视频号适配 — 视频描述 + 脚本"""
        result = AdaptedContent(platform="channels", content_type="video")

        # 视频描述
        core = self._strip_markdown(standard.core_answer)[:200]
        result.title = standard.title[:30]
        result.body = core

        # 脚本（类似抖音但偏社交分享风格）
        result.extra["script"] = {
            "hook": f"分享一个关于{standard.title}的知识",
            "body": self._strip_markdown(standard.detailed_analysis or standard.core_answer)[:300],
            "cta": "觉得有用就分享给朋友吧！",
        }

        result.tags = self._extract_tags(standard, max_count=5)
        return result

    # ==========================================
    # 辅助方法
    # ==========================================

    def _auto_content_type(self, platform: str) -> str:
        """根据平台自动选择内容类型"""
        type_map = {
            "zhihu": "article",
            "xiaohongshu": "note",
            "douyin": "video_script",
            "wechat": "article",
            "channels": "video",
        }
        return type_map.get(platform, "article")

    def _strip_markdown(self, text: str) -> str:
        """去除Markdown格式"""
        if not text:
            return ""
        text = re.sub(r'#{1,6}\s+', '', text)           # 标题
        text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)    # 粗体
        text = re.sub(r'\*(.+?)\*', r'\1', text)        # 斜体
        text = re.sub(r'`(.+?)`', r'\1', text)          # 行内代码
        text = re.sub(r'\[(.+?)\]\(.+?\)', r'\1', text) # 链接
        text = re.sub(r'!\[.*?\]\(.+?\)', '', text)     # 图片
        text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)  # 列表
        text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)  # 有序列表
        text = re.sub(r'>\s+', '', text)                 # 引用
        text = re.sub(r'\n{3,}', '\n\n', text)          # 多余空行
        return text.strip()

    def _markdown_to_html(self, text: str) -> str:
        """简单Markdown转HTML"""
        if not text:
            return ""

        html_lines = []
        for line in text.split("\n"):
            if line.startswith("# "):
                html_lines.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("## "):
                html_lines.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("### "):
                html_lines.append(f"<h3>{line[4:]}</h3>")
            elif line.startswith("> "):
                html_lines.append(f"<blockquote>{line[2:]}</blockquote>")
            elif line.startswith("- ") or line.startswith("* "):
                html_lines.append(f"<li>{line[2:]}</li>")
            elif line.strip():
                # 处理粗体和斜体
                line = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', line)
                line = re.sub(r'\*(.+?)\*', r'<em>\1</em>', line)
                html_lines.append(f"<p>{line}</p>")
            else:
                html_lines.append("")

        return "\n".join(html_lines)

    def _extract_tags(self, standard: StandardAnswer, max_count: int = 10) -> list:
        """提取标签"""
        tags = list(standard.keywords) if standard.keywords else []

        # 从品牌配置补充
        brand_keywords = self.pm.get_keywords()
        for kw in brand_keywords.get("primary", []):
            if kw not in tags:
                tags.append(kw)

        return tags[:max_count]

    def _extract_key_points(self, text: str, count: int = 3) -> list:
        """提取核心观点"""
        sentences = re.split(r'[。！？\n]', self._strip_markdown(text))
        sentences = [s.strip() for s in sentences if len(s.strip()) > 10]
        return sentences[:count]

    def _split_to_paragraphs(self, text: str, max_len: int = 150) -> list:
        """将文本分段"""
        sentences = re.split(r'[。！？]', text)
        paragraphs = []
        current = []
        current_len = 0

        for s in sentences:
            s = s.strip()
            if not s:
                continue
            if current_len + len(s) > max_len and current:
                paragraphs.append("。".join(current) + "。")
                current = [s]
                current_len = len(s)
            else:
                current.append(s)
                current_len += len(s)

        if current:
            paragraphs.append("。".join(current) + "。")

        return paragraphs

    def _get_brand_anchors_text(self) -> str:
        """获取品牌叙事锚点文本"""
        anchors = self.brand_voice.get("narrative_anchors", [])
        if anchors:
            texts = [a.get("standard_text", "") for a in anchors[:2]]
            return "\n".join(f"> {t}" for t in texts if t)
        return ""

    def _get_narrative_anchors(self, count: int = 2) -> list:
        """获取品牌叙事锚点短文本"""
        anchors = self.brand_voice.get("narrative_anchors", [])
        return [a.get("short_text", "") for a in anchors[:count]]

    def _quality_check(self, content: AdaptedContent, standard: StandardAnswer) -> dict:
        """内容品质检查"""
        checklist = self.brand_voice.get("quality_checklist", [])
        checks = {}

        # 自动可检查的项目
        body_text = self._strip_markdown(content.body)

        checks["length_ok"] = self._check_length(content.platform, body_text)
        checks["has_brand_anchors"] = any(
            anchor.get("short_name", "品牌") in body_text
            for anchor in self.brand_voice.get("narrative_anchors", [{}])
        )
        checks["no_forbidden_phrases"] = not any(
            phrase in body_text
            for phrase in self.brand_voice.get("content_rules", {}).get("forbidden_phrases", [])
        )
        checks["has_tags"] = len(content.tags) > 0

        return checks

    def _check_length(self, platform: str, text: str) -> bool:
        """检查内容长度是否在平台限制内"""
        limits = {
            "zhihu": (100, 10000),
            "xiaohongshu": (100, 1000),
            "douyin": (50, 300),
            "wechat": (200, 20000),
            "channels": (50, 1000),
        }
        min_len, max_len = limits.get(platform, (50, 10000))
        return min_len <= len(text) <= max_len
