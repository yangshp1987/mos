"""
MOS Brain · 策略引擎

综合 Eye 数据，生成策略方案，管理审批流程。
核心理念: 本模块只准备结构化上下文，推理由 MOS Agent 完成。

策略审批流:
  proposed → approved/rejected → executed → evaluated
"""

import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml
from loguru import logger


class StrategyEngine:
    """策略引擎"""

    def __init__(self, db, pm, strategies_dir: str = None):
        self.db = db
        self.pm = pm
        if strategies_dir:
            self.strategies_dir = Path(strategies_dir)
        else:
            self.strategies_dir = Path(__file__).parent.parent.parent / "strategies"

    # ==========================================
    # 策略分析
    # ==========================================

    async def analyze_all(self) -> dict:
        """
        综合分析，返回结构化上下文供 MOS Agent 推理策略。

        不直接生成策略方案 — 准备数据 + 触发条件，让 Agent 自行推理。

        Returns:
            {
                "health_context": {...},
                "anomaly_context": {...},
                "trend_context": {...},
                "competitor_context": {...},
                "experiment_context": {...},
                "triggered_rules": [...],
                "current_strategies": {...},
            }
        """
        context = {}

        # 1. 健康度上下文
        platforms = self.pm.get_platform_ids()
        health_data = {}
        all_anomalies = []

        for platform in platforms:
            history = self.db.get_health_history(platform, days=14)
            if history:
                latest = history[0]
                health_data[platform] = {
                    "score": latest.get("score", 0),
                    "level": latest.get("level", "unknown"),
                    "history_count": len(history),
                }

                # 收集异常
                anomalies_str = latest.get("anomalies", "[]")
                if isinstance(anomalies_str, str):
                    try:
                        anomalies = json.loads(anomalies_str)
                    except Exception:
                        anomalies = []
                else:
                    anomalies = anomalies_str or []
                all_anomalies.extend(anomalies)

        context["health_context"] = health_data
        context["anomaly_context"] = {
            "total": len(all_anomalies),
            "critical": len([a for a in all_anomalies if a.get("severity") == "red"]),
            "details": all_anomalies,
        }

        # 2. 趋势上下文
        trend_data = {}
        for platform in platforms:
            history = self.db.get_health_history(platform, days=14)
            if len(history) >= 7:
                recent_scores = [h.get("score", 0) for h in history[:7]]
                older_scores = [h.get("score", 0) for h in history[7:14]]
                if recent_scores and older_scores:
                    import statistics
                    trend_data[platform] = {
                        "recent_avg": round(statistics.mean(recent_scores), 1),
                        "older_avg": round(statistics.mean(older_scores), 1),
                        "direction": "improving" if statistics.mean(recent_scores) > statistics.mean(older_scores) else "declining",
                    }
        context["trend_context"] = trend_data

        # 3. 竞品上下文
        competitors = self.pm.get_competitors()
        context["competitor_context"] = {
            "tracked_count": len(competitors),
            "competitors": [c.get("name") for c in competitors],
            "pending_discoveries": len(self.db.get_pending_discoveries()),
        }

        # 4. 实验上下文
        experiments = self.db.get_experiments(status="running")
        context["experiment_context"] = {
            "running_count": len(experiments),
            "experiments": [
                {"id": e.get("experiment_id"), "variable": e.get("variable"), "platform": e.get("platform")}
                for e in experiments
            ],
        }

        # 5. 触发规则检查
        context["triggered_rules"] = self._check_trigger_rules(health_data, all_anomalies)

        # 6. 当前策略配置
        context["current_strategies"] = self._load_all_strategies()

        logger.info(f"🧠 策略分析上下文准备完成: {len(context['triggered_rules'])} 条规则被触发")
        return context

    def _check_trigger_rules(self, health_data: dict, anomalies: list) -> list[dict]:
        """检查策略触发规则"""
        triggered = []

        # 规则1: 任一平台健康度低于40 → 紧急优化
        for platform, data in health_data.items():
            if data.get("score", 100) < 40:
                triggered.append({
                    "rule": "critical_health",
                    "platform": platform,
                    "score": data["score"],
                    "priority": "high",
                    "suggestion": f"{platform} 健康度仅 {data['score']}，需要紧急优化",
                })

        # 规则2: 存在红色异常 → 需要关注
        red_anomalies = [a for a in anomalies if a.get("severity") == "red"]
        if red_anomalies:
            triggered.append({
                "rule": "red_anomaly",
                "count": len(red_anomalies),
                "priority": "high",
                "suggestion": f"存在 {len(red_anomalies)} 个红色异常需要紧急处理",
                "details": red_anomalies,
            })

        # 规则3: 所有平台健康度 >70 → 考虑拓展
        if health_data and all(d.get("score", 0) > 70 for d in health_data.values()):
            triggered.append({
                "rule": "all_healthy",
                "priority": "low",
                "suggestion": "所有平台状态良好，可以考虑拓展新平台或增加发布频率",
            })

        return triggered

    # ==========================================
    # 审批管理
    # ==========================================

    def propose_change(
        self,
        platform: str,
        trigger: str,
        trigger_detail: str,
        before_config: dict,
        after_config: dict,
        health_score_before: float = None,
    ) -> str:
        """
        提交策略变更方案。

        Returns:
            change_id
        """
        change_id = f"sc_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}"

        self.db.save_strategy_change({
            "change_id": change_id,
            "platform": platform,
            "trigger": trigger,
            "trigger_detail": trigger_detail,
            "before_config": before_config,
            "after_config": after_config,
            "health_score_before": health_score_before,
            "status": "proposed",
        })

        logger.info(f"📝 策略方案已提交: {change_id}")
        return change_id

    def approve_change(self, change_id: str):
        """审批通过"""
        self.db.save_strategy_change({
            "change_id": change_id,
            "status": "approved",
        })
        logger.info(f"✅ 策略方案已通过: {change_id}")

    def reject_change(self, change_id: str, feedback: str = ""):
        """审批驳回"""
        self.db.save_strategy_change({
            "change_id": change_id,
            "status": "rejected",
            "trigger_detail": f"驳回原因: {feedback}",
        })
        logger.info(f"❌ 策略方案已驳回: {change_id}")

    def get_pending_proposals(self) -> list[dict]:
        """获取待审批方案"""
        return self.db.get_strategy_changes(status="proposed")

    # ==========================================
    # 策略配置管理
    # ==========================================

    def read_strategy_config(self, strategy_name: str) -> dict:
        """读取策略配置"""
        config_path = self.strategies_dir / f"{strategy_name}.yaml"
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {"error": f"策略文件不存在: {strategy_name}.yaml"}

    def write_strategy_config(self, strategy_name: str, key: str, value) -> dict:
        """
        修改策略参数。

        Args:
            strategy_name: 策略名称
            key: 配置键路径（支持 dot notation: "params.score_threshold_red"）
            value: 新值

        Returns:
            更新后的配置
        """
        config_path = self.strategies_dir / f"{strategy_name}.yaml"
        if not config_path.exists():
            return {"error": f"策略文件不存在: {strategy_name}.yaml"}

        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}

        # 支持 dot notation
        keys = key.split(".")
        current = config
        for k in keys[:-1]:
            if k not in current or not isinstance(current[k], dict):
                current[k] = {}
            current = current[k]
        current[keys[-1]] = value

        with open(config_path, "w", encoding="utf-8") as f:
            yaml.dump(config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

        logger.info(f"📝 策略参数已更新: {strategy_name}.{key} = {value}")
        return config

    def _load_all_strategies(self) -> dict:
        """加载所有策略配置"""
        strategies = {}
        if self.strategies_dir.exists():
            for yaml_file in self.strategies_dir.glob("*.yaml"):
                name = yaml_file.stem
                with open(yaml_file, "r", encoding="utf-8") as f:
                    strategies[name] = yaml.safe_load(f) or {}
        return strategies
