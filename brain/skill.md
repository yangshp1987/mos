# 🧠 Brain — 决策层 Skill

## 职责

Brain 是 MOS 的决策层，负责**所有分析、判断、决策、报告**。它基于 Eye 采集的原始数据，进行健康度分析、竞品情报分析、运营报告生成、策略推理、A/B 测试管理。

**Brain 做厚**: 凡是需要"动脑子"的事，都是 Brain 的职责。

## 能力边界

✅ Brain 能做：
- **健康度分析**: 加权评分（0-100）、异常检测、趋势判断
- **竞品情报**: 追踪已知竞品、自动发现新竞品、威胁评估
- **运营看板**: 生成日报/周报，核心指标概览
- **策略推理**: 综合分析数据，识别改进机会，生成可操作方案
- **A/B 测试**: 设计实验、统计分析（Welch's t-test、Cohen's d）、推荐高价值实验
- **评估-优化闭环**: 对比执行前后数据，自动微调策略参数
- **策略配置管理**: 读写 strategies/ 目录下的 YAML 配置

❌ Brain 不做：
- 采集数据（Eye 的职责）
- 发布内容、互动操作（Hand 的职责）
- 管理浏览器会话（web-access skill 的职责）

## 工具函数

### `analyze_health(platform)`

健康度分析。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| platform | str | None | 指定平台，None=分析全部平台 |

**分析维度**（权重来自 `platforms.yaml`）:
- 知乎: 威尔逊得分(35%) + 领域权重(25%) + 盐值(20%) + 推荐量(20%)
- 小红书: 曝光量(30%) + 互动率/CES(30%) + 收录率(20%) + 搜索排名(20%)
- 抖音: 完播率(40%) + 互动率(25%) + 推荐流量(20%) + 涨粉率(15%)
- 微信: 阅读量(25%) + 完读率(25%) + 分享率(25%) + 关注转化(25%)
- 视频号: 完播率(30%) + 社交分享(25%) + 互动率(20%) + 推荐流量(15%) + 涨粉率(10%)

**异常检测规则**: 来自 `platforms.yaml` 中各平台的 `anomaly_rules`。

**输出**: 
```json
{
  "platforms": {"zhihu": {"score": 78, "level": "good", "trend": "up", ...}},
  "overall_score": 72,
  "anomalies": [{"platform": "xiaohongshu", "metric": "exposure", "severity": "red", ...}]
}
```

### `analyze_competitors(action, competitor_name, platforms)`

竞品情报。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| action | str | "report" | "report"(简报)/"discover"(自动发现)/"add"(添加)/"remove"(移除) |
| competitor_name | str | None | 竞品名称（add/remove时必填） |
| platforms | list | None | 指定平台 |

**自动发现条件**（来自 `project_config.yaml`）:
- 30天内发布 ≥10 篇相关内容
- 互动增速 ≥100%
- 覆盖 ≥2 个我方核心关键词
- 观察期 7 天后推荐

### `generate_report(report_type, time_range)`

报告生成。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| report_type | str | "daily" | "daily"(日报)/"weekly"(周报)/"custom"(自定义) |
| time_range | str | None | 自定义范围: "7d"/"30d"/"2026-03-01~2026-03-18" |

**日报结构**: 核心指标概览 → 平台健康度 → 关键词排名变化 → AI搜索引用 → 异常告警 → 竞品动态摘要
**周报结构**: 本周总结 → 趋势分析 → 竞品对比 → 策略回顾 → 下周建议

### `run_strategy(action, proposal_id, feedback)`

策略引擎。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| action | str | "analyze" | "analyze"(分析)/"approve"(通过)/"reject"(驳回)/"list"(列表)/"history"(历史) |
| proposal_id | str | None | 方案ID（approve/reject时必填） |
| feedback | str | None | 驳回原因或修改意见 |

**策略分析流程**:
1. 调用 `analyze_health()` 获取最新健康度数据
2. 检查各平台异常和趋势
3. 读取当前策略配置（`strategies/*.yaml`）
4. 综合分析后返回**结构化上下文** — 不直接输出方案
5. 由你（MOS Agent）根据上下文推理出具体策略建议
6. 用户确认后标记为 approved，Hand 可以执行

**审批状态**: `proposed` → `approved` / `rejected` → `executed` → `evaluated`

### `manage_experiment(action, variable, platform, experiment_id, params)`

A/B 测试管理。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| action | str | "list" | "create"(创建)/"start"(启动)/"pause"(暂停)/"resume"(恢复)/"analyze"(分析)/"list"(列表)/"recommend"(推荐) |
| variable | str | None | 测试变量（create时必填）: "publish_time"/"content_style"/"title_format"/... |
| platform | str | None | 测试平台（create时必填） |
| experiment_id | str | None | 实验ID |
| params | dict | None | 实验参数 |

**统计分析**:
- 参数检验: Welch's t-test（不假设方差齐性）
- 非参数检验: Mann-Whitney U test
- 效果量: Cohen's d（0.2=小/0.5=中/0.8=大）
- 置信区间: 95% CI

### `read_strategy_config(strategy_name)`

读取策略配置。

| 参数 | 类型 | 说明 |
|------|------|------|
| strategy_name | str | 策略名称（对应 `strategies/` 下的 YAML 文件名） |

### `write_strategy_config(strategy_name, key, value)`

修改策略参数。

| 参数 | 类型 | 说明 |
|------|------|------|
| strategy_name | str | 策略名称 |
| key | str | 配置键路径（支持 dot notation: "publish.best_times.zhihu"） |
| value | any | 新值 |

## 评估-优化闭环

```
Brain 生成策略 → 用户审批 → Hand 执行 → Eye 采集效果
    ↑                                        ↓
    ← Brain 评估器（对比执行前后数据）← ←  ← ←
    ↑
    ← Brain 优化器（调整策略参数）
```

- **评估器** (每周日 20:00): 对比本周策略执行前后的关键指标变化，评估策略有效性
- **优化器** (每周日 21:00): 根据评估结果和 A/B 测试结论，微调策略参数（单次最大调整 ±5%）

## 脚本

- `scripts/strategy_engine.py` — 策略引擎（分析+审批+配置管理）
- `scripts/experiment_manager.py` — A/B测试管理（设计+统计+推荐）
- `scripts/health_analyzer.py` — 健康度分析器（加权评分+异常检测+趋势）
- `scripts/competitor_tracker.py` — 竞品追踪器（指标追踪+自动发现+威胁评估）
- `scripts/report_generator.py` — 报告生成器（日报/周报 Markdown）
