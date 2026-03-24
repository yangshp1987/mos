# 👁️ Eye — 感知层 Skill

## 职责

Eye 是 MOS 的感知层，负责**从各平台采集原始数据**。Eye 只采集、不分析——它把原始数据写入数据库，由 Brain 负责后续的分析、判断、报告。

**Eye 做薄**: 它是纯粹的数据采集器，不包含任何业务逻辑判断。

## 能力边界

✅ Eye 能做：
- 爬取各平台关键词排名（通过 web-access skill）
- 追踪 AI 搜索引擎引用（百度AI搜索、豆包、Kimi、ChatGPT、Perplexity）
- 采集账号指标（粉丝、互动、曝光等）
- 查询数据库中的历史数据（只读）

❌ Eye 不做：
- ~~健康度分析~~（Brain 的职责）
- ~~竞品情报分析~~（Brain 的职责）
- ~~生成报告/看板~~（Brain 的职责）
- 发布内容、评论、点赞（Hand 的职责）
- 决定策略方案（Brain 的职责）

## 外部依赖

**web-access skill**: Eye 通过 web-access skill 访问各平台页面。web-access 提供 `browse`、`click`、`read_text`、`screenshot` 等浏览器自动化能力，Eye 不自建浏览器驱动。

**API 客户端**: 对于 Tier 2/3 平台的 API 调用，使用 `platform_connector/scripts/api_client.py`。

## 工具函数

### `collect_data(scope, platforms, keywords, include_ai_search)`

批量数据采集。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| scope | str | "full" | 采集范围: "full"(全量)/"keywords"(仅关键词)/"ai_search"(仅AI搜索)/"metrics"(仅账号指标) |
| platforms | list | None | 指定平台列表，None=全部启用平台 |
| keywords | list | None | 指定关键词列表，None=全部关键词 |
| include_ai_search | bool | True | 是否包含AI搜索追踪 |

**采集流程**:
1. 从 `project_config.yaml` 读取平台和关键词配置
2. 通过 web-access skill 连接目标平台
3. 对每个平台×每个关键词执行搜索，记录排名
4. 对每个AI搜索引擎×每个测试问题执行查询，检测引用
5. 结果写入 SQLite（keyword_rankings / ai_search_tracking 表）

**返回**:
```json
{
  "status": "success",
  "results": {
    "keyword_rankings": {"collected": 24, "total": 30},
    "ai_search": {"tracked": 15, "cited": 8, "citation_rate": 0.533},
    "account_metrics": {"platforms": {"zhihu": {...}, "xiaohongshu": {...}}}
  },
  "duration_seconds": 120.5
}
```

### `query_data(sql, params)`

数据库只读查询。

| 参数 | 类型 | 说明 |
|------|------|------|
| sql | str | SELECT 查询语句 |
| params | list | 查询参数 |

## 数据存储

所有采集数据存储在 SQLite（`data/mos.db`），通过 `shared/db_manager.py` 管理：
- `keyword_rankings` — 关键词排名追踪
- `ai_search_tracking` — AI搜索引用追踪
- `health_snapshots` — 健康度时序数据（由 Brain 写入）
- `competitor_snapshots` — 竞品数据快照（由 Brain 写入）
- `operation_logs` — 操作日志

## 脚本

- `scripts/collector.py` — 数据采集引擎（通过 web-access skill 访问平台）
