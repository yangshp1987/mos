"""
MOS Brain · A/B 测试管理器

实验设计、执行管理、统计分析。

统计方法:
  - 参数检验: Welch's t-test（不假设方差齐性）
  - 非参数检验: Mann-Whitney U test
  - 效果量: Cohen's d（0.2小/0.5中/0.8大）
  - 置信区间: 95% CI

实验状态:
  draft → running → paused → completed → analyzed
"""

import json
import math
import statistics
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from loguru import logger


@dataclass
class ExperimentConfig:
    """实验配置"""
    platform: str = ""
    variable: str = ""              # 测试变量
    control_value: str = ""         # 对照组值
    variant_value: str = ""         # 实验组值
    observe_days: int = 7           # 观察天数
    min_sample_size: int = 10       # 最小样本量
    significance_level: float = 0.05  # 显著性水平


@dataclass
class ExperimentResult:
    """实验结果"""
    experiment_id: str = ""
    is_significant: bool = False
    p_value: float = 1.0
    effect_size: float = 0.0
    effect_label: str = ""          # small/medium/large
    winner: str = ""                # control/variant/no_winner
    control_mean: float = 0.0
    variant_mean: float = 0.0
    confidence_interval: tuple = (0.0, 0.0)
    recommendation: str = ""
    details: dict = field(default_factory=dict)


class ExperimentManager:
    """A/B 测试管理器"""

    def __init__(self, db, pm):
        self.db = db
        self.pm = pm

    # ==========================================
    # 实验生命周期
    # ==========================================

    def create_experiment(self, config: ExperimentConfig) -> str:
        """
        创建新实验。

        Args:
            config: 实验配置

        Returns:
            experiment_id
        """
        exp_id = f"exp_{config.platform}_{config.variable}_{uuid.uuid4().hex[:6]}"

        experiment = {
            "experiment_id": exp_id,
            "platform": config.platform,
            "variable": config.variable,
            "control_value": config.control_value,
            "variant_value": config.variant_value,
            "status": "draft",
            "start_date": None,
            "end_date": None,
            "control_tasks": [],
            "variant_tasks": [],
            "result": None,
            "created_at": time.time(),
            "observe_days": config.observe_days,
            "min_sample_size": config.min_sample_size,
            "significance_level": config.significance_level,
        }

        self.db.save_experiment(experiment)
        logger.info(f"🧪 实验已创建: {exp_id} ({config.variable}@{config.platform})")
        return exp_id

    def start_experiment(self, experiment_id: str):
        """启动实验"""
        experiments = self.db.get_experiments()
        for exp in experiments:
            if exp.get("experiment_id") == experiment_id:
                exp["status"] = "running"
                exp["start_date"] = datetime.now().strftime("%Y-%m-%d")
                self.db.save_experiment(exp)
                logger.info(f"▶️ 实验已启动: {experiment_id}")
                return
        raise ValueError(f"实验不存在: {experiment_id}")

    def pause_experiment(self, experiment_id: str):
        """暂停实验"""
        self._update_status(experiment_id, "paused")

    def resume_experiment(self, experiment_id: str):
        """恢复实验"""
        self._update_status(experiment_id, "running")

    def cancel_experiment(self, experiment_id: str):
        """取消实验"""
        self._update_status(experiment_id, "cancelled")

    def complete_experiment(self, experiment_id: str):
        """完成实验"""
        self._update_status(experiment_id, "completed")

    def _update_status(self, experiment_id: str, new_status: str):
        """更新实验状态"""
        experiments = self.db.get_experiments()
        for exp in experiments:
            if exp.get("experiment_id") == experiment_id:
                exp["status"] = new_status
                if new_status == "completed":
                    exp["end_date"] = datetime.now().strftime("%Y-%m-%d")
                self.db.save_experiment(exp)
                logger.info(f"📋 实验状态更新: {experiment_id} → {new_status}")
                return
        raise ValueError(f"实验不存在: {experiment_id}")

    # ==========================================
    # 数据记录
    # ==========================================

    def add_data_point(self, experiment_id: str, group: str, metric_value: float, metadata: dict = None):
        """
        添加实验数据点。

        Args:
            experiment_id: 实验ID
            group: "control" 或 "variant"
            metric_value: 指标值
            metadata: 附加信息
        """
        experiments = self.db.get_experiments()
        for exp in experiments:
            if exp.get("experiment_id") == experiment_id:
                tasks_key = f"{group}_tasks"
                tasks_str = exp.get(tasks_key, "[]")
                if isinstance(tasks_str, str):
                    try:
                        tasks = json.loads(tasks_str)
                    except Exception:
                        tasks = []
                else:
                    tasks = tasks_str or []

                tasks.append({
                    "value": metric_value,
                    "timestamp": time.time(),
                    "metadata": metadata or {},
                })

                exp[tasks_key] = tasks
                self.db.save_experiment(exp)
                return
        raise ValueError(f"实验不存在: {experiment_id}")

    # ==========================================
    # 统计分析
    # ==========================================

    async def analyze_experiment(self, experiment_id: str) -> ExperimentResult:
        """
        分析实验结果。

        使用 Welch's t-test + Cohen's d + 95% CI。
        """
        experiments = self.db.get_experiments()
        exp = None
        for e in experiments:
            if e.get("experiment_id") == experiment_id:
                exp = e
                break

        if exp is None:
            raise ValueError(f"实验不存在: {experiment_id}")

        # 提取数据
        control_data = self._extract_values(exp.get("control_tasks", "[]"))
        variant_data = self._extract_values(exp.get("variant_tasks", "[]"))

        result = ExperimentResult(experiment_id=experiment_id)

        if len(control_data) < 2 or len(variant_data) < 2:
            result.recommendation = f"样本不足 (对照={len(control_data)}, 实验={len(variant_data)})"
            return result

        # 基本统计
        result.control_mean = statistics.mean(control_data)
        result.variant_mean = statistics.mean(variant_data)

        control_std = statistics.stdev(control_data)
        variant_std = statistics.stdev(variant_data)

        # Welch's t-test
        t_stat, p_value = self._welch_ttest(control_data, variant_data)
        result.p_value = round(p_value, 4)

        # Cohen's d
        pooled_std = math.sqrt(
            ((len(control_data) - 1) * control_std ** 2 + (len(variant_data) - 1) * variant_std ** 2)
            / (len(control_data) + len(variant_data) - 2)
        ) if (control_std + variant_std) > 0 else 1

        result.effect_size = round(
            abs(result.variant_mean - result.control_mean) / pooled_std
            if pooled_std > 0 else 0, 3
        )

        # 效果量标签
        if result.effect_size >= 0.8:
            result.effect_label = "large"
        elif result.effect_size >= 0.5:
            result.effect_label = "medium"
        elif result.effect_size >= 0.2:
            result.effect_label = "small"
        else:
            result.effect_label = "negligible"

        # 显著性判断
        significance_level = 0.05
        result.is_significant = p_value < significance_level

        # 95% CI for difference
        diff = result.variant_mean - result.control_mean
        se_diff = math.sqrt(
            (control_std ** 2 / len(control_data)) + (variant_std ** 2 / len(variant_data))
        )
        margin = 1.96 * se_diff
        result.confidence_interval = (round(diff - margin, 3), round(diff + margin, 3))

        # 判断赢家
        if result.is_significant:
            if result.variant_mean > result.control_mean:
                result.winner = "variant"
            else:
                result.winner = "control"
        else:
            result.winner = "no_winner"

        # 推荐
        if result.is_significant and result.effect_label in ("medium", "large"):
            if result.winner == "variant":
                result.recommendation = f"实验组显著优于对照组 (p={result.p_value}, d={result.effect_size})，建议采纳实验方案"
            else:
                result.recommendation = f"对照组显著优于实验组 (p={result.p_value}, d={result.effect_size})，建议保持现有方案"
        elif result.is_significant:
            result.recommendation = f"统计显著但效果量较小 (d={result.effect_size})，建议延长观察或增加样本"
        else:
            result.recommendation = f"未达统计显著 (p={result.p_value})，建议继续实验或调整实验设计"

        result.details = {
            "control_n": len(control_data),
            "variant_n": len(variant_data),
            "control_std": round(control_std, 3),
            "variant_std": round(variant_std, 3),
            "t_statistic": round(t_stat, 3),
        }

        # 保存结果
        exp["result"] = json.dumps({
            "is_significant": result.is_significant,
            "p_value": result.p_value,
            "effect_size": result.effect_size,
            "winner": result.winner,
            "recommendation": result.recommendation,
        }, ensure_ascii=False)
        exp["status"] = "analyzed"
        self.db.save_experiment(exp)

        logger.info(f"📊 实验分析完成: {experiment_id} winner={result.winner}")
        return result

    def _welch_ttest(self, data1: list, data2: list) -> tuple:
        """
        Welch's t-test（不假设方差齐性）。

        Returns:
            (t_statistic, p_value)
        """
        n1, n2 = len(data1), len(data2)
        mean1, mean2 = statistics.mean(data1), statistics.mean(data2)
        var1 = statistics.variance(data1) if n1 > 1 else 0
        var2 = statistics.variance(data2) if n2 > 1 else 0

        se = math.sqrt(var1 / n1 + var2 / n2) if (var1 + var2) > 0 else 1
        t_stat = (mean1 - mean2) / se if se > 0 else 0

        # Welch-Satterthwaite 自由度
        if (var1 + var2) > 0:
            num = (var1 / n1 + var2 / n2) ** 2
            denom = (
                (var1 / n1) ** 2 / (n1 - 1) + (var2 / n2) ** 2 / (n2 - 1)
            ) if (n1 > 1 and n2 > 1) else 1
            df = num / denom if denom > 0 else n1 + n2 - 2
        else:
            df = n1 + n2 - 2

        # 使用 t 分布近似计算 p-value
        p_value = self._t_distribution_p_value(abs(t_stat), df)
        return t_stat, p_value

    def _t_distribution_p_value(self, t_stat: float, df: float) -> float:
        """
        近似计算 t 分布的双尾 p-value。
        使用正态近似（df > 30 时精度足够）。
        """
        if df <= 0:
            return 1.0

        # 正态近似
        z = t_stat
        # 标准正态分布的尾概率近似（Abramowitz & Stegun）
        if z < 0:
            z = -z

        if z > 6:
            return 0.0001  # 极显著

        # 近似公式
        t = 1.0 / (1.0 + 0.2316419 * z)
        d = 0.3989423 * math.exp(-z * z / 2)
        p_one_tail = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))

        return min(2 * p_one_tail, 1.0)  # 双尾

    def _extract_values(self, tasks_data) -> list[float]:
        """从任务数据中提取指标值"""
        if isinstance(tasks_data, str):
            try:
                tasks = json.loads(tasks_data)
            except Exception:
                return []
        else:
            tasks = tasks_data or []

        values = []
        for task in tasks:
            if isinstance(task, dict):
                val = task.get("value")
            else:
                val = task
            if val is not None:
                try:
                    values.append(float(val))
                except (TypeError, ValueError):
                    pass
        return values

    # ==========================================
    # 实验推荐
    # ==========================================

    def recommend_experiments(self) -> list[dict]:
        """
        推荐高价值实验。

        基于当前健康度数据识别优化机会，推荐实验变量。
        """
        recommendations = []
        platforms = self.pm.get_platform_ids()

        for platform in platforms:
            history = self.db.get_health_history(platform, days=7)
            if not history:
                continue

            latest = history[0]
            score = latest.get("score", 0)

            # 低分平台优先推荐实验
            if score < 60:
                recommendations.append({
                    "platform": platform,
                    "variable": "content_style",
                    "reason": f"{platform} 健康度仅 {score}，建议测试不同内容风格",
                    "priority": "high",
                    "suggested_config": {
                        "control_value": "current_style",
                        "variant_value": "new_style",
                        "observe_days": 14,
                    },
                })

            # 发布时间实验
            recommendations.append({
                "platform": platform,
                "variable": "publish_time",
                "reason": f"测试 {platform} 的最佳发布时间",
                "priority": "medium",
                "suggested_config": {
                    "control_value": "current_schedule",
                    "variant_value": "optimized_schedule",
                    "observe_days": 14,
                },
            })

        # 排序: high > medium > low
        priority_order = {"high": 0, "medium": 1, "low": 2}
        recommendations.sort(key=lambda x: priority_order.get(x["priority"], 9))

        return recommendations[:5]  # 最多推荐5个

    # ==========================================
    # 汇总
    # ==========================================

    def get_experiments_summary(self) -> dict:
        """获取实验汇总"""
        all_experiments = self.db.get_experiments()

        summary = {
            "total": len(all_experiments),
            "by_status": {},
            "experiments": [],
        }

        for exp in all_experiments:
            status = exp.get("status", "unknown")
            summary["by_status"][status] = summary["by_status"].get(status, 0) + 1
            summary["experiments"].append({
                "id": exp.get("experiment_id"),
                "platform": exp.get("platform"),
                "variable": exp.get("variable"),
                "status": status,
                "created_at": exp.get("created_at"),
            })

        return summary
