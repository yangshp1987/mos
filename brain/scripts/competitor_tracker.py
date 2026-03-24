"""
MOS Brain · 竞品追踪器

追踪已知竞品的公开数据，自动发现新竞品，生成竞品情报。
数据采集通过 web-access skill 执行（Eye 层采集后写入数据库），
本模块从数据库读取数据进行分析判断。

功能:
  - 追踪已知竞品在各平台的表现（内容量、互动、排名）
  - 自动发现新竞品（基于关键词重叠、内容增速、互动增长）
  - 威胁评估（高/中/低）
  - 生成竞品对比洞察
"""

import time
from datetime import datetime
from typing import Optional

from loguru import logger


class CompetitorTracker:
    """竞品追踪器"""

    def __init__(self, db, pm, web_access=None):
        self.db = db
        self.pm = pm
        self.web_access = web_access

    async def track_all(self, platforms: list[str] = None) -> list[dict]:
        """
        追踪所有已知竞品。

        Returns:
            [{"name": "牛王漆", "platforms": {"zhihu": {...}, ...}, "threat_level": "high"}]
        """
        competitors = self.pm.get_competitors()
        if not competitors:
            return []

        if platforms is None:
            platforms = self.pm.get_platform_ids()

        results = []
        for comp in competitors:
            comp_name = comp.get("name", "")
            comp_platforms = comp.get("platforms", platforms)
            comp_keywords = comp.get("keywords", [comp_name])

            platform_data = {}
            for platform in comp_platforms:
                if platform in platforms:
                    try:
                        data = await self._track_competitor_on_platform(
                            comp_name, platform, comp_keywords
                        )
                        platform_data[platform] = data

                        # 保存快照
                        self.db.save_competitor_snapshot(
                            competitor_name=comp_name,
                            platform=platform,
                            metrics=data.get("metrics", {}),
                            recent_contents=data.get("recent_contents", []),
                            insights=data.get("insights", []),
                        )
                    except Exception as e:
                        logger.error(f"竞品追踪失败 [{comp_name}@{platform}]: {e}")
                        platform_data[platform] = {"error": str(e)}

            results.append({
                "name": comp_name,
                "priority": comp.get("priority", "normal"),
                "platforms": platform_data,
                "threat_level": self._assess_threat(comp_name, platform_data),
            })

        logger.info(f"🎯 竞品追踪完成: {len(results)} 个竞品")
        return results

    async def _track_competitor_on_platform(
        self, competitor_name: str, platform: str, keywords: list[str]
    ) -> dict:
        """追踪竞品在单个平台的表现"""
        if self.web_access is None:
            return {"status": "web_access_not_available", "metrics": {}, "recent_contents": []}

        # 搜索竞品内容
        metrics = {
            "content_count_30d": 0,
            "avg_interaction": 0,
            "top_content_views": 0,
            "keyword_positions": {},
        }
        recent_contents = []

        for keyword in keywords:
            try:
                url = self._build_search_url(platform, keyword)
                if url:
                    await self.web_access.browse(url)
                    selectors = self._get_search_selectors(platform)

                    # 通过 web-access 读取搜索结果
                    results_text = await self.web_access.read_text(selectors.get("results", ".search-result-item"))
                    if not results_text:
                        continue

                    results_list = results_text if isinstance(results_text, list) else [results_text]
                    for result in results_list:
                        result_text = result if isinstance(result, str) else str(result)
                        if competitor_name.lower() in result_text.lower():
                            metrics["content_count_30d"] += 1
                            recent_contents.append({
                                "title": result_text[:100],
                                "keyword": keyword,
                            })
            except Exception as e:
                logger.debug(f"竞品搜索失败 [{competitor_name}@{platform}] {keyword}: {e}")

        return {
            "metrics": metrics,
            "recent_contents": recent_contents[:10],  # 最多保留10条
            "status": "success",
        }

    def _assess_threat(self, competitor_name: str, platform_data: dict) -> str:
        """评估竞品威胁等级"""
        total_content = 0
        for platform, data in platform_data.items():
            if isinstance(data, dict):
                metrics = data.get("metrics", {})
                total_content += metrics.get("content_count_30d", 0)

        if total_content >= 20:
            return "high"
        elif total_content >= 10:
            return "medium"
        return "low"

    async def generate_insights(self, platform: str) -> list[dict]:
        """
        生成竞品洞察。

        比较品牌与各竞品在指定平台的表现差异。
        """
        insights = []
        snapshots = self.db.get_competitor_snapshots(platform, days=7)

        # 按竞品分组
        comp_data = {}
        for s in snapshots:
            name = s.get("competitor_name", "")
            if name not in comp_data:
                comp_data[name] = []
            comp_data[name].append(s)

        for comp_name, data_list in comp_data.items():
            if not data_list:
                continue

            latest = data_list[0]
            metrics_str = latest.get("metrics", "{}")
            if isinstance(metrics_str, str):
                import json
                try:
                    metrics = json.loads(metrics_str)
                except Exception:
                    metrics = {}
            else:
                metrics = metrics_str or {}

            content_count = metrics.get("content_count_30d", 0)

            if content_count > 15:
                insights.append({
                    "competitor": comp_name,
                    "type": "high_activity",
                    "message": f"{comp_name} 近30天在 {platform} 发布了 {content_count} 条内容，活跃度较高",
                    "severity": "yellow",
                })

        return insights

    def _build_search_url(self, platform: str, keyword: str) -> str:
        """构建搜索URL"""
        urls = {
            "zhihu": f"https://www.zhihu.com/search?type=content&q={keyword}",
            "xiaohongshu": f"https://www.xiaohongshu.com/search_result?keyword={keyword}",
            "douyin": f"https://www.douyin.com/search/{keyword}",
        }
        return urls.get(platform, "")

    def _get_search_selectors(self, platform: str) -> dict:
        """获取搜索结果选择器"""
        return {
            "results": ".search-result-item",
            "title": ".title",
            "author": ".author",
        }


class CompetitorDiscovery:
    """竞品自动发现"""

    def __init__(self, db, pm, web_access=None):
        self.db = db
        self.pm = pm
        self.web_access = web_access
        self.config = pm.config.get("competitors", {}).get("auto_discovery", {})

    async def scan_for_new_competitors(self) -> list[dict]:
        """
        扫描潜在新竞品。

        根据 project_config.yaml 中的 auto_discovery 配置:
        - min_content_count_30d: 30天内至少发布N篇相关内容
        - min_interaction_growth: 互动增速 ≥ N%
        - min_keyword_overlap: 至少覆盖N个核心关键词
        """
        if not self.config.get("enabled", False):
            return []

        thresholds = self.config.get("thresholds", {})
        min_content = thresholds.get("min_content_count_30d", 10)
        min_keyword_overlap = thresholds.get("min_keyword_overlap", 2)

        known_competitors = [c["name"] for c in self.pm.get_competitors()]
        brand_name = self.pm.get_brand().get("name", "")
        primary_keywords = self.pm.get_keywords().get("primary", [])
        platforms = self.pm.get_platform_ids()

        discoveries = []
        seen_names = set()

        for platform in platforms:
            for keyword in primary_keywords:
                try:
                    candidates = await self._find_candidates(
                        platform, keyword, known_competitors + [brand_name]
                    )
                    for candidate in candidates:
                        name = candidate.get("name", "")
                        if name and name not in seen_names:
                            seen_names.add(name)

                            # 检查是否满足发现条件
                            keyword_overlap = candidate.get("keyword_overlap", [])
                            content_count = candidate.get("content_count", 0)

                            if (content_count >= min_content or
                                    len(keyword_overlap) >= min_keyword_overlap):
                                threat_level = self._estimate_threat(candidate)

                                self.db.save_competitor_discovery(
                                    discovered_name=name,
                                    platform=platform,
                                    reason=f"关键词重叠={len(keyword_overlap)}, 内容数={content_count}",
                                    content_count=content_count,
                                    keyword_overlap=keyword_overlap,
                                    threat_level=threat_level,
                                )

                                discoveries.append({
                                    "name": name,
                                    "platform": platform,
                                    "content_count_30d": content_count,
                                    "keyword_overlap": keyword_overlap,
                                    "threat_level": threat_level,
                                })
                except Exception as e:
                    logger.error(f"竞品发现扫描失败 [{platform}] {keyword}: {e}")

        logger.info(f"🔍 竞品发现扫描完成: 发现 {len(discoveries)} 个潜在竞品")
        return discoveries

    async def _find_candidates(
        self, platform: str, keyword: str, exclude_names: list[str]
    ) -> list[dict]:
        """在搜索结果中发现潜在竞品"""
        if self.web_access is None:
            return []

        # 通过 web-access skill 搜索并解析结果
        candidates = []
        # 实际实现会通过 web_access.browse + read_text 搜索并解析结果
        return candidates

    def _estimate_threat(self, candidate: dict) -> str:
        """估算威胁等级"""
        content_count = candidate.get("content_count", 0)
        keyword_overlap = len(candidate.get("keyword_overlap", []))

        if content_count >= 20 and keyword_overlap >= 3:
            return "high"
        elif content_count >= 10 or keyword_overlap >= 2:
            return "medium"
        return "low"

    def get_discovery_report(self) -> list[dict]:
        """获取待确认的竞品发现报告"""
        return self.db.get_pending_discoveries()
