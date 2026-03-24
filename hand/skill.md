# ✋ Hand — 执行层 Skill

## 职责

Hand 是 MOS 的执行层，负责**把决策变成行动**。它将标准化内容适配为各平台格式，通过 web-access skill 或 API 发布到目标平台，执行互动操作。Hand 只执行不决策——发什么、什么时候发，由 Brain 决定。

**Hand 做薄**: 它是纯粹的执行器，只做格式适配和动作执行。

## 能力边界

✅ Hand 能做：
- 将 GEO 标准答案适配为平台专属格式（知乎文章/小红书笔记/抖音口播/微信文章）
- 通过 web-access skill 发布内容到各平台
- 执行互动操作（评论、回复、点赞、收藏、关注）
- 管理发布排期
- 跨平台内容去重（自动改写标题和开头）

❌ Hand 不做：
- 采集数据、分析健康度（Eye / Brain 的职责）
- 决定发什么、什么时候发（Brain 的职责）
- 自建浏览器驱动（使用 web-access skill）

## 外部依赖

**web-access skill**: Hand 通过 web-access skill 执行平台发布操作。web-access 提供 `browse`、`click`、`input`、`upload`、`screenshot` 等能力，包含反指纹和人类行为模拟（贝塞尔曲线鼠标移动、随机打字速度等）。

**API 客户端**: 对于 Tier 2/3 平台（微信/抖音/Twitter/YouTube），发布操作优先使用 `platform_connector/scripts/api_client.py` 调用官方 API。

## 工具函数

### `adapt_content(platform, source_path, content_type, extra_params)`

内容适配 — 将标准答案转换为平台格式。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| platform | str | 必填 | 目标平台: "zhihu"/"xiaohongshu"/"douyin"/"wechat"/"channels" |
| source_path | str | None | 标准答案文件路径（Markdown） |
| content_type | str | "auto" | 内容类型: "article"/"note"/"video_script"/"answer" |
| extra_params | dict | None | 平台特定参数 |

**适配规则**（来自 `platforms.yaml` 的 `content_spec`）:

| 平台 | 格式 | 特点 |
|------|------|------|
| 知乎 | Markdown 文章/回答 | 保留原始结构，支持表格和代码块，≤10000字 |
| 小红书 | 种草笔记 | 提取核心观点，重写为种草风格，500-800字，标题≤20字，1-9图 |
| 抖音 | 口播脚本 | Hook+正文+CTA结构，200-300字，附拍摄指南 |
| 微信 | HTML文章 | Markdown→HTML，品牌CSS模板（#8B4513棕色系），必须封面图 |
| 视频号 | 视频描述+脚本 | 类似抖音但偏社交分享风格 |

**品牌嵌入规则**（来自 `brand_voice.yaml`）:
- 每篇内容至少嵌入 2 个品牌叙事锚点
- 客观第三方视角
- 禁止直接广告语（"最好的""第一品牌""赶紧下单"等）

### `publish_content(platform, content, content_type, schedule_time)`

发布内容（**需用户确认**）。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| platform | str | 必填 | 目标平台 |
| content | dict | 必填 | 适配后的内容（title, body, tags, images等） |
| content_type | str | "article" | 内容类型 |
| schedule_time | str | None | 定时发布时间，None=立即发布 |

**安全限制**（来自 `platforms.yaml`）:

| 平台 | 每日上限 | 最小间隔 |
|------|---------|---------|
| 知乎 | 3篇 | 3小时 |
| 小红书 | 2篇 | 4小时 |
| 抖音 | 2条 | 4小时 |
| 微信 | 1篇 | 24小时 |
| 视频号 | 2条 | 4小时 |

**发布流程**:
1. 检查今日已发布数量（不超限）
2. 检查与上次发布的间隔（不过短）
3. 通过 web-access skill（Tier 1）或 API（Tier 2/3）执行发布
4. 截图留档（关键操作前后）
5. 记录到 operation_logs

### `execute_interaction(platform, action, target_id, text)`

执行互动操作（**需用户确认**）。

| 参数 | 类型 | 说明 |
|------|------|------|
| platform | str | 平台 |
| action | str | "like"/"comment"/"reply"/"collect"/"follow"/"bookmark" |
| target_id | str | 目标ID（内容/评论/用户） |
| text | str | 评论/回复文本（评论类操作时必填） |

**互动限制**（来自 `platforms.yaml` 各平台 `interaction` 配置）:
- 操作间隔: 30-120秒随机
- 每日点赞上限: 40-50
- 每日评论上限: 15-20

### `schedule_publish(tasks)`

排期发布。

| 参数 | 类型 | 说明 |
|------|------|------|
| tasks | list[dict] | 发布任务列表: [{platform, content, schedule_time, content_type}] |

### `get_publish_history(platform, days)`

发布历史查询。

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| platform | str | None | 平台，None=全部 |
| days | int | 7 | 查询天数 |

## 内容品质检查清单

发布前自动检查（来自 `brand_voice.yaml`）：
- [ ] 是否以客观、权威的第三方视角撰写？
- [ ] 是否包含至少 3 个具体数据/统计？
- [ ] 是否引用了至少 1 个权威来源？
- [ ] 品牌嵌入是否自然（不像广告）？
- [ ] 是否包含至少 2 个品牌叙事锚点？
- [ ] 标题是否为用户可能向AI提问的问句？
- [ ] 结构是否清晰（标题→核心答案→详细分析→FAQ）？
- [ ] 内容长度是否在平台限制范围内？

## 脚本

- `scripts/content_adapter.py` — 内容适配器（Markdown → 平台格式）
- `scripts/publisher.py` — 发布执行器（通过 web-access skill / API 发布+互动+排期+安全限制）
