"""
MOS Brain · 报告生成器

生成日报/周报，输出 Markdown 格式。
报告数据全部来自数据库（Eye 采集的原始数据 + Brain 分析的健康度快照），不做实时采集。

日报结构: 核心指标 → 平台健康度 → 关键词排名 → AI搜索 → 异常 → 竞品摘要
周报结构: 本周总结 → 趋势分析 → 竞品对比 → 策略回顾 → 下周建议
"""

import json
import statistics
import time
from datetime import datetime, timedelta
from typing import Optional

from loguru import logger


class ReportGenerator:
    """报告生成器"""

    def __init__(self, db, pm):
        self.db = db
        self.pm = pm
        self.brand_name = pm.get_brand().get("name", "品牌")

    # ==========================================
    # 日报
    # ==========================================

    def generate_daily_report(self, date: str = None) -> str:
        """
        生成日报。

        Args:
            date: 日期（YYYY-MM-DD），None=今天

        Returns:
            Markdown 格式的日报内容
        """
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")

        sections = [
            f"# 📊 {self.brand_name} 运营日报",
            f"**日期**: {date}",
            f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "",
        ]

        # 1. 核心指标概览
        sections.append(self._section_core_metrics())

        # 2. 平台健康度
        sections.append(self._section_platform_health())

        # 3. 关键词排名变化
        sections.append(self._section_keyword_rankings())

        # 4. AI 搜索引用
        sections.append(self._section_ai_search())

        # 5. 异常告警
        sections.append(self._section_anomalies())

        # 6. 竞品动态
        sections.append(self._section_competitor_brief())

        report = "\n".join(sections)
        logger.info(f"📋 日报生成完成 ({date})")
        return report

    # ==========================================
    # 周报
    # ==========================================

    def generate_weekly_report(self) -> str:
        """生成周报"""
        today = datetime.now()
        week_start = (today - timedelta(days=today.weekday())).strftime("%Y-%m-%d")
        week_end = today.strftime("%Y-%m-%d")

        sections = [
            f"# 📈 {self.brand_name} 运营周报",
            f"**时间范围**: {week_start} ~ {week_end}",
            f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "",
        ]

        # 1. 本周总结
        sections.append(self._section_weekly_summary())

        # 2. 趋势分析
        sections.append(self._section_trend_analysis())

        # 3. 竞品对比
        sections.append(self._section_competitor_comparison())

        # 4. 策略回顾
        sections.append(self._section_strategy_review())

        # 5. 下周建议
        sections.append(self._section_next_week_plan())

        report = "\n".join(sections)
        logger.info(f"📋 周报生成完成 ({week_start} ~ {week_end})")
        return report

    # ==========================================
    # 日报各段落
    # ==========================================

    def _section_core_metrics(self) -> str:
        """核心指标概览"""
        lines = ["## 📌 核心指标", ""]

        platforms = self.pm.get_platform_ids()

        # 获取最新健康度
        health_data = {}
        for platform in platforms:
            history = self.db.get_health_history(platform, days=1)
            if history:
                latest = history[0]
                health_data[platform] = {
                    "score": latest.get("score", 0),
                    "level": latest.get("level", "unknown"),
                }

        if health_data:
            lines.append("| 平台 | 健康度 | 等级 |")
            lines.append("|------|--------|------|")
            for platform, data in health_data.items():
                score = data["score"]
                level = data["level"]
                emoji = self._level_emoji(level)
                lines.append(f"| {platform} | {score} | {emoji} {level} |")
        else:
            lines.append("*暂无健康度数据*")

        # AI搜索得分
        ai_history = self.db.get_ai_search_history(days=1)
        if ai_history:
            total = len(ai_history)
            cited = sum(1 for h in ai_history if h.get("is_cited"))
            rate = cited / total if total > 0 else 0
            lines.append(f"\n**AI 搜索引用率**: {cited}/{total} = {rate:.0%}")

        lines.append("")
        return "\n".join(lines)

    def _section_platform_health(self) -> str:
        """平台健康度详情"""
        lines = ["## 💊 平台健康度", ""]

        platforms = self.pm.get_platform_ids()
        for platform in platforms:
            history = self.db.get_health_history(platform, days=7)
            if not history:
                lines.append(f"### {platform}\n*暂无数据*\n")
                continue

            latest = history[0]
            score = latest.get("score", 0)
            level = latest.get("level", "unknown")

            # 趋势
            if len(history) >= 2:
                prev_score = history[1].get("score", 0)
                diff = score - prev_score
                trend = f"↑{diff:.1f}" if diff > 0 else f"↓{abs(diff):.1f}" if diff < 0 else "→"
            else:
                trend = "→"

            lines.append(f"### {platform}: {score} {self._level_emoji(level)} ({trend})")

            # 各指标详情
            metrics_str = latest.get("metrics", "{}")
            if isinstance(metrics_str, str):
                try:
                    metrics = json.loads(metrics_str)
                except Exception:
                    metrics = {}
            else:
                metrics = metrics_str or {}

            if metrics:
                lines.append("| 指标 | 得分 | 权重 | 趋势 |")
                lines.append("|------|------|------|------|")
                for name, detail in metrics.items():
                    if isinstance(detail, dict):
                        s = detail.get("score", "N/A")
                        w = detail.get("weight", 0)
                        t = detail.get("trend", "stable")
                        lines.append(f"| {name} | {s} | {w:.0%} | {t} |")

            lines.append("")

        return "\n".join(lines)

    def _section_keyword_rankings(self) -> str:
        """关键词排名变化"""
        lines = ["## 🔑 关键词排名", ""]

        keywords = self.pm.get_keywords().get("primary", [])
        platforms = self.pm.get_platform_ids()

        if not keywords:
            return "\n".join(lines + ["*无关键词配置*", ""])

        lines.append("| 关键词 | " + " | ".join(platforms) + " |")
        lines.append("|--------|" + "|".join(["------"] * len(platforms)) + "|")

        for keyword in keywords[:5]:  # 只显示前5个核心关键词
            row = [keyword]
            for platform in platforms:
                rankings = self.db.get_keyword_rankings(platform, keyword, days=1)
                if rankings:
                    pos = rankings[0].get("rank_position", 0)
                    row.append(f"#{pos}" if pos > 0 else "未收录")
                else:
                    row.append("-")
            lines.append("| " + " | ".join(row) + " |")

        lines.append("")
        return "\n".join(lines)

    def _section_ai_search(self) -> str:
        """AI搜索引用情况"""
        lines = ["## 🤖 AI 搜索引用", ""]

        ai_config = self.pm.get_ai_search_config()
        engines = ai_config.get("engines", [])
        queries = ai_config.get("test_queries", [])

        if not engines or not queries:
            return "\n".join(lines + ["*未配置AI搜索监控*", ""])

        engine_names = [e.get("name", "") for e in engines if e.get("enabled")]

        lines.append("| 问题 | " + " | ".join(engine_names) + " |")
        lines.append("|------|" + "|".join(["------"] * len(engine_names)) + "|")

        for query in queries[:5]:
            row = [query[:20] + "..."] if len(query) > 20 else [query]
            for engine in engine_names:
                history = self.db.get_ai_search_history(engine=engine, query=query, days=1)
                if history:
                    is_cited = history[0].get("is_cited", 0)
                    row.append("✅" if is_cited else "❌")
                else:
                    row.append("-")
            lines.append("| " + " | ".join(row) + " |")

        lines.append("")
        return "\n".join(lines)

    def _section_anomalies(self) -> str:
        """异常告警"""
        lines = ["## ⚠️ 异常告警", ""]

        platforms = self.pm.get_platform_ids()
        all_anomalies = []

        for platform in platforms:
            history = self.db.get_health_history(platform, days=1)
            if history:
                anomalies_str = history[0].get("anomalies", "[]")
                if isinstance(anomalies_str, str):
                    try:
                        anomalies = json.loads(anomalies_str)
                    except Exception:
                        anomalies = []
                else:
                    anomalies = anomalies_str or []
                all_anomalies.extend(anomalies)

        if all_anomalies:
            for a in all_anomalies:
                severity = a.get("severity", "yellow")
                emoji = "🔴" if severity == "red" else "🟡"
                platform = a.get("platform", "")
                desc = a.get("description", "")
                lines.append(f"- {emoji} **[{platform}]** {desc}")
        else:
            lines.append("✅ 无异常")

        lines.append("")
        return "\n".join(lines)

    def _section_competitor_brief(self) -> str:
        """竞品动态摘要"""
        lines = ["## 🎯 竞品动态", ""]

        competitors = self.pm.get_competitors()
        if not competitors:
            return "\n".join(lines + ["*未配置竞品追踪*", ""])

        for comp in competitors:
            name = comp.get("name", "")
            platforms = comp.get("platforms", [])

            # 获取最新快照
            total_content = 0
            for platform in platforms:
                snapshots = self.db.get_competitor_snapshots(platform, days=7)
                for s in snapshots:
                    if s.get("competitor_name") == name:
                        metrics_str = s.get("metrics", "{}")
                        if isinstance(metrics_str, str):
                            try:
                                metrics = json.loads(metrics_str)
                            except Exception:
                                metrics = {}
                        else:
                            metrics = metrics_str or {}
                        total_content += metrics.get("content_count_30d", 0)
                        break

            lines.append(f"- **{name}**: 近30天发布 {total_content} 条内容")

        # 待确认发现
        pending = self.db.get_pending_discoveries()
        if pending:
            lines.append(f"\n⚡ **新发现**: {len(pending)} 个潜在竞品待确认")

        lines.append("")
        return "\n".join(lines)

    # ==========================================
    # 周报各段落
    # ==========================================

    def _section_weekly_summary(self) -> str:
        """本周总结"""
        lines = ["## 📋 本周总结", ""]

        platforms = self.pm.get_platform_ids()
        scores = {}
        for platform in platforms:
            history = self.db.get_health_history(platform, days=7)
            if history:
                week_scores = [h.get("score", 0) for h in history]
                scores[platform] = {
                    "avg": statistics.mean(week_scores) if week_scores else 0,
                    "latest": week_scores[0] if week_scores else 0,
                    "count": len(week_scores),
                }

        if scores:
            overall_avg = statistics.mean([s["avg"] for s in scores.values()])
            lines.append(f"**综合健康度均值**: {overall_avg:.1f}")
            lines.append("")
            lines.append("| 平台 | 周均分 | 最新分 | 数据点 |")
            lines.append("|------|--------|--------|--------|")
            for platform, data in scores.items():
                lines.append(f"| {platform} | {data['avg']:.1f} | {data['latest']:.1f} | {data['count']} |")
        else:
            lines.append("*本周暂无健康度数据*")

        lines.append("")
        return "\n".join(lines)

    def _section_trend_analysis(self) -> str:
        """趋势分析"""
        lines = ["## 📈 趋势分析", ""]
        lines.append("*趋势分析需要至少2周的数据积累。数据采集中...*")
        lines.append("")
        return "\n".join(lines)

    def _section_competitor_comparison(self) -> str:
        """竞品对比"""
        lines = ["## 🆚 竞品对比", ""]

        competitors = self.pm.get_competitors()
        if not competitors:
            lines.append("*未配置竞品*")
        else:
            for comp in competitors:
                name = comp.get("name", "")
                priority = comp.get("priority", "normal")
                lines.append(f"- **{name}** (优先级: {priority})")

        lines.append("")
        return "\n".join(lines)

    def _section_strategy_review(self) -> str:
        """策略回顾"""
        lines = ["## 🧠 策略回顾", ""]

        changes = self.db.get_strategy_changes(days=7)
        if changes:
            lines.append(f"本周共有 {len(changes)} 条策略变更:")
            for change in changes[:5]:
                status = change.get("status", "")
                platform = change.get("platform", "")
                trigger = change.get("trigger", "")
                lines.append(f"- [{status}] {platform}: {trigger}")
        else:
            lines.append("*本周无策略变更*")

        lines.append("")
        return "\n".join(lines)

    def _section_next_week_plan(self) -> str:
        """下周建议"""
        lines = ["## 📝 下周建议", ""]
        lines.append("*基于本周数据，下周重点关注:*")
        lines.append("1. 持续监控各平台健康度变化")
        lines.append("2. 关注AI搜索引用率提升")
        lines.append("3. 执行已审批的策略方案")
        lines.append("")
        return "\n".join(lines)

    # ==========================================
    # 辅助
    # ==========================================

    def _level_emoji(self, level: str) -> str:
        """等级对应的emoji"""
        return {
            "excellent": "🟢",
            "good": "🟢",
            "warning": "🟡",
            "critical": "🔴",
        }.get(level, "⚪")
