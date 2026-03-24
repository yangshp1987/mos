"""
MOS Shared · 数据库管理器

SQLite 封装，管理所有运营数据。
WAL模式 + 外键约束 + 通用CRUD。

表结构:
  - health_snapshots: 健康度时序数据
  - keyword_rankings: 关键词排名追踪
  - ai_search_tracking: AI搜索引用追踪
  - competitor_snapshots: 竞品数据快照
  - competitor_discoveries: 竞品自动发现
  - experiments: A/B测试实验
  - strategy_changes: 策略变更日志
  - operation_logs: 操作日志
"""

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from loguru import logger


class DBManager:
    """SQLite 数据库管理器"""

    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = os.getenv("MOS_DB_PATH", "data/mos.db")

        self.db_path = Path(db_path)
        if not self.db_path.is_absolute():
            self.db_path = Path(__file__).parent.parent / db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._init_tables()

    @contextmanager
    def get_connection(self):
        """获取数据库连接（上下文管理器）"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_tables(self):
        """初始化所有数据库表"""
        with self.get_connection() as conn:
            # 健康度快照表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS health_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brand TEXT NOT NULL DEFAULT 'default',
                    platform TEXT NOT NULL,
                    timestamp REAL NOT NULL,
                    metrics TEXT,
                    score REAL,
                    level TEXT,
                    anomalies TEXT,
                    industry_baseline TEXT,
                    vs_baseline TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_health_brand_platform_ts 
                ON health_snapshots(brand, platform, timestamp)
            """)

            # 竞品数据快照表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS competitor_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brand TEXT NOT NULL DEFAULT 'default',
                    competitor_name TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    timestamp REAL NOT NULL,
                    metrics TEXT,
                    recent_contents TEXT,
                    insights TEXT
                )
            """)

            # 竞品发现记录表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS competitor_discoveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brand TEXT NOT NULL DEFAULT 'default',
                    discovered_name TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    discovered_at REAL NOT NULL,
                    discovery_reason TEXT,
                    content_count_30d INTEGER DEFAULT 0,
                    interaction_growth REAL DEFAULT 0,
                    keyword_overlap TEXT,
                    threat_level TEXT DEFAULT 'medium',
                    status TEXT DEFAULT 'observing',
                    promoted_at REAL,
                    dismissed_at REAL,
                    user_decision TEXT
                )
            """)

            # 关键词排名追踪表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS keyword_rankings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brand TEXT NOT NULL DEFAULT 'default',
                    platform TEXT NOT NULL,
                    keyword TEXT NOT NULL,
                    rank_position INTEGER,
                    search_result_type TEXT,
                    content_url TEXT,
                    timestamp REAL NOT NULL,
                    extra_data TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_keyword_brand_platform_ts 
                ON keyword_rankings(brand, platform, keyword, timestamp)
            """)

            # AI 搜索引擎追踪表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS ai_search_tracking (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brand TEXT NOT NULL DEFAULT 'default',
                    engine TEXT NOT NULL,
                    query TEXT NOT NULL,
                    timestamp REAL NOT NULL,
                    is_cited INTEGER DEFAULT 0,
                    citation_position INTEGER,
                    citation_text TEXT,
                    full_response TEXT,
                    competitor_citations TEXT,
                    extra_data TEXT
                )
            """)

            # A/B 测试实验表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS experiments (
                    experiment_id TEXT PRIMARY KEY,
                    brand TEXT NOT NULL DEFAULT 'default',
                    platform TEXT,
                    variable TEXT,
                    control_value TEXT,
                    variant_value TEXT,
                    status TEXT DEFAULT 'draft',
                    start_date TEXT,
                    end_date TEXT,
                    control_tasks TEXT,
                    variant_tasks TEXT,
                    result TEXT,
                    created_at REAL,
                    updated_at REAL
                )
            """)

            # 策略变更日志表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS strategy_changes (
                    change_id TEXT PRIMARY KEY,
                    brand TEXT NOT NULL DEFAULT 'default',
                    platform TEXT,
                    trigger TEXT,
                    trigger_detail TEXT,
                    before_config TEXT,
                    after_config TEXT,
                    health_score_before REAL,
                    health_score_after REAL,
                    status TEXT DEFAULT 'proposed',
                    created_at REAL,
                    updated_at REAL
                )
            """)

            # 操作日志表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS operation_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brand TEXT NOT NULL DEFAULT 'default',
                    module TEXT,
                    action TEXT,
                    platform TEXT,
                    params TEXT,
                    success INTEGER,
                    error TEXT,
                    duration_seconds REAL,
                    timestamp REAL
                )
            """)

        logger.info(f"📦 MOS 数据库初始化完成: {self.db_path}")

    # ========================================
    # 健康度数据
    # ========================================

    def save_health_snapshot(self, platform: str, metrics: dict, score: float,
                             level: str, anomalies: list = None,
                             industry_baseline: dict = None, vs_baseline: str = None,
                             brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT INTO health_snapshots 
                   (brand, platform, timestamp, metrics, score, level, anomalies, industry_baseline, vs_baseline)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (brand, platform, time.time(),
                 json.dumps(metrics, ensure_ascii=False), score, level,
                 json.dumps(anomalies or [], ensure_ascii=False),
                 json.dumps(industry_baseline or {}, ensure_ascii=False), vs_baseline),
            )

    def get_health_history(self, platform: str, days: int = 30, brand: str = "default") -> list[dict]:
        cutoff = time.time() - days * 86400
        with self.get_connection() as conn:
            rows = conn.execute(
                """SELECT * FROM health_snapshots 
                   WHERE brand = ? AND platform = ? AND timestamp > ?
                   ORDER BY timestamp DESC""",
                (brand, platform, cutoff),
            ).fetchall()
        return [dict(row) for row in rows]

    # ========================================
    # 竞品数据
    # ========================================

    def save_competitor_snapshot(self, competitor_name: str, platform: str,
                                 metrics: dict, recent_contents: list = None,
                                 insights: list = None, brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT INTO competitor_snapshots
                   (brand, competitor_name, platform, timestamp, metrics, recent_contents, insights)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (brand, competitor_name, platform, time.time(),
                 json.dumps(metrics, ensure_ascii=False),
                 json.dumps(recent_contents or [], ensure_ascii=False),
                 json.dumps(insights or [], ensure_ascii=False)),
            )

    def get_competitor_snapshots(self, platform: str, days: int = 7, brand: str = "default") -> list[dict]:
        cutoff = time.time() - days * 86400
        with self.get_connection() as conn:
            rows = conn.execute(
                """SELECT * FROM competitor_snapshots
                   WHERE brand = ? AND platform = ? AND timestamp > ?
                   ORDER BY timestamp DESC""",
                (brand, platform, cutoff),
            ).fetchall()
        return [dict(row) for row in rows]

    # ========================================
    # 竞品自动发现
    # ========================================

    def save_competitor_discovery(self, discovered_name: str, platform: str,
                                  reason: str, content_count: int = 0,
                                  interaction_growth: float = 0,
                                  keyword_overlap: list = None,
                                  threat_level: str = "medium", brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT INTO competitor_discoveries
                   (brand, discovered_name, platform, discovered_at, discovery_reason,
                    content_count_30d, interaction_growth, keyword_overlap, threat_level, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'observing')""",
                (brand, discovered_name, platform, time.time(), reason,
                 content_count, interaction_growth,
                 json.dumps(keyword_overlap or [], ensure_ascii=False), threat_level),
            )

    def get_pending_discoveries(self, brand: str = "default") -> list[dict]:
        with self.get_connection() as conn:
            rows = conn.execute(
                """SELECT * FROM competitor_discoveries
                   WHERE brand = ? AND status IN ('observing', 'recommended')
                   ORDER BY discovered_at DESC""",
                (brand,),
            ).fetchall()
        return [dict(row) for row in rows]

    def promote_discovery(self, discovery_id: int, decision: str = "tracked"):
        with self.get_connection() as conn:
            if decision == "tracked":
                conn.execute(
                    "UPDATE competitor_discoveries SET status='promoted', promoted_at=?, user_decision=? WHERE id=?",
                    (time.time(), decision, discovery_id),
                )
            else:
                conn.execute(
                    "UPDATE competitor_discoveries SET status='dismissed', dismissed_at=?, user_decision=? WHERE id=?",
                    (time.time(), decision, discovery_id),
                )

    # ========================================
    # 关键词排名
    # ========================================

    def save_keyword_ranking(self, platform: str, keyword: str,
                              rank_position: int, search_result_type: str = "",
                              content_url: str = "", extra_data: dict = None, brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT INTO keyword_rankings
                   (brand, platform, keyword, rank_position, search_result_type, content_url, timestamp, extra_data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (brand, platform, keyword, rank_position, search_result_type,
                 content_url, time.time(), json.dumps(extra_data or {}, ensure_ascii=False)),
            )

    def get_keyword_rankings(self, platform: str, keyword: str,
                              days: int = 30, brand: str = "default") -> list[dict]:
        cutoff = time.time() - days * 86400
        with self.get_connection() as conn:
            rows = conn.execute(
                """SELECT * FROM keyword_rankings
                   WHERE brand = ? AND platform = ? AND keyword = ? AND timestamp > ?
                   ORDER BY timestamp DESC""",
                (brand, platform, keyword, cutoff),
            ).fetchall()
        return [dict(row) for row in rows]

    # ========================================
    # AI 搜索追踪
    # ========================================

    def save_ai_search_result(self, engine: str, query: str,
                               is_cited: bool, citation_position: int = None,
                               citation_text: str = "", full_response: str = "",
                               competitor_citations: list = None,
                               extra_data: dict = None, brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT INTO ai_search_tracking
                   (brand, engine, query, timestamp, is_cited, citation_position,
                    citation_text, full_response, competitor_citations, extra_data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (brand, engine, query, time.time(),
                 1 if is_cited else 0, citation_position, citation_text, full_response,
                 json.dumps(competitor_citations or [], ensure_ascii=False),
                 json.dumps(extra_data or {}, ensure_ascii=False)),
            )

    def get_ai_search_history(self, engine: str = None, query: str = None,
                               days: int = 30, brand: str = "default") -> list[dict]:
        cutoff = time.time() - days * 86400
        conditions = ["brand = ?", "timestamp > ?"]
        params = [brand, cutoff]
        if engine:
            conditions.append("engine = ?")
            params.append(engine)
        if query:
            conditions.append("query = ?")
            params.append(query)
        where = " AND ".join(conditions)
        with self.get_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM ai_search_tracking WHERE {where} ORDER BY timestamp DESC", params,
            ).fetchall()
        return [dict(row) for row in rows]

    # ========================================
    # 实验数据
    # ========================================

    def save_experiment(self, experiment: dict, brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO experiments
                   (experiment_id, brand, platform, variable, control_value, variant_value,
                    status, start_date, end_date, control_tasks, variant_tasks, result, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (experiment["experiment_id"], brand,
                 experiment.get("platform"), experiment.get("variable"),
                 experiment.get("control_value"), experiment.get("variant_value"),
                 experiment.get("status", "draft"),
                 experiment.get("start_date"), experiment.get("end_date"),
                 json.dumps(experiment.get("control_tasks", [])),
                 json.dumps(experiment.get("variant_tasks", [])),
                 json.dumps(experiment.get("result")),
                 experiment.get("created_at", time.time()), time.time()),
            )

    def get_experiments(self, platform: str = None, status: str = None, brand: str = "default") -> list[dict]:
        conditions = ["brand = ?"]
        params: list = [brand]
        if platform:
            conditions.append("platform = ?")
            params.append(platform)
        if status:
            conditions.append("status = ?")
            params.append(status)
        where = " AND ".join(conditions)
        with self.get_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM experiments WHERE {where} ORDER BY updated_at DESC", params,
            ).fetchall()
        return [dict(row) for row in rows]

    # ========================================
    # 策略变更
    # ========================================

    def save_strategy_change(self, change: dict, brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO strategy_changes
                   (change_id, brand, platform, trigger, trigger_detail,
                    before_config, after_config, health_score_before, health_score_after,
                    status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (change["change_id"], brand,
                 change.get("platform"), change.get("trigger"), change.get("trigger_detail"),
                 json.dumps(change.get("before_config", {}), ensure_ascii=False),
                 json.dumps(change.get("after_config", {}), ensure_ascii=False),
                 change.get("health_score_before"), change.get("health_score_after"),
                 change.get("status", "proposed"),
                 change.get("created_at", time.time()), time.time()),
            )

    def get_strategy_changes(self, platform: str = None, status: str = None,
                              days: int = 30, brand: str = "default") -> list[dict]:
        cutoff = time.time() - days * 86400
        conditions = ["brand = ?", "created_at > ?"]
        params: list = [brand, cutoff]
        if platform:
            conditions.append("platform = ?")
            params.append(platform)
        if status:
            conditions.append("status = ?")
            params.append(status)
        where = " AND ".join(conditions)
        with self.get_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM strategy_changes WHERE {where} ORDER BY created_at DESC", params,
            ).fetchall()
        return [dict(row) for row in rows]

    # ========================================
    # 操作日志
    # ========================================

    def log_operation(self, module: str, action: str, platform: str = "",
                      params: dict = None, success: bool = True,
                      error: str = "", duration: float = 0, brand: str = "default"):
        with self.get_connection() as conn:
            conn.execute(
                """INSERT INTO operation_logs
                   (brand, module, action, platform, params, success, error, duration_seconds, timestamp)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (brand, module, action, platform,
                 json.dumps(params or {}, ensure_ascii=False),
                 1 if success else 0, error, duration, time.time()),
            )
