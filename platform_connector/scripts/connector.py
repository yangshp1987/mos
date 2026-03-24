"""
MOS Platform Connector · 统一连接管理器（薄封装层）

简化后的连接管理器，仅负责：
1. 根据平台 Tier 判断使用 web-access 还是 API
2. 管理 API 客户端连接状态
3. 提供统一的平台连接状态查询

浏览器自动化能力由 web-access skill 提供，不再自建 WebDriver。
"""

import time
from pathlib import Path
from typing import Optional

import yaml
from loguru import logger


class PlatformConnector:
    """统一平台连接管理器（薄封装层）"""

    # 平台 Tier 配置
    PLATFORM_TIERS = {
        "zhihu": {"tier": 1, "read": "web", "write": "web"},
        "xiaohongshu": {"tier": 1, "read": "web", "write": "web"},
        "wechat": {"tier": 2, "read": "web", "write": "api"},
        "douyin": {"tier": 2, "read": "web", "write": "api"},
        "channels": {"tier": 2, "read": "web", "write": "api"},
        "twitter": {"tier": 3, "read": "api", "write": "api"},
        "youtube": {"tier": 3, "read": "api", "write": "api"},
    }

    def __init__(self, config_dir: str = None):
        """
        Args:
            config_dir: 配置目录（含 selectors/ 和 api/）
        """
        self.config_dir = Path(config_dir) if config_dir else Path(__file__).parent.parent / "config"

        # API 客户端实例（延迟初始化）
        self._api_client = None

    def get_platform_tier(self, platform: str) -> dict:
        """获取平台的 Tier 信息和读写方式"""
        return self.PLATFORM_TIERS.get(platform, {"tier": 1, "read": "web", "write": "web"})

    def should_use_web(self, platform: str, operation: str = "read") -> bool:
        """判断指定操作是否应使用 web-access skill"""
        tier_info = self.get_platform_tier(platform)
        return tier_info.get(operation, "web") == "web"

    def should_use_api(self, platform: str, operation: str = "write") -> bool:
        """判断指定操作是否应使用 API"""
        tier_info = self.get_platform_tier(platform)
        return tier_info.get(operation, "web") == "api"

    def get_api_client(self):
        """获取 API 客户端实例"""
        if self._api_client is None:
            from .api_client import APIClient
            self._api_client = APIClient(self.config_dir)
        return self._api_client

    def load_selectors(self, platform: str) -> dict:
        """加载平台 CSS/XPath 选择器配置"""
        selector_path = self.config_dir / "selectors" / f"{platform}.yaml"
        if selector_path.exists():
            with open(selector_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def get_status_summary(self) -> dict:
        """获取所有平台的连接方式概览"""
        status = {}
        for platform, tier_info in self.PLATFORM_TIERS.items():
            status[platform] = {
                "tier": tier_info["tier"],
                "read_method": tier_info["read"],
                "write_method": tier_info["write"],
                "description": self._tier_description(tier_info["tier"]),
            }
        return status

    def _tier_description(self, tier: int) -> str:
        """Tier 描述"""
        return {
            1: "web-access skill 驱动（纯浏览器自动化）",
            2: "API 优先 + web-access 兜底",
            3: "纯 API",
        }.get(tier, "未知")
