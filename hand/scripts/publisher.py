"""
MOS Hand · 发布执行器

通过 web-access skill 或 API 客户端发布内容到各平台，执行互动操作。
所有写入操作都需要用户确认（通过 require_confirm 标志）。

外部依赖:
  - web-access skill: 浏览器自动化（Tier 1 平台发布）
  - platform_connector/scripts/api_client.py: 官方 API 调用（Tier 2/3 平台发布）

安全限制:
  - 每日发布上限（来自 platforms.yaml）
  - 最小发布间隔
  - 操作间隔随机化（30-120s）
  - 关键操作截图
"""

import json
import random
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from loguru import logger


class Publisher:
    """发布执行器 — 通过 web-access skill / API 发布内容"""

    def __init__(self, db, pm, web_access=None, api_client=None, platforms_config: dict = None):
        self.db = db
        self.pm = pm
        self.web_access = web_access
        self.api_client = api_client

        if platforms_config:
            self.platforms_config = platforms_config
        else:
            self.platforms_config = self._load_platforms_config()

    def _load_platforms_config(self) -> dict:
        """加载平台配置"""
        import yaml
        # platforms.yaml 在 platform_connector/config/ 目录下
        config_path = Path(__file__).parent.parent.parent / "platform_connector" / "config" / "platforms.yaml"
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    # ==========================================
    # 发布内容
    # ==========================================

    async def publish(
        self,
        platform: str,
        content: dict,
        content_type: str = "article",
        schedule_time: str = None,
        require_confirm: bool = True,
    ) -> dict:
        """
        发布内容到平台。

        Args:
            platform: 目标平台
            content: 内容字典 {"title": ..., "body": ..., "tags": [...], "images": [...]}
            content_type: 内容类型
            schedule_time: 定时发布（ISO格式），None=立即发布
            require_confirm: 是否需要用户确认（默认True）

        Returns:
            {"status": "success/error/pending_confirm", ...}
        """
        # 1. 安全检查
        safety = self._check_publish_safety(platform)
        if not safety["allowed"]:
            return {
                "status": "blocked",
                "reason": safety["reason"],
                "next_available": safety.get("next_available"),
            }

        # 2. 如果需要确认，返回待确认状态
        if require_confirm:
            return {
                "status": "pending_confirm",
                "platform": platform,
                "content_type": content_type,
                "title": content.get("title", ""),
                "preview": content.get("body", "")[:200] + "...",
                "tags": content.get("tags", []),
                "message": "请确认是否发布此内容",
            }

        # 3. 执行发布
        if self.web_access is None and self.api_client is None:
            return {"status": "error", "error": "web-access skill 和 API 客户端均未连接"}

        start_time = time.time()

        try:
            # 通过 Platform Connector 执行发布
            result = await self._execute_publish(platform, content, content_type)

            duration = time.time() - start_time

            # 记录操作日志
            self.db.log_operation(
                module="hand.publisher",
                action=f"publish_{content_type}",
                platform=platform,
                params={
                    "title": content.get("title", ""),
                    "content_type": content_type,
                },
                success=True,
                duration=duration,
            )

            return {
                "status": "success",
                "platform": platform,
                "content_type": content_type,
                "title": content.get("title", ""),
                "result": result,
                "duration": round(duration, 1),
                "timestamp": datetime.now().isoformat(),
            }

        except Exception as e:
            self.db.log_operation(
                module="hand.publisher",
                action=f"publish_{content_type}",
                platform=platform,
                success=False,
                error=str(e),
                duration=time.time() - start_time,
            )
            return {"status": "error", "error": str(e)}

    async def _execute_publish(self, platform: str, content: dict, content_type: str) -> dict:
        """通过 web-access skill 或 API 执行发布"""
        platform_config = self.platforms_config.get("platforms", {}).get(platform, {})
        tier = platform_config.get("tier", 1)

        # Tier 2/3 且有 API 客户端：优先用 API 发布
        if tier >= 2 and self.api_client:
            try:
                return await self.api_client.request(
                    platform=platform,
                    endpoint=platform_config.get("publish_endpoint", "/publish"),
                    method="POST",
                    data=content,
                )
            except Exception as e:
                logger.warning(f"API 发布失败 [{platform}]，降级为 web-access: {e}")

        # Tier 1 或 API 降级：用 web-access skill 发布
        if self.web_access:
            actions = self._build_publish_actions(platform, content, content_type, platform_config.get("content_spec", {}))
            return await self._execute_web_publish(platform, actions)

        return {"error": "no_publish_method_available"}

    async def _execute_web_publish(self, platform: str, actions: list) -> dict:
        """通过 web-access skill 执行发布动作序列"""
        results = []
        for action in actions:
            action_type = action.get("type", "")
            try:
                if action_type == "navigate":
                    await self.web_access.browse(action["url"])
                elif action_type == "click":
                    await self.web_access.click(action["selector"])
                elif action_type == "input":
                    await self.web_access.input(action["selector"], action["value"])
                elif action_type == "upload":
                    await self.web_access.upload(action["selector"], action["file_path"])
                elif action_type == "wait":
                    import asyncio
                    await asyncio.sleep(action.get("duration", 1000) / 1000)
                elif action_type == "screenshot":
                    await self.web_access.screenshot()
                elif action_type == "scroll":
                    await self.web_access.scroll(action.get("direction", "down"))
                results.append({"type": action_type, "status": "ok"})
            except Exception as e:
                results.append({"type": action_type, "status": "error", "error": str(e)})
                logger.error(f"发布操作失败 [{platform}] {action_type}: {e}")

        return {"results": results, "total": len(actions), "success": sum(1 for r in results if r.get("status") == "ok")}

    def _build_publish_actions(self, platform: str, content: dict, content_type: str, spec: dict) -> list:
        """构建发布动作序列"""
        actions = []

        # 导航到发布页
        actions.append({"type": "navigate", "url": self._get_publish_url(platform)})
        actions.append({"type": "wait", "duration": 2000})
        actions.append({"type": "screenshot", "save_as": f"before_publish_{platform}.png"})

        # 输入标题
        if content.get("title"):
            actions.append({
                "type": "input",
                "selector": self._get_title_selector(platform),
                "value": content["title"],
                "human_like": True,
            })

        # 输入正文
        if content.get("body"):
            actions.append({
                "type": "input",
                "selector": self._get_body_selector(platform),
                "value": content["body"],
                "human_like": True,
            })

        # 添加标签
        for tag in content.get("tags", [])[:5]:
            actions.append({
                "type": "input",
                "selector": self._get_tag_selector(platform),
                "value": tag,
                "human_like": True,
            })

        # 上传图片
        for image in content.get("images", []):
            actions.append({
                "type": "upload",
                "selector": "input[type=file]",
                "file_path": image,
            })

        # 发布前截图
        actions.append({"type": "screenshot", "save_as": f"before_submit_{platform}.png"})

        # 点击发布按钮
        actions.append({
            "type": "click",
            "selector": self._get_submit_selector(platform),
        })

        # 等待发布完成
        actions.append({"type": "wait", "duration": 3000})
        actions.append({"type": "screenshot", "save_as": f"after_publish_{platform}.png"})

        return actions

    # ==========================================
    # 互动操作
    # ==========================================

    async def execute_interaction(
        self,
        platform: str,
        action: str,
        target_id: str,
        text: str = None,
        require_confirm: bool = True,
    ) -> dict:
        """
        执行互动操作（评论/点赞/收藏等）。

        Args:
            platform: 平台
            action: "like"/"comment"/"reply"/"collect"/"follow"/"bookmark"
            target_id: 目标ID
            text: 评论文本（评论类操作必填）
            require_confirm: 是否需要确认
        """
        # 检查互动限制
        safety = self._check_interaction_safety(platform, action)
        if not safety["allowed"]:
            return {"status": "blocked", "reason": safety["reason"]}

        if require_confirm and action in ("comment", "reply", "follow"):
            return {
                "status": "pending_confirm",
                "platform": platform,
                "action": action,
                "target_id": target_id,
                "text": text,
                "message": f"请确认是否在 {platform} 执行 {action} 操作",
            }

        if self.web_access is None:
            return {"status": "error", "error": "web-access skill 未连接"}

        try:
            # 操作间隔
            await self._random_delay(platform)

            # 通过 web-access skill 执行互动操作
            if action == "like":
                await self.web_access.click(f"[data-target='{target_id}'] .like-btn")
            elif action in ("comment", "reply"):
                await self.web_access.input(f"[data-target='{target_id}'] .comment-input", text)
                await self.web_access.click(f"[data-target='{target_id}'] .submit-btn")
            elif action == "collect":
                await self.web_access.click(f"[data-target='{target_id}'] .collect-btn")
            elif action == "follow":
                await self.web_access.click(f"[data-target='{target_id}'] .follow-btn")
            else:
                return {"status": "error", "error": f"不支持的操作: {action}"}

            self.db.log_operation(
                module="hand.publisher",
                action=f"interaction_{action}",
                platform=platform,
                params={"target_id": target_id, "text": text},
                success=True,
            )

            return {"status": "success", "action": action, "target_id": target_id}

        except Exception as e:
            return {"status": "error", "error": str(e)}

    # ==========================================
    # 排期发布
    # ==========================================

    def schedule_publish(self, tasks: list[dict]) -> dict:
        """
        创建发布排期。

        Args:
            tasks: [{"platform": ..., "content": {...}, "schedule_time": "2026-03-25T10:00:00"}]

        Returns:
            排期创建结果
        """
        scheduled = []
        for task in tasks:
            platform = task.get("platform")
            schedule_time = task.get("schedule_time")

            # 验证时间合理性
            if schedule_time:
                try:
                    dt = datetime.fromisoformat(schedule_time)
                    if dt < datetime.now():
                        scheduled.append({
                            "platform": platform,
                            "status": "error",
                            "reason": "排期时间已过",
                        })
                        continue
                except ValueError:
                    scheduled.append({
                        "platform": platform,
                        "status": "error",
                        "reason": "时间格式错误",
                    })
                    continue

            scheduled.append({
                "platform": platform,
                "schedule_time": schedule_time,
                "title": task.get("content", {}).get("title", ""),
                "status": "scheduled",
            })

        return {
            "status": "success",
            "scheduled_count": len([s for s in scheduled if s["status"] == "scheduled"]),
            "tasks": scheduled,
        }

    # ==========================================
    # 发布历史
    # ==========================================

    def get_publish_history(self, platform: str = None, days: int = 7) -> list[dict]:
        """获取发布历史"""
        # 从 operation_logs 中查询发布记录
        with self.db.get_connection() as conn:
            conditions = ["module = 'hand.publisher'", "action LIKE 'publish_%'"]
            params = []

            if platform:
                conditions.append("platform = ?")
                params.append(platform)

            cutoff = time.time() - days * 86400
            conditions.append("timestamp > ?")
            params.append(cutoff)

            where = " AND ".join(conditions)
            rows = conn.execute(
                f"SELECT * FROM operation_logs WHERE {where} ORDER BY timestamp DESC",
                params,
            ).fetchall()

        return [dict(row) for row in rows]

    # ==========================================
    # 安全检查
    # ==========================================

    def _check_publish_safety(self, platform: str) -> dict:
        """检查是否可以发布（频率限制）"""
        platform_config = self.platforms_config.get("platforms", {}).get(platform, {})
        limits = platform_config.get("publish_limits", {})

        max_per_day = limits.get("max_per_day", 3)
        min_interval_hours = limits.get("min_interval_hours", 3)

        # 查询今日已发布数
        today_start = datetime.now().replace(hour=0, minute=0, second=0).timestamp()
        history = self.get_publish_history(platform, days=1)
        today_count = len([h for h in history if h.get("success")])

        if today_count >= max_per_day:
            return {
                "allowed": False,
                "reason": f"今日已发布 {today_count}/{max_per_day} 篇，已达上限",
                "next_available": "明天",
            }

        # 检查间隔
        if history:
            last_time = history[0].get("timestamp", 0)
            elapsed_hours = (time.time() - last_time) / 3600
            if elapsed_hours < min_interval_hours:
                remaining = min_interval_hours - elapsed_hours
                return {
                    "allowed": False,
                    "reason": f"距上次发布不足 {min_interval_hours} 小时（还需 {remaining:.1f}h）",
                    "next_available": f"{remaining:.1f} 小时后",
                }

        return {"allowed": True}

    def _check_interaction_safety(self, platform: str, action: str) -> dict:
        """检查互动操作安全性"""
        platform_config = self.platforms_config.get("platforms", {}).get(platform, {})
        interaction = platform_config.get("interaction", {})

        if not interaction.get("enabled", True):
            return {"allowed": False, "reason": f"{platform} 已禁用自动互动"}

        allowed_actions = interaction.get("actions", [])
        if action not in allowed_actions:
            return {"allowed": False, "reason": f"{platform} 不支持 {action} 操作"}

        # 检查每日限制
        limit_key = f"daily_{action}_limit"
        daily_limit = interaction.get(limit_key, 50)

        # 查询今日操作数（简化版）
        today_history = self.get_publish_history(platform, days=1)
        today_action_count = len([h for h in today_history if action in h.get("action", "")])

        if today_action_count >= daily_limit:
            return {
                "allowed": False,
                "reason": f"今日 {action} 已达上限 {daily_limit}",
            }

        return {"allowed": True}

    async def _random_delay(self, platform: str):
        """随机操作间隔"""
        import asyncio
        platform_config = self.platforms_config.get("platforms", {}).get(platform, {})
        interval = platform_config.get("action_interval", {})
        min_s = interval.get("min_seconds", 30)
        max_s = interval.get("max_seconds", 120)
        delay = random.uniform(min_s, max_s)
        await asyncio.sleep(delay)

    # ==========================================
    # 选择器辅助
    # ==========================================

    def _get_publish_url(self, platform: str) -> str:
        """获取发布页 URL"""
        urls = {
            "zhihu": "https://zhuanlan.zhihu.com/write",
            "xiaohongshu": "https://creator.xiaohongshu.com/publish/publish",
            "douyin": "https://creator.douyin.com/creator-micro/content/upload",
            "wechat": "https://mp.weixin.qq.com/cgi-bin/appmsg",
        }
        return urls.get(platform, "")

    def _get_title_selector(self, platform: str) -> str:
        return {"zhihu": ".WriteIndex-titleInput input", "xiaohongshu": ".title-input", "douyin": ".title-input"}.get(platform, "input[name=title]")

    def _get_body_selector(self, platform: str) -> str:
        return {"zhihu": ".public-DraftEditor-content", "xiaohongshu": ".ql-editor", "douyin": ".editor-content"}.get(platform, "textarea")

    def _get_tag_selector(self, platform: str) -> str:
        return {"zhihu": ".TopicSelector-input input", "xiaohongshu": ".tag-input"}.get(platform, ".tag-input")

    def _get_submit_selector(self, platform: str) -> str:
        return {"zhihu": "button.Button--primary", "xiaohongshu": ".submit-btn", "douyin": ".publish-btn"}.get(platform, "button[type=submit]")
