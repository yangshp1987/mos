"""
MOS Eye · 数据采集引擎

从各平台采集关键词排名、账号指标、AI搜索引用数据。
通过 web-access skill 访问平台页面，通过 api_client 调用官方 API。
结果存入 SQLite。

外部依赖:
  - web-access skill: 浏览器自动化（browse, read_text, screenshot 等）
  - platform_connector/scripts/api_client.py: Tier 2/3 平台 API 调用

设计:
  - 机制层: 本文件只做数据读写，不含业务逻辑判断
  - 策略层: 采集哪些关键词、哪些平台、什么频率由 YAML 配置决定
  - Eye 做薄: 只采集原始数据，不分析、不判断、不生成报告
"""

import asyncio
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger


class DataCollector:
    """数据采集引擎 — 通过 web-access skill 采集平台数据"""

    def __init__(self, db, pm, web_access=None, api_client=None):
        """
        Args:
            db: DBManager 实例
            pm: ProjectManager 实例
            web_access: web-access skill 调用接口（提供 browse/read_text/screenshot 等能力）
            api_client: APIClient 实例（用于 Tier 2/3 平台 API 调用）
        """
        self.db = db
        self.pm = pm
        self.web_access = web_access
        self.api_client = api_client

    # ==========================================
    # 关键词排名采集
    # ==========================================

    async def collect_keyword_rankings(
        self,
        platforms: list[str] = None,
        keywords: list[str] = None,
    ) -> dict:
        """
        采集各平台关键词排名。

        Args:
            platforms: 平台列表，None=全部启用平台
            keywords: 关键词列表，None=全部关键词

        Returns:
            {"collected": int, "platforms": [...], "keywords": [...], "results": [...]}
        """
        if platforms is None:
            platforms = self.pm.get_platform_ids()
        if keywords is None:
            kw_config = self.pm.get_keywords()
            keywords = kw_config.get("primary", []) + kw_config.get("secondary", [])

        results = []
        collected = 0

        for platform in platforms:
            for keyword in keywords:
                try:
                    rank_data = await self._search_keyword(platform, keyword)
                    if rank_data:
                        self.db.save_keyword_ranking(
                            platform=platform,
                            keyword=keyword,
                            rank_position=rank_data.get("position", 0),
                            search_result_type=rank_data.get("result_type", ""),
                            content_url=rank_data.get("url", ""),
                            extra_data=rank_data.get("extra", {}),
                        )
                        results.append({
                            "platform": platform,
                            "keyword": keyword,
                            "position": rank_data.get("position", 0),
                        })
                        collected += 1
                except Exception as e:
                    logger.error(f"采集失败 [{platform}] {keyword}: {e}")
                    results.append({
                        "platform": platform,
                        "keyword": keyword,
                        "error": str(e),
                    })

                # 操作间隔
                await asyncio.sleep(2)

        logger.info(f"📊 关键词排名采集完成: {collected}/{len(platforms)*len(keywords)}")
        return {
            "collected": collected,
            "total": len(platforms) * len(keywords),
            "platforms": platforms,
            "keywords": keywords,
            "results": results,
        }

    async def _search_keyword(self, platform: str, keyword: str) -> Optional[dict]:
        """
        在指定平台搜索关键词，返回排名数据。

        通过 web-access skill 执行浏览器搜索。
        如果 web_access 不可用，返回 None。
        """
        if self.web_access is None:
            logger.warning(f"web-access skill 未连接，跳过 [{platform}] {keyword}")
            return None

        # 构造搜索 URL
        search_urls = {
            "zhihu": f"https://www.zhihu.com/search?type=content&q={keyword}",
            "xiaohongshu": f"https://www.xiaohongshu.com/search_result?keyword={keyword}",
            "douyin": f"https://www.douyin.com/search/{keyword}",
            "wechat": f"https://weixin.sogou.com/weixin?query={keyword}",
        }

        url = search_urls.get(platform)
        if not url:
            return None

        try:
            # 通过 web-access skill 打开搜索页面并读取结果
            await self.web_access.browse(url)
            selectors = self._get_search_selectors(platform)

            page_data = {}
            for key, selector in selectors.items():
                texts = await self.web_access.read_text(selector)
                page_data[key] = texts if texts else []

            # 解析排名
            return self._parse_search_results(platform, keyword, page_data)
        except Exception as e:
            logger.error(f"搜索失败 [{platform}] {keyword}: {e}")
            return None

    def _get_search_selectors(self, platform: str) -> dict:
        """获取平台搜索结果页的选择器"""
        selectors = {
            "zhihu": {
                "results": ".SearchResult-Card",
                "title": ".ContentItem-title a",
                "author": ".AuthorInfo-name",
            },
            "xiaohongshu": {
                "results": ".note-item",
                "title": ".title",
                "author": ".author-name",
            },
            "douyin": {
                "results": ".search-result-item",
                "title": ".title",
                "author": ".author-name",
            },
            "wechat": {
                "results": ".news-box li",
                "title": ".tit a",
                "author": ".account",
            },
        }
        return selectors.get(platform, {})

    def _parse_search_results(self, platform: str, keyword: str, page_data: dict) -> Optional[dict]:
        """解析搜索结果页数据，找到品牌内容排名"""
        brand_name = self.pm.get_brand().get("name", "")
        results_list = page_data.get("results", [])

        for i, result in enumerate(results_list):
            title = result.get("title", "")
            author = result.get("author", "")

            # 检查是否是品牌相关内容
            if brand_name in title or brand_name in author:
                return {
                    "position": i + 1,
                    "result_type": "organic",
                    "url": result.get("url", ""),
                    "title": title,
                    "extra": {
                        "total_results": len(results_list),
                        "author": author,
                    },
                }

        # 未找到品牌内容
        return {
            "position": 0,
            "result_type": "not_found",
            "url": "",
            "extra": {"total_results": len(results_list)},
        }

    # ==========================================
    # AI 搜索引用追踪
    # ==========================================

    async def collect_ai_search(
        self,
        engines: list[dict] = None,
        queries: list[str] = None,
    ) -> dict:
        """
        追踪 AI 搜索引擎中的品牌引用情况。

        Args:
            engines: AI搜索引擎列表，None=从配置读取
            queries: 测试问题列表，None=从配置读取

        Returns:
            {"tracked": int, "cited": int, "citation_rate": float, "details": [...]}
        """
        ai_config = self.pm.get_ai_search_config()
        if engines is None:
            engines = [e for e in ai_config.get("engines", []) if e.get("enabled", True)]
        if queries is None:
            queries = ai_config.get("test_queries", [])

        tracked = 0
        cited = 0
        details = []

        for engine in engines:
            engine_name = engine.get("name", "")
            for query in queries:
                try:
                    result = await self._check_ai_citation(engine, query)

                    is_cited = result.get("is_cited", False)
                    self.db.save_ai_search_result(
                        engine=engine_name,
                        query=query,
                        is_cited=is_cited,
                        citation_position=result.get("position"),
                        citation_text=result.get("citation_text", ""),
                        full_response=result.get("full_response", ""),
                        competitor_citations=result.get("competitor_citations", []),
                    )

                    tracked += 1
                    if is_cited:
                        cited += 1

                    details.append({
                        "engine": engine_name,
                        "query": query,
                        "cited": is_cited,
                        "position": result.get("position"),
                    })

                except Exception as e:
                    logger.error(f"AI搜索追踪失败 [{engine_name}] {query}: {e}")
                    details.append({
                        "engine": engine_name,
                        "query": query,
                        "error": str(e),
                    })

                await asyncio.sleep(3)  # AI搜索引擎间隔要长一些

        citation_rate = cited / tracked if tracked > 0 else 0
        logger.info(f"🔍 AI搜索追踪完成: {cited}/{tracked} 引用率={citation_rate:.1%}")

        return {
            "tracked": tracked,
            "cited": cited,
            "citation_rate": round(citation_rate, 3),
            "details": details,
        }

    async def _check_ai_citation(self, engine: dict, query: str) -> dict:
        """
        检查单个 AI 搜索引擎对指定问题的回答中是否引用了品牌。

        通过 web-access skill 访问 AI 搜索引擎页面，或通过 api_client 调用 API。
        """
        brand_name = self.pm.get_brand().get("name", "")
        brand_keywords = self.pm.get_keywords().get("primary", [])

        response_text = ""

        # 优先通过 web-access skill 访问 AI 搜索页面
        if self.web_access:
            try:
                url = engine.get("url_pattern", "").format(query=query)
                if url:
                    await self.web_access.browse(url)
                    response_selector = engine.get("response_selector", ".result-content")
                    response_text = await self.web_access.read_text(response_selector) or ""
                    if isinstance(response_text, list):
                        response_text = "\n".join(response_text)
            except Exception:
                response_text = ""

        # 兜底：通过 api_client 调用（如果有 API 配置）
        if not response_text and self.api_client:
            try:
                result = await self.api_client.request(
                    platform="ai_search",
                    endpoint=engine.get("api_endpoint", ""),
                    method="POST",
                    data={"query": query},
                )
                if isinstance(result, dict):
                    response_text = result.get("response", "")
            except Exception:
                response_text = ""

        if not response_text:
            return {"is_cited": False, "full_response": ""}

        # 检测品牌引用
        is_cited = False
        position = None
        citation_text = ""

        # 按段落分析
        paragraphs = response_text.split("\n")
        for i, para in enumerate(paragraphs):
            if brand_name in para or any(kw in para for kw in brand_keywords):
                is_cited = True
                position = i + 1
                citation_text = para.strip()
                break

        # 检测竞品引用
        competitor_citations = []
        competitors = self.pm.get_competitors()
        for comp in competitors:
            comp_name = comp.get("name", "")
            if comp_name in response_text:
                competitor_citations.append(comp_name)

        return {
            "is_cited": is_cited,
            "position": position,
            "citation_text": citation_text,
            "full_response": response_text[:2000],  # 截断保存
            "competitor_citations": competitor_citations,
        }

    # ==========================================
    # 账号指标采集
    # ==========================================

    async def collect_account_metrics(
        self,
        platforms: list[str] = None,
    ) -> dict:
        """
        采集各平台账号指标（粉丝数、互动率、内容量等）。

        Returns:
            {"platforms": {"zhihu": {...}, "xiaohongshu": {...}}, ...}
        """
        if platforms is None:
            platforms = self.pm.get_platform_ids()

        metrics = {}
        for platform in platforms:
            try:
                data = await self._fetch_account_metrics(platform)
                metrics[platform] = data
            except Exception as e:
                logger.error(f"账号指标采集失败 [{platform}]: {e}")
                metrics[platform] = {"error": str(e)}

        return {"platforms": metrics, "timestamp": datetime.now().isoformat()}

    async def _fetch_account_metrics(self, platform: str) -> dict:
        """通过 web-access skill 获取账号指标"""
        if self.web_access is None:
            return {"status": "web_access_not_available"}

        # 各平台创作者中心 URL
        creator_urls = {
            "zhihu": "https://www.zhihu.com/creator",
            "xiaohongshu": "https://creator.xiaohongshu.com/publish/publish",
            "douyin": "https://creator.douyin.com/creator-micro/home",
            "wechat": "https://mp.weixin.qq.com/",
        }

        url = creator_urls.get(platform)
        if not url:
            return {"status": "unsupported_platform"}

        try:
            await self.web_access.browse(url)
            selectors = self._get_creator_selectors(platform)

            page_data = {}
            for key, selector in selectors.items():
                text = await self.web_access.read_text(selector)
                page_data[key] = text or ""

            return page_data
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def _get_creator_selectors(self, platform: str) -> dict:
        """获取创作者中心的数据选择器"""
        selectors = {
            "zhihu": {
                "followers": ".FollowerCount",
                "content_count": ".ContentCount",
                "total_views": ".ReadCount",
            },
            "xiaohongshu": {
                "followers": ".fans-count",
                "likes": ".like-count",
                "notes_count": ".note-count",
            },
        }
        return selectors.get(platform, {})

    # ==========================================
    # 完整采集流程
    # ==========================================

    async def run_full_collection(
        self,
        platforms: list[str] = None,
        keywords: list[str] = None,
        include_ai_search: bool = True,
        include_metrics: bool = True,
    ) -> dict:
        """
        执行完整采集流程。

        Returns:
            各采集阶段的汇总结果
        """
        start_time = time.time()
        results = {}

        # 1. 关键词排名
        logger.info("📊 [1/3] 开始关键词排名采集...")
        results["keyword_rankings"] = await self.collect_keyword_rankings(
            platforms=platforms, keywords=keywords
        )

        # 2. AI 搜索追踪
        if include_ai_search:
            logger.info("🔍 [2/3] 开始 AI 搜索引用追踪...")
            results["ai_search"] = await self.collect_ai_search()

        # 3. 账号指标
        if include_metrics:
            logger.info("📈 [3/3] 开始账号指标采集...")
            results["account_metrics"] = await self.collect_account_metrics(
                platforms=platforms
            )

        duration = time.time() - start_time

        # 记录操作日志
        self.db.log_operation(
            module="eye.collector",
            action="full_collection",
            params={
                "platforms": platforms,
                "include_ai_search": include_ai_search,
                "include_metrics": include_metrics,
            },
            success=True,
            duration=duration,
        )

        logger.info(f"✅ 完整采集完成，耗时 {duration:.1f}s")
        return {
            "status": "success",
            "results": results,
            "duration_seconds": round(duration, 1),
            "timestamp": datetime.now().isoformat(),
        }
