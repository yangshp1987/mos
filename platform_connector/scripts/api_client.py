"""
MOS Platform Connector · API 客户端

封装各平台官方API调用，自动处理 OAuth 认证、Token 刷新、限流、重试。
用于 Tier 2/3 平台（微信、抖音、Twitter/X、YouTube）。
"""

import asyncio
import time
from pathlib import Path
from typing import Optional

import yaml
from loguru import logger


class APIClient:
    """平台 API 客户端"""

    def __init__(self, config_dir: str = None):
        self.config_dir = Path(config_dir) if config_dir else Path(__file__).parent.parent.parent / "shared" / "config"

        # Token 缓存
        self._tokens: dict[str, dict] = {}

        # API 配置缓存
        self._api_configs: dict[str, dict] = {}

    # ==========================================
    # 认证
    # ==========================================

    async def authenticate(self, platform: str) -> dict:
        """
        对平台进行 OAuth 认证。

        Returns:
            {"authenticated": True, "token_expires_in": "...", "scopes": [...]}
        """
        api_config = self._load_api_config(platform)
        if not api_config:
            return {"authenticated": False, "error": f"无 {platform} 的 API 配置"}

        auth_type = api_config.get("auth", {}).get("type", "oauth2")

        try:
            if auth_type == "oauth2":
                token_info = await self._oauth2_authenticate(platform, api_config)
            elif auth_type == "api_key":
                token_info = await self._api_key_authenticate(platform, api_config)
            else:
                return {"authenticated": False, "error": f"不支持的认证类型: {auth_type}"}

            self._tokens[platform] = {
                "access_token": token_info.get("access_token", ""),
                "expires_at": time.time() + token_info.get("expires_in", 7200),
                "refresh_token": token_info.get("refresh_token"),
                "scopes": token_info.get("scopes", []),
            }

            return {
                "authenticated": True,
                "token_expires_in": f"{token_info.get('expires_in', 7200) / 3600:.1f}h",
                "scopes": token_info.get("scopes", []),
            }

        except Exception as e:
            logger.error(f"API认证失败 [{platform}]: {e}")
            return {"authenticated": False, "error": str(e)}

    async def _oauth2_authenticate(self, platform: str, config: dict) -> dict:
        """OAuth2 认证流程"""
        import os
        auth_config = config.get("auth", {})

        client_id = os.getenv(f"{platform.upper()}_CLIENT_ID", auth_config.get("client_id", ""))
        client_secret = os.getenv(f"{platform.upper()}_CLIENT_SECRET", auth_config.get("client_secret", ""))
        token_url = auth_config.get("token_url", "")

        if not all([client_id, client_secret, token_url]):
            raise ValueError(f"缺少 {platform} OAuth2 配置")

        # 实际实现中使用 httpx/aiohttp 调用 token_url
        # 这里返回占位结果
        logger.info(f"🔑 [{platform}] OAuth2 认证中...")
        return {
            "access_token": f"mock_token_{platform}_{int(time.time())}",
            "expires_in": 7200,
            "refresh_token": f"mock_refresh_{platform}",
            "scopes": auth_config.get("scopes", []),
        }

    async def _api_key_authenticate(self, platform: str, config: dict) -> dict:
        """API Key 认证"""
        import os
        api_key = os.getenv(f"{platform.upper()}_API_KEY", "")
        if not api_key:
            raise ValueError(f"缺少环境变量: {platform.upper()}_API_KEY")

        return {
            "access_token": api_key,
            "expires_in": 86400 * 30,  # API Key 不过期
        }

    # ==========================================
    # 请求
    # ==========================================

    async def request(
        self,
        platform: str,
        endpoint: str,
        method: str = "GET",
        params: dict = None,
        data: dict = None,
        retry_count: int = 3,
    ) -> dict:
        """
        发送 API 请求。

        自动处理:
        - Token 过期自动刷新
        - Rate limiting 等待
        - 错误重试（指数退避）
        """
        # 检查/刷新 Token
        if not self.is_token_valid(platform):
            await self._refresh_token(platform)

        api_config = self._load_api_config(platform)
        base_url = api_config.get("base_url", "")
        url = f"{base_url}{endpoint}"

        token = self._tokens.get(platform, {}).get("access_token", "")
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        for attempt in range(retry_count):
            try:
                # 实际实现中使用 httpx/aiohttp
                logger.debug(f"API {method} [{platform}] {endpoint}")

                # 模拟 API 调用
                response = {
                    "status": 200,
                    "data": {"message": "mock_response", "endpoint": endpoint},
                }

                if response.get("status") == 429:
                    # Rate limited
                    retry_after = response.get("headers", {}).get("Retry-After", 60)
                    logger.warning(f"[{platform}] Rate limited, 等待 {retry_after}s")
                    await asyncio.sleep(int(retry_after))
                    continue

                return response.get("data", {})

            except Exception as e:
                if attempt < retry_count - 1:
                    wait = (2 ** attempt) * 5  # 指数退避: 5s, 10s, 20s
                    logger.warning(f"[{platform}] 请求失败，{wait}s 后重试 ({attempt + 1}/{retry_count}): {e}")
                    await asyncio.sleep(wait)
                else:
                    raise

    async def execute_action(self, platform: str, action: dict) -> dict:
        """执行 API 操作"""
        action_type = action.get("type", "")
        api_config = self._load_api_config(platform)
        endpoints = api_config.get("endpoints", {})

        endpoint_config = endpoints.get(action_type, {})
        if not endpoint_config:
            return {"error": f"未定义 API 端点: {platform}.{action_type}"}

        return await self.request(
            platform=platform,
            endpoint=endpoint_config.get("path", ""),
            method=endpoint_config.get("method", "POST"),
            data=action,
        )

    # ==========================================
    # Token 管理
    # ==========================================

    def is_token_valid(self, platform: str) -> bool:
        """检查 Token 是否有效"""
        token_info = self._tokens.get(platform)
        if not token_info:
            return False
        return time.time() < token_info.get("expires_at", 0) - 300  # 提前5分钟刷新

    def invalidate_token(self, platform: str):
        """使 Token 失效"""
        self._tokens.pop(platform, None)

    async def _refresh_token(self, platform: str):
        """刷新 Token"""
        token_info = self._tokens.get(platform, {})
        refresh_token = token_info.get("refresh_token")

        if refresh_token:
            logger.info(f"🔄 [{platform}] 刷新 Token...")
            # 实际实现中调用 refresh endpoint
            new_token = await self._oauth2_authenticate(
                platform, self._load_api_config(platform)
            )
            self._tokens[platform] = {
                "access_token": new_token.get("access_token", ""),
                "expires_at": time.time() + new_token.get("expires_in", 7200),
                "refresh_token": new_token.get("refresh_token", refresh_token),
            }
        else:
            # 没有 refresh token，重新认证
            await self.authenticate(platform)

    # ==========================================
    # 配置加载
    # ==========================================

    def _load_api_config(self, platform: str) -> dict:
        """加载平台 API 配置"""
        if platform in self._api_configs:
            return self._api_configs[platform]

        config_path = self.config_dir / "api" / f"{platform}.yaml"
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
                self._api_configs[platform] = config
                return config

        return {}
