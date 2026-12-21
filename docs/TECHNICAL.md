# BayRent 技术文档

本文档描述 V1.0 MVP 当前实现，面向需要维护、调试或继续迭代项目的开发者。项目目标是：在 Windows 本机使用一个关键词定期读取小红书搜索结果，按帖子 ID 去重，并通过桌面提示或可选 Bark 通知新帖子。

## 1. 范围与边界

当前版本只做单关键词监控、最新排序、静默建档、跨重启去重、可打开的帖子链接和失败可见性。程序不自动联系房东，不绕过登录、验证或访问限制，也不包含 AI 分析、云端部署、管理面板或多平台通知。

真实登录、验证码、Bark Device Key 和设备确认都由用户在本机完成。浏览器 session、数据库和日志只保存在本机，不应提交到 Git 或分享给他人。

## 2. 运行结构

```text
start.cmd
  └─ monitor.py: main()
       ├─ select_region()                  选择中国/海外账号
       ├─ create_site_adapter()            创建区域适配器
       ├─ launch_persistent_context()      复用对应浏览器 session
       └─ 轮询
            ├─ MonitorFacade.scan()
            │    ├─ navigate_to_search()   打开并等待搜索页
            │    ├─ guard()                检查登录/验证/访问限制
            │    ├─ adapter.select_latest()
            │    └─ adapter.extract()      提取帖子 ID、标题
            ├─ record()                    SQLite 建档与去重
            └─ deliver() / notify()        桌面提示与可选 Bark
```

源码入口是项目根目录的 `monitor.py`，测试在 `test_monitor.py`。`start.cmd` 负责切换到项目目录、创建虚拟环境、安装依赖和 Chromium，然后启动 Python 程序。

## 3. 区域适配器

`MonitorFacade` 是主流程使用的门面。主流程不直接判断页面是中国版还是海外版，站点差异由适配器处理。

| 区域 | 适配器 | 入口 | 浏览器 session |
| --- | --- | --- | --- |
| 中国账号 | `ChinaSiteAdapter` | `https://www.xiaohongshu.com` | `%LOCALAPPDATA%\\BayRent\\browser` |
| 海外账号 | `OverseasSiteAdapter` | `https://www.rednote.com/zh` | `%LOCALAPPDATA%\\BayRent\\browser-overseas` |

两个区域共用 `%LOCALAPPDATA%\\BayRent\\history.db`，不共用浏览器登录状态。帖子通过 ID 去重，因此同一个帖子被不同区域账号看到时不会重复建档或重复提醒。

### 3.1 搜索与最新排序

1. 适配器生成搜索 URL。
2. `navigate_to_search()` 等待页面加载。
3. `guard()` 检查登录提示、验证码和访问限制。
4. `select_latest()` 选择并确认“最新”选项已选中。
5. `extract()` 从已经加载的卡片中读取帖子 ID 和标题。

中国版和海外版的排序入口可能不同，但都必须在点击后确认选中状态。无法确认时不会把默认顺序当作最新结果，也不会建立本轮记录。

### 3.2 国内搜索 URL 规范化容错

国内页面可能把：

```text
/search_result?keyword=湾区转租
```

规范化为：

```text
/search_result/?keyword=湾区转租
```

浏览器会因此触发第二次导航，Playwright 可能把第一次 `goto` 报告为“interrupted by another navigation”。`navigate_to_search()` 只在以下条件同时满足时恢复：

- 实际 URL 与目标 URL 是同一 host；
- 路径仅存在尾斜杠差异；
- `keyword` 参数相同。

恢复时写入 `WARNING`，等待 `domcontentloaded` 后继续。若实际跳转到 `rednote.com`、登录验证页或其他不匹配 URL，则保留异常并进入原有暂停/重试流程。

## 4. 数据模型与去重

数据目录：`%LOCALAPPDATA%\\BayRent`。

SQLite 启动时创建以下表：

```sql
CREATE TABLE sources(
  q TEXT PRIMARY KEY
);

CREATE TABLE notes(
  id TEXT PRIMARY KEY,
  q TEXT,
  title TEXT,
  url TEXT,
  status TEXT,
  found TEXT DEFAULT (datetime('now','localtime'))
);
```

`record()` 的关键规则：

- `notes.id` 是主键，帖子 ID 冲突时不重复插入；
- 关键词第一次出现时，符合条件的帖子标为 `baseline`，静默建档；
- 标题命中 `exclude` 时标为 `excluded`；
- 后续新帖子标为 `pending`，由 `deliver()` 发送；
- 通知成功后更新为 `sent`；
- 监控重启后继续使用同一个数据库，因此不会重复提醒已经发送的帖子。

旧的海外历史库如存在，会在启动时合并到共享 `history.db`，仍按帖子 ID 合并。

## 5. 登录与浏览器生命周期

程序使用 Playwright 的 persistent context：

```python
pw.chromium.launch_persistent_context(
    str(profile_dir),
    headless=False,
)
```

浏览器目录只保存登录 session，不写入仓库。启动后程序打开所选区域的入口，用户在浏览器中完成登录后回终端按回车。后续启动会复用该区域目录中的 session；如果站点要求重新登录、验证码或限制访问，程序会显示原因并暂停。

不要复制、提交或通过聊天发送浏览器目录、Cookie、验证码或登录凭据。

## 6. 通知与隐私

### 桌面通知

默认使用 Windows `winsound.MessageBeep()` 和终端输出。无 Bark Key 时，程序仍然可以完成本地监控和日志记录。

### Bark 通知

用户可以输入 Bark Device Key 或完整推送网址。Key 只存在当前进程内：

- 不写入 `config.json`；
- 不写入 `activity.log` 或 `errors.log`；
- 不提交 Git；
- 启动时先发送测试通知，用户确认收到后才继续。

帖子通知只发送公开帖子链接，不带搜索过程中的查询参数。

## 7. 日志与错误恢复

日志目录是项目根目录下的 `log`：

- `log/activity.log`：所有运行状态；
- `log/errors.log`：错误记录，保留最近 200 条。

日志等级约定：

| 等级 | 用途 |
| --- | --- |
| `INFO` | 启动、正常检查、排序确认、读取结果、轮询完成 |
| `WARNING` | 自动退避重试、页面诊断、国内 URL 规范化恢复 |
| `ERROR` | 监控暂停、浏览器关闭、登录/验证失败、Bark 发送失败 |

普通临时错误最多按 30 秒、60 秒、120 秒退避重试。登录失效、验证码、访问限制、推送失败等需要人工处理的情况不会被高频自动绕过。每次失败都不会建立本轮记录，避免错误页面污染去重历史。

## 8. 配置

项目根目录 `config.json` 控制运行参数：

| 字段 | 作用 |
| --- | --- |
| `keywords` | 搜索关键词列表；V1.0 建议只使用一个关键词 |
| `minutes` | 轮询间隔，必须大于等于 1 |
| `budget` | 从标题中的美元价格生成提示，不是硬过滤 |
| `exclude` | 标题包含这些词时标记为排除 |
| `latest_required` | 是否强制确认最新排序，默认 `true` |

修改配置后需要重新启动 `start.cmd`。不要把 Bark Key、Cookie 或浏览器数据写入配置文件。

## 9. 测试与验收

运行全部测试：

```powershell
.venv\\Scripts\\python.exe -m unittest -v test_monitor.py
```

或者运行：

```powershell
test.cmd
```

当前测试覆盖：

- 中国/海外区域 URL 与适配器工厂；
- 海外 `/zh/search_result/<ID>` 帖子路径；
- “最新”选中状态和透明节点过滤；
- 同一帖子跨关键词/跨账号按 ID 去重；
- 首轮静默、待发送队列和 Bark 失败处理；
- 日志等级与错误日志 200 条上限；
- 国内搜索 URL 规范化恢复，以及跨站点跳转保护；
- 合成 HTML 浏览器交互回归。

发布依据以 [docs/ACCEPTANCE.md](ACCEPTANCE.md) 为准。模拟测试通过不等于 Bark 真机、连续三轮或真实新增帖子的验收通过。

## 10. 常见排查

### 页面提示需要登录或验证

在弹出的所选区域浏览器中完成处理，回终端按回车。不要复制 Cookie，也不要绕过验证或进行高频重试。

### 日志显示搜索导航中断

如果实际 URL 只是同站点搜索路径多了尾斜杠，程序会记录 `WARNING 搜索页 URL 已规范化` 并继续。若 URL 指向登录验证页、另一站点或其他路径，应查看 `errors.log` 并按提示处理。

### 看不到日志目录

先启动一次程序；`log` 目录会在配置日志时自动创建。目录位置是项目根目录下的 `D:\\BayRent\\log`，而不是 `%LOCALAPPDATA%\\BayRent`。

### 停止程序

在运行 `start.cmd` 的窗口按 `Ctrl+C`。不要直接操作弹出的浏览器窗口；浏览器由程序控制，登录或验证时按终端提示操作。

## 11. 继续开发约束

后续改动应保持：先添加能复现问题的测试，再做最小修改；通过测试后更新 README、BACKLOG、HANDOFF 和必要的 CHANGELOG。V1.0 未完成前不扩展 AI、仪表盘、云部署、多平台通知等 V2.0 功能。
