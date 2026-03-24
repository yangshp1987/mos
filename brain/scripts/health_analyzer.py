"""
MOS Brain · 健康度分析器

对各平台进行加权健康度评分（0-100），检测异常，判断趋势。
权重定义来自 platforms.yaml，可热更新。
数据来源：Eye 采集的原始数据（存储在 SQLite 中）。

评分等级:
  🟢 80-100 = excellent（优秀）
  🟢 60-79  = good（良好）
  🟡 40-59  = warning（警告）
  🔴 0-39   = critical（危险）
"""

import json
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from loguru import logger


@dataclass
class HealthReport:
    """健康度报告"""
    platform: str
    score: float = 0.0
    level: str = "unknown"
    trend: str = "stable"  # up / down / stable
    ai_search_score: float = 0.0
    metric_details: dict = field(default_factory=dict)
    anomalies: list = field(default_factory=list)
    recommendations: list = field(default_factory=list)


class HealthAnalyzer:
    """健康度分析器"""

    # 评分等级
    LEVELS = {
        (80, 101): "excellent",
        (60, 80): "good",
        (40, 60): "warning",
        (0, 40): "critical",
    }

    LEVEL_EMOJI = {
        "excellent": "🟢",
        "good": "🟢",
        "warning": "🟡",
        "critical": "🔴",
        "unknown": "⚪",
    }

    def __init__(self, db, pm, platforms_config: dict = None):
        """
        Args:
            db: DBManager 实例
            pm: ProjectManager 实例
            platforms_config: 平台配置（含权重），None=从默认路径加载
        """
        self.db = db
        self.pm = pm
        self.platforms_config = platforms_config or self._load_platforms_config()

    def _load_platforms_config(self) -> dict:
        """加载平台配置"""
        import yaml
        config_path = self.pm.config_path.parent / "platforms.yaml"
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    # ==========================================
    # 核心分析
    # ==========================================

    def analyze_platform(self, platform: str) -> HealthReport:
        """
        分析单个平台的健康度。

        Args:
            platform: 平台ID

        Returns:
            HealthReport 对象
        """
        report = HealthReport(platform=platform)

        # 获取平台配置（含权重）
        platform_config = self.platforms_config.get("platforms", {}).get(platform, {})
        health_metrics = platform_config.get("health_metrics", {})
        anomaly_rules = platform_config.get("anomaly_rules", [])

        if not health_metrics:
            logger.warning(f"平台 {platform} 无健康度权重配置")
            return report

        # 获取历史数据
        history = self.db.get_health_history(platform, days=30)

        # 计算当前各指标得分
        metric_scores = self._calculate_metric_scores(platform, health_metrics, history)

        # 加权总分
        total_score = 0.0
        for metric_name, metric_config in health_metrics.items():
            weight = metric_config.get("weight", 0)
            score = metric_scores.get(metric_name, {}).get("score", 50)
            total_score += weight * score

        report.score = round(total_score, 1)
        report.level = self._score_to_level(report.score)
        report.metric_details = metric_scores

        # 趋势判断
        report.trend = self._calculate_trend(history)

        # 异常检测
        report.anomalies = self._detect_anomalies(platform, anomaly_rules, history)

        # AI搜索得分（跨平台）
        report.ai_search_score = self._calculate_ai_search_score()

        # 保存快照
        self.db.save_health_snapshot(
            platform=platform,
            metrics=metric_scores,
            score=report.score,
            level=report.level,
            anomalies=report.anomalies,
        )

        emoji = self.LEVEL_EMOJI.get(report.level, "⚪")
        logger.info(f"{emoji} [{platform}] 健康度: {report.score} ({report.level}, {report.trend})")
        return report

    def analyze_all(self) -> dict[str, HealthReport]:
        """分析所有启用平台"""
        platforms = self.pm.get_platform_ids()
        reports = {}
        for platform in platforms:
            reports[platform] = self.analyze_platform(platform)
        return reports

    def get_health_summary(self) -> dict:
        """获取健康度总览"""
        reports = self.analyze_all()
        scores = [r.score for r in reports.values() if r.score > 0]
        overall = statistics.mean(scores) if scores else 0

        all_anomalies = []
        for r in reports.values():
            all_anomalies.extend(r.anomalies)

        return {
            "overall_score": round(overall, 1),
            "platforms": {p: {"score": r.score, "level": r.level, "trend": r.trend}
                         for p, r in reports.items()},
            "ai_search_score": self._calculate_ai_search_score(),
            "total_anomalies": len(all_anomalies),
            "critical_anomalies": len([a for a in all_anomalies if a.get("severity") == "red"]),
        }

    # ==========================================
    # 指标计算
    # ==========================================

    def _calculate_metric_scores(
        self, platform: str, health_metrics: dict, history: list
    ) -> dict:
        """计算各指标得分（0-100）"""
        scores = {}

        for metric_name, metric_config in health_metrics.items():
            # 从历史数据中提取该指标的时序值
            values = self._extract_metric_values(history, metric_name)

            if not values:
                scores[metric_name] = {
                    "score": 50,  # 无数据时给中间分
                    "description": metric_config.get("description", ""),
                    "weight": metric_config.get("weight", 0),
                    "data_points": 0,
                    "note": "数据不足",
                }
                continue

            # 根据指标类型计算得分
            score = self._score_metric(metric_name, values)

            scores[metric_name] = {
                "score": round(score, 1),
                "description": metric_config.get("description", ""),
                "weight": metric_config.get("weight", 0),
                "current_value": values[-1] if values else None,
                "data_points": len(values),
                "trend": self._mini_trend(values),
            }

        return scores

    def _extract_metric_values(self, history: list, metric_name: str) -> list:
        """从历史快照中提取指标时序值"""
        values = []
        for snapshot in reversed(history):  # 时间正序
            metrics_str = snapshot.get("metrics", "{}")
            if isinstance(metrics_str, str):
                try:
                    metrics = json.loads(metrics_str)
                except json.JSONDecodeError:
                    continue
            else:
                metrics = metrics_str or {}

            metric_data = metrics.get(metric_name, {})
            if isinstance(metric_data, dict):
                val = metric_data.get("score") or metric_data.get("value") or metric_data.get("current_value")
            else:
                val = metric_data

            if val is not None:
                try:
                    values.append(float(val))
                except (TypeError, ValueError):
                    pass
        return values

    def _score_metric(self, metric_name: str, values: list) -> float:
        """将指标原始值映射为 0-100 分"""
        if not values:
            return 50.0

        latest = values[-1]

        # 通用映射: 假设原始值已是 0-100 范围
        # 实际使用时，不同指标需要不同的归一化逻辑
        # 这里实现一个基于趋势的评分
        if len(values) >= 3:
            recent_avg = statistics.mean(values[-3:])
            overall_avg = statistics.mean(values)

            # 基础分 = 最新值
            base_score = min(max(latest, 0), 100)

            # 趋势加成/减成
            if recent_avg > overall_avg * 1.1:
                base_score = min(base_score + 5, 100)  # 上升趋势加分
            elif recent_avg < overall_avg * 0.9:
                base_score = max(base_score - 5, 0)  # 下降趋势减分

            return base_score
        else:
            return min(max(latest, 0), 100)

    # ==========================================
    # 趋势分析
    # ==========================================

    def _calculate_trend(self, history: list) -> str:
        """基于近期健康度快照判断趋势"""
        if len(history) < 3:
            return "stable"

        recent_scores = []
        for snapshot in history[:7]:  # 最近7条
            score = snapshot.get("score")
            if score is not None:
                recent_scores.append(float(score))

        if len(recent_scores) < 3:
            return "stable"

        # 简单线性趋势
        recent_avg = statistics.mean(recent_scores[:3])  # 最近3条
        older_avg = statistics.mean(recent_scores[3:] if len(recent_scores) > 3 else recent_scores)

        diff = recent_avg - older_avg
        if diff > 3:
            return "up"
        elif diff < -3:
            return "down"
        return "stable"

    def _mini_trend(self, values: list) -> str:
        """计算指标的迷你趋势"""
        if len(values) < 2:
            return "stable"
        if values[-1] > values[-2] * 1.05:
            return "up"
        elif values[-1] < values[-2] * 0.95:
            return "down"
        return "stable"

    # ==========================================
    # 异常检测
    # ==========================================

    def _detect_anomalies(
        self, platform: str, rules: list, history: list
    ) -> list[dict]:
        """根据规则检测异常"""
        anomalies = []

        for rule in rules:
            metric = rule.get("metric", "")
            condition = rule.get("condition", "")
            severity = rule.get("severity", "yellow")

            try:
                is_anomaly = self._check_anomaly_rule(rule, history)
                if is_anomaly:
                    anomalies.append({
                        "platform": platform,
                        "metric": metric,
                        "condition": condition,
                        "severity": severity,
                        "description": rule.get("description", f"{metric} {condition}"),
                        "detected_at": datetime.now().isoformat(),
                    })
            except Exception as e:
                logger.debug(f"异常规则检测失败 [{platform}] {metric}: {e}")

        return anomalies

    def _check_anomaly_rule(self, rule: dict, history: list) -> bool:
        """检查单条异常规则"""
        condition = rule.get("condition", "")
        threshold = rule.get("threshold", 0)
        metric = rule.get("metric", "")

        values = self._extract_metric_values(history, metric)
        if not values:
            return False

        if condition == "consecutive_drop":
            days = rule.get("days", 3)
            if len(values) < days:
                return False
            # 检查连续 N 天是否都在下降，且总降幅超过 threshold
            recent = values[-days:]
            if recent[0] > 0:
                drop_rate = (recent[0] - recent[-1]) / recent[0]
                return drop_rate > threshold
            return False

        elif condition == "below_threshold":
            return values[-1] < threshold if values else False

        elif condition == "consecutive_below_average":
            count = rule.get("count", 3)
            if len(values) < count + 3:
                return False
            avg = statistics.mean(values[:-count])
            return all(v < avg * threshold for v in values[-count:])

        elif "zero" in condition:
            # 零值异常（如 zero_inclusion_24h）
            return values[-1] == 0 if values else False

        return False

    # ==========================================
    # AI 搜索得分
    # ==========================================

    def _calculate_ai_search_score(self) -> float:
        """计算 AI 搜索引用得分"""
        history = self.db.get_ai_search_history(days=7)
        if not history:
            return 0.0

        total = len(history)
        cited = sum(1 for h in history if h.get("is_cited"))

        citation_rate = cited / total if total > 0 else 0
        # 映射到 0-100 分: 50% 引用率 = 100分
        score = min(citation_rate / 0.5 * 100, 100)
        return round(score, 1)

    # ==========================================
    # 辅助方法
    # ==========================================

    def _score_to_level(self, score: float) -> str:
        """分数映射到等级"""
        for (low, high), level in self.LEVELS.items():
            if low <= score < high:
                return level
        return "unknown"
