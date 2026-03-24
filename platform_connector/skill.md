# 🌐 Platform Connector — 平台连接底座

## 定位

Platform Connector 是 MOS 的**平台连接底座**，为 Eye 和 Hand 提供平台访问的两种方式：

1. **web-access skill**（Tier 1/2 读）: 浏览器自动化，由外部 web-access skill 提供
2. **API 客户端**（Tier 2/3 写）: 官方 API 调用，由 `scripts/api_client.py` 实现

## 内聚原则

平台连接是一个完整的领域，所有相关代码和配置都内聚在此目录下：
- **connector.py**: 薄封装层，根据平台 Tier 路由到 web-access 或 API
- **api_client.py**: API 客户端（OAuth2 + Token 刷新 + 限流 + 重试）
- **config/platforms.yaml**: 平台配置（账号、发布限制、健康指标权重）
- **config/selectors/**: 各平台 CSS/XPath 选择器

Eye 和 Hand 通过 `connector.py` 或直接使用 `api_client.py` 访问平台，不需要关心连接细节。

## 平台连接分层

```yaml
Tier 1 — web-access skill 直接驱动:
  zhihu:     { read: "web-access", write: "web-access" }
  xiaohongshu: { read: "web-access", write: "web-access" }

Tier 2 — API 优先 + web-access 兜底:
  wechat:    { read: "web-access", write: "api" }
  douyin:    { read: "web-access", write: "api" }
  channels:  { read: "web-access", write: "api" }

Tier 3 — 纯 API:
  twitter:   { read: "api", write: "api" }
  youtube:   { read: "api", write: "api" }
```

## 脚本

- `scripts/connector.py` — 统一连接管理器（薄封装：平台Tier判断 + 路由到 web-access 或 API）
- `scripts/api_client.py` — API 客户端（OAuth2 + Token 刷新 + 限流 + 重试）

## 配置

- `config/platforms.yaml` — 平台配置（账号信息、发布限制、操作间隔、健康指标权重）
- `config/selectors/` — 各平台 CSS/XPath 选择器
  - `selectors/zhihu.yaml`
  - `selectors/xiaohongshu.yaml`
  - `selectors/douyin.yaml`
  - `selectors/wechat.yaml`

## 已移除

- ~~`scripts/web_driver.py`~~ — 由 web-access skill 替代

## web-access skill 能力参考

web-access skill 基于 Camoufox（反指纹浏览器），提供以下能力：

| 能力 | 说明 |
|------|------|
| `browse(url)` | 打开页面 |
| `click(selector)` | 点击元素 |
| `input(selector, text)` | 输入文字（模拟人类打字速度） |
| `screenshot()` | 截图 |
| `scroll(direction, distance)` | 滚动页面 |
| `read_text(selector)` | 读取元素文本 |
| `upload(selector, file)` | 上传文件 |
| `wait(selector)` | 等待元素出现 |

**内置反检测**: 贝塞尔曲线鼠标轨迹、随机打字速度、随机滚动停顿、浏览器指纹伪装。


