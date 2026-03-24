"""
MOS Shared · 项目配置管理器

对话式管理品牌、竞品、平台、关键词等配置。
所有配置变更通过此模块统一入口，保存到 YAML 文件。
"""

import copy
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml
from loguru import logger


class ProjectManager:
    """项目配置管理器"""

    def __init__(self, config_path: str = None):
        if config_path:
            self.config_path = Path(config_path)
        else:
            self.config_path = Path(__file__).parent / "config" / "project_config.yaml"
        self.config = self._load_config()

    def _load_config(self) -> dict:
        if self.config_path.exists():
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def _save_config(self):
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.dump(self.config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
        logger.info(f"📝 配置已保存: {self.config_path}")

    # ========================================
    # 品牌管理
    # ========================================

    def get_brand(self) -> dict:
        return self.config.get("brand", {})

    def update_brand(self, **kwargs) -> dict:
        brand = self.config.setdefault("brand", {})
        for key, value in kwargs.items():
            if value is not None:
                brand[key] = value
        self._save_config()
        return brand

    # ========================================
    # 平台管理
    # ========================================

    def get_platforms(self, enabled_only: bool = True) -> list[dict]:
        platforms = self.config.get("brand", {}).get("platforms", [])
        if enabled_only:
            return [p for p in platforms if p.get("enabled", True)]
        return platforms

    def get_platform_ids(self, enabled_only: bool = True) -> list[str]:
        return [p["id"] for p in self.get_platforms(enabled_only)]

    def enable_platform(self, platform_id: str, enabled: bool = True):
        platforms = self.config.get("brand", {}).get("platforms", [])
        for p in platforms:
            if p["id"] == platform_id:
                p["enabled"] = enabled
                self._save_config()
                return

    # ========================================
    # 关键词管理
    # ========================================

    def get_keywords(self, keyword_type: str = "all") -> dict:
        keywords = self.config.get("brand", {}).get("keywords", {})
        if keyword_type == "primary":
            return {"primary": keywords.get("primary", [])}
        elif keyword_type == "secondary":
            return {"secondary": keywords.get("secondary", [])}
        return keywords

    def add_keyword(self, keyword: str, keyword_type: str = "secondary"):
        keywords = self.config.setdefault("brand", {}).setdefault("keywords", {})
        kw_list = keywords.setdefault(keyword_type, [])
        if keyword not in kw_list:
            kw_list.append(keyword)
            self._save_config()

    def remove_keyword(self, keyword: str):
        keywords = self.config.get("brand", {}).get("keywords", {})
        for kw_type, kw_list in keywords.items():
            if keyword in kw_list:
                kw_list.remove(keyword)
                self._save_config()
                return

    # ========================================
    # 竞品管理
    # ========================================

    def get_competitors(self, include_auto: bool = False) -> list[dict]:
        return self.config.get("competitors", {}).get("tracked", []) or []

    def add_competitor(self, name: str, platforms: list[str],
                       keywords: list[str] = None, priority: str = "normal",
                       source: str = "user") -> dict:
        competitors = self.config.setdefault("competitors", {})
        tracked = competitors.setdefault("tracked", [])
        for comp in tracked:
            if comp["name"] == name:
                comp["platforms"] = platforms
                if keywords:
                    comp["keywords"] = keywords
                comp["priority"] = priority
                self._save_config()
                return comp
        new_comp = {
            "name": name, "platforms": platforms,
            "keywords": keywords or [name], "priority": priority,
            "added_by": source, "added_at": datetime.now().strftime("%Y-%m-%d"),
        }
        tracked.append(new_comp)
        self._save_config()
        return new_comp

    def remove_competitor(self, name: str) -> bool:
        tracked = self.config.get("competitors", {}).get("tracked", [])
        for i, comp in enumerate(tracked):
            if comp["name"] == name:
                tracked.pop(i)
                self._save_config()
                return True
        return False

    # ========================================
    # AI 搜索配置
    # ========================================

    def get_ai_search_config(self) -> dict:
        return self.config.get("ai_search", {})

    def add_test_query(self, query: str):
        ai_search = self.config.setdefault("ai_search", {})
        queries = ai_search.setdefault("test_queries", [])
        if query not in queries:
            queries.append(query)
            self._save_config()

    # ========================================
    # 监控配置
    # ========================================

    def get_monitoring_config(self) -> dict:
        return self.config.get("monitoring", {})

    # ========================================
    # 导出
    # ========================================

    def get_full_config(self) -> dict:
        return copy.deepcopy(self.config)

    def get_summary(self) -> str:
        brand = self.get_brand()
        platforms = self.get_platforms()
        competitors = self.get_competitors()
        keywords = self.get_keywords()
        lines = [
            f"📋 MOS 项目配置",
            f"  品牌: {brand.get('name', 'N/A')}",
            f"  平台: {', '.join(p['name'] for p in platforms)}",
            f"  核心关键词: {', '.join(keywords.get('primary', [])[:5])}",
            f"  竞品: {len(competitors)} 个",
        ]
        return "\n".join(lines)
