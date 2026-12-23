# BayRent

BayRent is a Windows desktop utility for finding rentals and sublets on Xiaohongshu/RedNote. It tracks search terms for cities worldwide and alerts you when it finds new posts. Availability depends on what people post on the selected site.

> V3.0 development has started with custom rental search terms. The project remains in pre-release.

## V3.0 · Custom rental searches

Enter a city and search term at startup to follow rentals or sublets for the current session. Press Enter to use your configured defaults. The first scan for a new keyword is silent, and listings are deduplicated across keywords and account regions by post ID.

The project owner verified custom searches on their Windows machine. Automated tests cover Chinese and English queries, both site adapters, and startup behavior. Real search results and “Latest” sorting still need separate verification for each account region.

## V2.0 · Local AI analysis

Implemented:

- Pluggable `AnalysisProvider` interface with local Ollama and an OpenAI-compatible extension point.
- Structured extraction for rent, pets, cooking, laundry, and space information.
- Space classification split into layout (`studio`, `1b1b`, `2b2b`, `room`), housing type (`adu`, `apartment`, `house`, `condo`), and arrangement (`entire_unit`, `private_room`, `shared_room`).
- Local Ollama analysis opens newly queued posts and checks evidence against the title and visible body. The summary can include total rent, stated per-person rent, move-in, lease end, and utilities.
- SQLite caching by note ID, provider, and model, so the same post is not analyzed repeatedly.
- Windows setup scripts for Python, Playwright/Chromium, Ollama, and an optional local model download.
- Three synthetic rental listings verified with the local `gemma3:4b` model; the current full suite passes 35/35.

Still in progress:

- Measure room-type coverage on a small set of real, user-approved titles without storing private posts.
- Verify the complete AI-enabled monitoring and notification experience when `analysis.enabled` is turned on.
- Complete the remaining V1.0 acceptance items independently from the V2.0 model tests.

Not in this iteration: image/OCR analysis, dashboards, cloud deployment, and multi-platform notification channels.

## Features

- Enter a rental or sublet search term at startup. Press Enter to use the configured defaults.
- Startup account-region selection:
  - China: `https://www.xiaohongshu.com`
  - Overseas: `https://www.rednote.com/zh`
- Region-specific adapters for search URLs, “Latest” sorting, card extraction, and public note links.
- Optional local-LLM analysis for explainable rent, pet, cooking, laundry, and space-type facts; every result keeps evidence and uses “unknown” instead of guessing.
- Silent baseline creation on the first round; later rounds notify only newly discovered posts.
- SQLite deduplication by note ID, preserved across restarts and shared by both account regions.
- Windows desktop notification and optional Bark mobile notification.
- Visible pause reasons and local activity/error logs for login failures, access limits, network errors, and page-structure changes.
- Same-site search URL normalization is handled as a recoverable navigation event; cross-site redirects remain errors.

## Requirements

- Windows 10/11
- Python 3.10 or newer; Python 3.12 is recommended
- Network access to Xiaohongshu or RedNote
- Optional for V2.0 analysis: Ollama and a local model
- Optional: access to the Bark service for mobile notifications

## Quick start

1. Download or clone the repository and open a terminal in the project directory.
2. For a new installation, double-click `setup.cmd`. It creates `.venv`, installs Playwright/Chromium, installs Ollama, and optionally downloads `gemma3:4b`.
3. Start the monitor with `start.cmd`.
4. Select the account region: `1` for China or `2` for Overseas.
5. Enter a search term such as `LA转租`, `丹佛出租`, or `Atlanta apartment for rent`. It applies to the current run. Press Enter to use the default keyword list.
6. Enter a Bark Device Key for mobile notifications, or press Enter for local notifications.
7. Log in to the selected account in the browser and return to the terminal to press Enter.
8. Confirm that “Latest” is selected and that the titles match your search. Each new search term starts with a silent baseline. Press `Ctrl+C` to stop.

The deployment details and manual Ollama commands are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). If the dependencies are already installed, `start.cmd` can be used directly.

Run offline tests with:

```powershell
test.cmd
```

Or:

```powershell
.venv\Scripts\python.exe -m unittest discover -p "test*.py" -v
```

## When will I get a notification?

Choose the account region to select Xiaohongshu or RedNote, then enter a search term for the city and type of listing you want. The first successful scan for each keyword quietly records the listings it can see. Later scans notify you about eligible listings whose post IDs BayRent has never seen. The history persists across restarts and is shared across keywords and account regions.

| Search | Listings found | Notification |
| --- | --- | --- |
| First scan for Denver rentals (`丹佛出租`) | A and B | None. A and B are recorded in the baseline. |
| Next scan for Denver rentals | A, B, and new listing C | C only. |
| First scan for Denver sublets (`丹佛转租`) | C and previously unseen D | None. C has already been sent, and D is recorded in the new keyword's baseline. |
| Next scan for Denver sublets | C, D, and previously unseen E | E only. |

For listings queued for notification, optional local Ollama reads the visible post body and summarizes details such as rent, move-in date, and lease end. Each alert includes a link to the original post. Learn more in the [technical documentation](docs/TECHNICAL.md).

## Configuration

Edit `config.json` and restart the monitor:

| Field | Description |
| --- | --- |
| `keywords` | Default keyword list used when you press Enter at startup. |
| `minutes` | Minimum delay after a completed round; must be at least 1. |
| `minutes_max` | Maximum delay after a completed round; must be greater than or equal to `minutes`. |
| `exclude` | Titles containing these terms are excluded. |
| `budget` | Used only to annotate dollar prices found in titles; it is not a hard filter. |
| `latest_required` | Defaults to `true`; the monitor must confirm “Latest” before reading results. |
| `analysis` | Optional content-analysis provider configuration; disabled by default until a local model is installed and verified. |

## Account regions and sessions

China and Overseas use separate persistent browser profiles:

- China: `%LOCALAPPDATA%\BayRent\browser`
- Overseas: `%LOCALAPPDATA%\BayRent\browser-overseas`

Both regions share `%LOCALAPPDATA%\BayRent\history.db` and deduplicate by note ID, so switching accounts does not create duplicate reminders for the same post.

The implementation uses the `MonitorFacade` facade with `ChinaSiteAdapter` and `OverseasSiteAdapter`. The adapters share database and notification behavior while keeping site-specific page selectors separate.

## Notifications and privacy

Desktop notification is enabled by default. The first round for a keyword creates a silent baseline so historical posts are not reported as new.

Bark input accepts a Device Key or a complete push URL. It is not an Apple APNs Device Token. The key is entered only at runtime and is not written to configuration, logs, or Git. The program sends a test notification before continuing.

### Optional local LLM analysis

V2.0 uses a provider interface. The first provider is local Ollama, configured under `analysis` in `config.json`. It analyzes explicit evidence for rent, pets, cooking, laundry, and space type, then stores a structured result by note ID. Missing evidence is returned as `unknown`; the model is not allowed to invent facts.

AI analysis is disabled by default. Set `analysis.enabled` to `true` to enable it after installing a local model. If the body is unavailable, BayRent logs a warning and analyzes the title. The optional `openai_compatible` provider receives titles only. Bark receives the summary when enabled.

The opt-in local integration test uses three synthetic rental listings and calls the real Ollama model:

```powershell
$env:BAYRENT_RUN_OLLAMA_TEST = "1"
.venv\Scripts\python.exe -m unittest -v test_analysis.AnalysisTests.test_local_ollama_classifies_synthetic_listings
```

## Recovery and logging

If local Ollama is unavailable, new-post alerts still include the original title and link. A Bark connection that could not be established is retried after 30, 60, and 120 seconds. Confirmed requests are recorded as sent. If a request times out after it may have been submitted, BayRent logs the post link for verification and holds that notification for review.

After each successful round, the monitor waits a random interval of 5–20 minutes by default, as configured by `minutes` and `minutes_max`. Temporary page-load failures use the same 30/60/120-second backoff. Login failures, verification pages, and access restrictions pause monitoring. An explicit Bark rejection or exhausted connection retries leave the post pending for manual recovery.

Logs are stored in the project directory:

- `log/activity.log`: runtime records with `INFO`, `WARNING`, and `ERROR` levels.
- `log/errors.log`: the latest 200 error records.

The domestic site may normalize `/search_result` to `/search_result/`. A same-host, same-keyword normalization is logged as a warning and allowed to continue. A redirect to another site remains an error.

## Local data

Local data is stored under `%LOCALAPPDATA%\BayRent`:

- `history.db`: sources, notes, and notification states
- `browser` / `browser-overseas`: persistent login sessions
- Project-local `log`: activity and error logs

Do not share browser profiles, cookies, databases, logs, credentials, or Bark keys. The repository `.gitignore` excludes local runtime data.

## Known limitations and project status

- Monitoring stops when the computer sleeps, the process exits, or the site is unavailable.
- Only cards already loaded on the page are read.
- Login, verification, and access restrictions require user action; the program does not bypass them.
- Real Bark delivery failure recovery, three-round continuous operation, and every A2/A3/A5 acceptance item remain tracked in the acceptance checklist.
- AI analysis is a V2.0 work in progress. Dashboards, cloud deployment, and multi-platform notifications remain out of scope for the current iteration.

See the [acceptance checklist](docs/ACCEPTANCE.md), [handoff notes](docs/HANDOFF.md), [technical documentation](docs/TECHNICAL.md), and [BACKLOG](BACKLOG.md) for the current development status.

This project is for personal use. Follow Xiaohongshu/RedNote access rules and account terms.

---

# BayRent 中文说明

BayRent 是一个运行在 Windows 上的小红书/RedNote 找房提醒工具。你可以搜索全球不同城市的出租和转租信息，有新帖时收到提醒。搜索结果取决于所选站点上已有的帖子。

> 当前状态：V3.0 开发已启动，支持自定义租房搜索词。项目仍处于预发布阶段。

## V3.0 · 自定义找房搜索

启动时可以输入城市和房源关键词，在本次运行中监控出租或转租信息。直接回车使用默认配置。每个新关键词首轮静默建档，不同关键词和账号区域共用帖子 ID 去重。

项目维护者已确认 Windows 本机自定义搜索验证通过。自动化测试覆盖中英文输入、两个站点适配器和启动流程。各账号区域的真实搜索结果与「最新」排序仍需分别验收。

## V2.0 · 本地 AI 分析

已实现：

- 可扩展的 `AnalysisProvider`，已接入本地 Ollama，并预留 OpenAI-compatible 接口。
- 结构化识别租金、宠物、做饭、洗衣和房型信息。
- 房型拆分为户型（`studio`、`1b1b`、`2b2b`、`room`）、房屋类型（`adu`、`apartment`、`house`、`condo`）和入住安排（整租、独立房间、合租）。
- 本地 Ollama 会打开待提醒的帖子，核对标题和可见正文。摘要可包含整套租金、原帖标注的人均租金、入住时间、租期结束日期和水电费用。
- 按帖子 ID、Provider 和模型缓存分析结果，避免重复分析。
- 提供 Python、Playwright/Chromium、Ollama 和本地模型的一键部署脚本。
- 使用 3 条合成租房信息通过本地 `gemma3:4b` 验证，当前完整测试为 35/35 通过。

进行中：

- 使用少量用户允许的真实标题评估房型识别覆盖率，不保存私密帖子。
- 开启 `analysis.enabled` 后验证完整的 AI 监控、摘要和通知体验。
- 独立完成剩余 V1.0 验收项，V2.0 测试不替代 V1.0 验收。

当前迭代暂不开发图片/OCR 分析、管理面板、云部署和多平台通知。

## 功能

- 启动时可输入任意城市的出租或转租关键词，直接回车使用默认配置。
- 启动时选择账号区域：中国账号使用 `xiaohongshu.com`，海外账号使用 `rednote.com/zh`。
- 通过区域适配器分别处理入口 URL、最新排序、卡片抽取和公开帖子链接。
- 可选本地大语言模型分析租金、宠物、做饭、洗衣和房型；支持 Studio、1B1B、ADU、独立房间、合租和整租等抽象分类；保留证据片段，无法确认时标记为“未知”，不猜测。
- 第一轮静默建档，之后只提醒新发现的帖子。
- SQLite 按帖子 ID 去重，重启后保留历史；中国和海外账号共用数据库。
- Windows 桌面提示音和可选 Bark 手机提醒。
- 登录失败、访问限制、网络错误和页面结构变化都会显示暂停原因并写入本地日志。
- 国内搜索页同站点 URL 规范化会自动恢复；跨站点跳转仍会暂停，避免误采集。

## 运行环境

- Windows 10/11
- Python 3.10 或更高版本，建议 Python 3.12
- 可以访问小红书或 RedNote
- V2.0 分析可选：Ollama 和本地模型
- 如启用 Bark，需要可访问 Bark 服务

## 快速开始

1. 下载或克隆项目，并在项目目录打开终端。
2. 第一次安装时双击 `setup.cmd`。它会创建 `.venv`、安装 Playwright/Chromium、安装 Ollama，并可选择下载 `gemma3:4b`。
3. 使用 `start.cmd` 启动监控程序。
4. 选择账号区域：`1` 中国账号，或 `2` 海外账号。
5. 输入本次搜索词，例如 `LA转租`、`丹佛出租` 或 `亚特兰大转租`。直接回车使用默认关键词列表。
6. 需要手机提醒时输入 Bark Device Key，使用本地提醒时直接回车。
7. 在弹出的浏览器中登录所选区域账号，回到终端按回车。
8. 确认“最新”已选中且结果与搜索词一致。每个新关键词首轮静默建档。按 `Ctrl+C` 停止。

部署细节和 Ollama 手动命令请查看 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。依赖已经安装时，也可以直接使用 `start.cmd`。

运行离线测试：

```powershell
test.cmd
```

或者：

```powershell
.venv\Scripts\python.exe -m unittest discover -p "test*.py" -v
```

## 什么时候会收到提醒？

选择账号区域决定访问小红书中国版还是海外 RedNote，再输入你想找的城市和房源关键词。每个关键词第一次成功扫描时，程序会把当时读到的帖子静默建档。后续扫描只提醒符合条件、且程序从未见过其帖子 ID 的房源。历史记录跨重启保留，并在不同关键词和账号区域之间共用。

| 搜索过程 | 看到的帖子 | 提醒结果 |
| --- | --- | --- |
| 首次搜 `丹佛出租` | A、B | 不提醒，A 和 B 静默建档。 |
| 下一轮搜 `丹佛出租` | A、B 和新帖 C | 只提醒 C。 |
| 首次搜 `丹佛转租` | C 和之前没见过的 D | 不提醒。C 已经提醒过，D 记入新关键词的首轮基线。 |
| 下一轮搜 `丹佛转租` | C、D 和之前没见过的 E | 只提醒 E。 |

开启本地 Ollama 后，程序会读取待提醒帖子的可见正文，整理租金、入住时间和租期截止日期等信息。每条提醒都带有原帖链接。实现细节见[技术文档](docs/TECHNICAL.md)。

## 配置

编辑项目根目录的 `config.json` 后重新启动：

| 配置项 | 说明 |
| --- | --- |
| `keywords` | 启动时直接回车所用的默认关键词列表。 |
| `minutes` | 每轮完成后的最短等待分钟数，必须大于等于 1。 |
| `minutes_max` | 每轮完成后的最长等待分钟数，必须大于等于 `minutes`。 |
| `exclude` | 标题包含这些词的帖子会被排除。 |
| `budget` | 仅用于提示标题中的美元价格是否超过预算，不是硬过滤条件。 |
| `latest_required` | 默认为 `true`，必须确认“最新”后才读取结果。 |
| `analysis` | 可选内容分析 Provider 配置；默认关闭，安装并验证本地模型后再启用。 |

## 账号区域与 session

中国和海外账号使用独立的持久化浏览器目录：

- 中国账号：`%LOCALAPPDATA%\BayRent\browser`
- 海外账号：`%LOCALAPPDATA%\BayRent\browser-overseas`

两个区域共用 `%LOCALAPPDATA%\BayRent\history.db`，并按帖子 ID 查重，因此切换账号不会因为同一帖子被不同账号看到而重复提醒。

程序内部通过 `MonitorFacade` 门面调用 `ChinaSiteAdapter` 和 `OverseasSiteAdapter`。数据库和通知规则共用，页面选择器按站点分别维护。

## 通知与隐私

桌面提示默认启用。每个关键词第一轮只建立静默基线，避免把历史帖子误报为新帖子。

Bark 输入使用 Device Key 或完整推送网址，不是 Apple APNs Device Token。Key 只在本机运行时输入，不写入配置文件、日志或 Git。程序会先发送测试通知，确认后再继续。

### 可选本地大语言模型分析

V2.0 使用可扩展的 Provider 接口，第一种 Provider 是本地 Ollama。它会分析租金、宠物、做饭、洗衣和房型，并按帖子 ID 缓存结构化结果。没有证据时返回“未知”，不允许模型自行补全事实。

AI 分析默认关闭。安装本地模型后，将 `analysis.enabled` 改为 `true`。如果读不到正文，程序会记录警告并分析标题。可选的 `openai_compatible` 接口只接收标题。启用 Bark 时，手机提醒包含 AI 摘要。

可选的本地真实模型测试使用 3 条合成租房信息，不使用真实帖子：

```powershell
$env:BAYRENT_RUN_OLLAMA_TEST = "1"
.venv\Scripts\python.exe -m unittest -v test_analysis.AnalysisTests.test_local_ollama_classifies_synthetic_listings
```

## 自动恢复与日志

本地 Ollama 不可用时，新帖仍会推送标题和原帖链接。Bark 连接明确未建立时，程序按 30、60、120 秒重试。已确认发送的帖子会从待发队列移出。如果请求可能已提交但超时，程序会在日志中记录原帖链接供核对。

每轮成功后会在 `minutes` 到 `minutes_max` 之间随机等待，默认为 5–20 分钟。页面加载、筛选入口缺失等临时故障也按 30、60、120 秒退避重试。登录失效、验证码和访问限制会暂停监控。若 Bark 明确拒绝请求或连接重试耗尽，帖子会保留在待发送队列，等待人工恢复。

日志保存在项目目录：

- `log/activity.log`：运行状态，使用 `INFO`、`WARNING`、`ERROR` 等级；
- `log/errors.log`：错误记录，仅保留最近 200 条。

国内站点可能把 `/search_result` 规范化为 `/search_result/`。同站点、同关键词的规范化会记录为警告并继续；跳转到其他站点仍按错误处理。

## 已知限制与项目状态

- 电脑休眠、程序退出或网页不可访问时不会继续监控。
- 当前只读取已经加载到页面中的帖子卡片。
- 登录、验证和访问限制需要用户处理，程序不会绕过。
- Bark 发送失败恢复、连续三轮运行以及 A2/A3/A5 的全部验收项仍以验收清单为准。
- AI 内容分析属于正在开发的 V2.0；管理面板、云端部署和多平台通知暂不属于当前迭代范围。

请查看[验收清单](docs/ACCEPTANCE.md)、[交接记录](docs/HANDOFF.md)、[技术文档](docs/TECHNICAL.md)和 [BACKLOG](BACKLOG.md) 了解当前状态。

项目仅供个人使用，请遵守小红书/RedNote 的访问规则和账号使用条款。
