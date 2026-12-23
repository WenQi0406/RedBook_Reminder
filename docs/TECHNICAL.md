# BayRent Technical Documentation

BayRent runs on Windows, searches Xiaohongshu/RedNote, deduplicates posts by note ID, and sends desktop or optional Bark notifications. V3.0 development adds a per-run rental search term at startup.

> Primary language: English. A Chinese reference follows the English documentation.

## 1. Scope and boundaries

The V1.0 baseline focuses on single-keyword monitoring, verified “Latest” sorting, silent baseline creation, cross-restart deduplication, openable post links, and visible failures. V2.0 now adds an optional local-LLM analysis layer. BayRent does not contact landlords, bypass login or verification, or include cloud deployment, an administration dashboard, or multi-platform notifications.

### 1.1 V2.0 delivery status

| State | Delivered scope |
| --- | --- |
| Implemented | Provider interface, local Ollama provider, OpenAI-compatible extension point, structured extraction, note-level caching, evidence validation, and Windows setup scripts. |
| Implemented | Space extraction split into layout (`studio`, `1b1b`, `2b2b`, `room`), housing type (`adu`, `apartment`, `house`, `condo`), and arrangement (`entire_unit`, `private_room`, `shared_room`). |
| Verified locally | `gemma3:4b` installed through PowerShell; three synthetic rental listings passed the real local-model test; current full test suite passes 35/35. |
| In progress | Coverage evaluation on user-approved real titles and end-to-end AI-enabled notification review. |
| Deferred | Image/OCR analysis, dashboards, cloud deployment, and multi-platform notifications. |

The user completes login, verification, Bark Device Key entry, and device confirmation locally. Browser sessions, the database, and logs stay on the local machine and must not be committed or shared.

## 2. Runtime architecture

```text
start.cmd
  └─ monitor.py: main()
       ├─ select_region()                  choose China/Overseas
       ├─ select_keywords()                enter a query or use configured defaults
       ├─ create_site_adapter()            create the region adapter
       ├─ launch_persistent_context()      reuse the selected session
       └─ polling loop
            ├─ MonitorFacade.scan()
            │    ├─ navigate_to_search()   open and await search page
            │    ├─ guard()                detect login/access barriers
            │    ├─ adapter.select_latest()
            │    └─ adapter.extract()      extract note IDs and titles
            ├─ record()                    SQLite history and deduplication
            └─ deliver() / notify()        desktop and optional Bark
```

The application entry point is `monitor.py`; tests are in `test_monitor.py`. `start.cmd` changes to the project directory, creates the virtual environment, installs dependencies and Chromium, and launches Python.

The optional analysis layer is implemented in `analysis.py`. `AnalysisProvider` is the stable interface; `OllamaAnalysisProvider` is the first local implementation and `OpenAICompatibleAnalysisProvider` is the extension point for other local or external APIs.

## 3. Region adapters

`MonitorFacade` is the facade used by the main flow. Site-specific page logic is kept in the region adapters.

| Region | Adapter | Entry point | Browser session |
| --- | --- | --- | --- |
| China | `ChinaSiteAdapter` | `https://www.xiaohongshu.com` | `%LOCALAPPDATA%\\BayRent\\browser` |
| Overseas | `OverseasSiteAdapter` | `https://www.rednote.com/zh` | `%LOCALAPPDATA%\\BayRent\\browser-overseas` |

Both regions share `%LOCALAPPDATA%\\BayRent\\history.db`, but use separate browser login profiles. Note IDs are global in the shared database, so the same post seen by different account regions is not inserted or notified twice.

### 3.1 Search and “Latest” flow

1. The adapter builds a region-specific search URL.
2. `navigate_to_search()` waits for the search page.
3. `guard()` checks for login prompts, verification, and access restrictions.
4. `select_latest()` clicks “Latest” and verifies its selected state.
5. `extract()` reads note IDs and titles from loaded cards.

China and Overseas may expose different sorting controls, but both flows require a confirmed selected state. If the state cannot be confirmed, the monitor does not treat the default order as “Latest” and does not create the current round’s records.

### 3.2 Domestic search URL normalization

The China site may normalize `/search_result?keyword=...` to `/search_result/?keyword=...`. That can trigger a second navigation, causing Playwright to report the first `goto` as “interrupted by another navigation”.

`navigate_to_search()` recovers only when the actual and target URLs use the same host, the path differs only by a trailing slash, and the `keyword` query parameter is identical. The recovery is logged at `WARNING` and waits for `domcontentloaded`. A redirect to RedNote, a login/verification page, or any other mismatched URL remains an error.

## 4. Data model and deduplication

Both account regions share the local SQLite file `%LOCALAPPDATA%\BayRent\history.db`.

SQLite creates these tables at startup:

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

CREATE TABLE note_analysis(
  note_id TEXT PRIMARY KEY,
  provider TEXT,
  model TEXT,
  result TEXT,
  analyzed TEXT DEFAULT (datetime('now','localtime'))
);
```

`record()` follows these rules:

- `notes.id` is the primary key, so a known post is not inserted again;
- the first round for a keyword marks eligible posts as `baseline` and stays silent;
- titles matching `exclude` are marked `excluded`;
- later new posts are marked `pending` for `deliver()`;
- successful notifications update the state to `sent`;
- the same database is reused after restart, preventing repeated notifications.

If a legacy Overseas history database exists, it is merged into the shared `history.db` by note ID during startup.

`sources.q` tracks keywords that have completed their first scan. `notes.q` records the keyword that first inserted the post, and `found` is the local insertion time. `note_analysis.note_id` corresponds to `notes.id` and allows one cached result per post. The cache can be reused when its provider, model, and required input source match. Reanalysis replaces the cached row and updates its local timestamp.

`note_analysis.result` contains JSON with housing type, rental arrangement, rent, pets, cooking, laundry, and evidence excerpts. Its `details` object can contain stated per-person monthly rent, move-in timing, lease end, and utilities. `metadata.source` is `post_body_v1` when the analysis used the body. The full body is held in memory during analysis. SQLite stores the result and its evidence excerpts.

## 5. Login and browser lifecycle

The program uses a Playwright persistent context:

```python
pw.chromium.launch_persistent_context(
    str(profile_dir),
    headless=False,
)
```

The browser profile stores the selected account session and is outside the repository. At startup, the program opens the selected region entry point. The user completes login in the browser and presses Enter in the terminal. Later runs reuse that region’s session; if the site requests login, verification, or blocks access, the program reports the reason and pauses.

Never copy, commit, or send browser profiles, cookies, verification codes, or credentials.

## 6. Notifications and privacy

Desktop notification uses Windows `winsound.MessageBeep()` and terminal output. The monitor can run locally without a Bark key.

The user may enter a Bark Device Key or a complete push URL. The key stays in the current process only: it is not written to configuration or logs and is not committed to Git. A test notification is sent before normal monitoring continues. Post notifications contain the public post URL without search-process query parameters.

### 6.1 Post collection and AI delivery

1. At the start of a round, BayRent tries any pending notifications. For each keyword, it then verifies “Latest” under the default configuration, reads the loaded cards, and saves the new IDs, titles, and links to SQLite.
2. BayRent processes pending posts in insertion order after each keyword scan. With local Ollama enabled and no usable cache, it opens an individual post in a separate tab within the existing session. The search tab stays open. Overseas posts use the search-result detail route.
3. BayRent reads the visible body, closes the detail tab, and submits the title and body to local Ollama. The model returns structured fields and evidence. When the body cannot be read, BayRent logs a warning and analyzes the title. Login and access barriers pause monitoring.
4. BayRent sends each summary and public link as soon as that post is ready. Success marks the post `sent`. An exhausted retry or explicit rejection leaves it `pending` and stops the current delivery pass. A matching cached analysis can be reused on a later pass.

The Ollama JSON schema separates housing layout, building type, and rental arrangement. Evidence is checked against the supplied text, and rent amounts must appear as complete numbers in their evidence. Missing or unsupported fields are marked `unknown`. The optional OpenAI-compatible provider receives the title. Bark receives the post title, keyword, public link, and summary when enabled.

Before loading the body for a fresh Ollama analysis, BayRent checks the local service with a two-second timeout. An unavailable service or failed analysis leaves the title and original link available for delivery. For Bark, the database records `sending` before each attempt. A connection refusal or DNS failure returns the record to `pending` and starts a bounded retry. An explicit rejection remains `pending` for manual retry. A timeout with unknown delivery becomes `uncertain`. On restart, both `sending` and `uncertain` stay out of the automatic send queue.

## 7. Logging and recovery

Logs are stored in the project-local `log` directory:

- `log/activity.log`: all runtime status records;
- `log/errors.log`: errors, limited to the latest 200 records.

| Level | Use |
| --- | --- |
| `INFO` | startup, normal checks, confirmed sorting, read counts, completed rounds |
| `WARNING` | automatic backoff retries, page diagnostics, domestic URL normalization recovery |
| `ERROR` | monitor pauses, closed browser, login/verification failures, Bark failures |

After each successful round, the monitor waits a random whole number of minutes between `minutes` and `minutes_max`, with a default range of 5–20 minutes. Temporary search or page-load errors use 30/60/120-second backoff. Login failures, verification, access restrictions, and Bark failures that remain unresolved after the eligible retries require manual handling. An unsuccessful scan leaves the deduplication baseline intact. A notification failure preserves records that the scan already saved.

## 8. Configuration

Runtime parameters are stored in the project-root `config.json`:

| Field | Purpose |
| --- | --- |
| `keywords` | Default keyword list when the startup prompt is left blank |
| `minutes` | Minimum interval after a successful round; must be at least 1 |
| `minutes_max` | Maximum interval after a successful round; must be greater than or equal to `minutes` |
| `budget` | Adds annotations for dollar prices in titles; not a hard filter |
| `exclude` | Marks titles containing these terms as excluded |
| `latest_required` | Requires verified “Latest” sorting; defaults to `true` |
| `analysis.enabled` | Enables structured content analysis; defaults to `false` |
| `analysis.provider` | `ollama` now; `openai_compatible` reserved for compatible providers |
| `analysis.model` | Local or compatible model name, for example `gemma3:4b` |
| `analysis.base_url` | Provider base URL; local Ollama defaults to `http://127.0.0.1:11434` |
| `analysis.api_key_env` | Optional environment-variable name for a compatible external API key |

Restart `start.cmd` after changing the configuration. Never put Bark keys, cookies, or browser data in the configuration file.

The startup prompt accepts a free-text query for the current session, including city names and rental or sublet terms. It leaves the config file intact. A new query gets its own silent baseline and shares note-ID deduplication with prior queries.

With AI enabled, BayRent opens pending posts in a separate tab in the existing browser session. Overseas links use the site's search-result detail route. Local Ollama receives the title and visible post body and returns structured fields with evidence. The cache distinguishes body-based results from earlier title-only results. External compatible providers receive the title when explicitly enabled.

## 9. Testing and acceptance

The project owner confirmed the V3.0 startup search on Windows. Synthetic tests cover the keyword prompt, the configured defaults, both region-specific search URLs, and the keyword reaching the polling loop. Live result coverage and “Latest” sorting for each region remain separate checks.

Run the full test suite:

```powershell
.venv\\Scripts\\python.exe -m unittest discover -p "test*.py" -v
```

Or run `test.cmd`.

The current suite covers region URLs and adapter creation, Overseas locale-prefixed links, “Latest” selected-state checks, transparent-node filtering, cross-keyword/account ID deduplication, silent baselines, pending delivery, Bark failure handling, log severity, the 200-record error-log limit, domestic URL normalization recovery, cross-site redirect protection, synthetic HTML browser interactions, provider request formats, evidence safety, and deployment scripts. The real Ollama integration test is opt-in because it downloads/runs a local model:

```powershell
$env:BAYRENT_RUN_OLLAMA_TEST = "1"
.venv\Scripts\python.exe -m unittest -v test_analysis.AnalysisTests.test_local_ollama_classifies_synthetic_listings
```

The release source of truth is [docs/ACCEPTANCE.md](ACCEPTANCE.md). Passing simulated tests does not mean Bark device delivery, three continuous rounds, or every real-new-post acceptance item has passed.

## 10. Troubleshooting

If the page asks for login or verification, complete the action in the browser for the selected region and press Enter in the terminal. Do not copy cookies, bypass verification, or perform high-frequency retries.

If the log reports an interrupted search navigation, a same-site search path with only a trailing slash added is recovered as `WARNING 搜索页 URL 已规范化`. A login/verification page, another site, or another path remains an error and should be investigated in `errors.log`.

The project-local log directory is `D:\\BayRent\\log`, not `%LOCALAPPDATA%\\BayRent`. Start the program once if the directory does not exist. Stop the program with `Ctrl+C` in the terminal running `start.cmd`.

For a fresh Windows checkout, run `setup.cmd`. It creates the virtual environment, installs Python/Playwright dependencies and Chromium, then calls `setup_ollama.ps1`. The Ollama endpoint is local HTTP at `http://127.0.0.1:11434`; if it refuses the connection, start Ollama locally and verify `/api/tags` from PowerShell on the same computer. See [docs/DEPLOYMENT.md](DEPLOYMENT.md) for the complete setup flow.

## 11. Contribution constraints

Future changes should add a reproducing test first, make the smallest useful change, and update README, BACKLOG, HANDOFF, and CHANGELOG as appropriate. Keep the current V2.0 iteration focused on local analysis; dashboards, cloud deployment, and multi-platform notifications remain out of scope.

---

# BayRent 技术文档（中文参考）

本文档的英文版本位于上方，以下内容用于中文维护和本地交接。

## 1. 范围与边界

V1.0 基线聚焦单关键词监控、确认“最新”排序、首次静默建档、跨重启去重、可打开的帖子链接和失败可见性。V2.0 已加入可选的本地大语言模型分析层。程序不会联系房东、绕过登录或验证，也不包含云端部署、管理面板和多平台通知。

### 1.1 V2.0 交付状态

| 状态 | 已交付内容 |
| --- | --- |
| 已实现 | Provider 接口、本地 Ollama、OpenAI-compatible 扩展点、结构化分析、按帖子缓存、证据校验和 Windows 部署脚本。 |
| 已实现 | 房型拆分为户型（Studio/1B1B/2B2B/房间）、房屋类型（ADU/公寓/独立屋/Condo）和入住安排（整租/独立房间/合租）。 |
| 本机已验证 | 已通过 PowerShell 安装 `gemma3:4b`；3 条合成租房信息通过真实本地模型测试；当前完整测试 35/35 通过。 |
| 进行中 | 使用用户允许的真实标题评估覆盖率，并验证开启 AI 后的完整通知流程。 |
| 暂缓 | 图片/OCR 分析、管理面板、云部署和多平台通知。 |

真实登录、验证码/验证、Bark Device Key 和设备确认都由用户在本机完成。浏览器 session、数据库和日志只保存在本机，不应提交或分享。

## 2. 运行结构

`start.cmd` 启动 `monitor.py` 的 `main()`。主流程依次选择区域、创建适配器、打开持久化浏览器 session，然后循环执行 `MonitorFacade.scan()`、SQLite 建档、去重和通知。

扫描流程为：`navigate_to_search()` 打开搜索页 → `guard()` 检查登录/验证/访问限制 → 适配器选择并确认“最新” → `extract()` 读取帖子 ID 和标题 → `record()` 建档 → `deliver()`/`notify()` 提示。

## 3. 区域适配器

| 区域 | 适配器 | 入口 | 浏览器目录 |
| --- | --- | --- | --- |
| 中国账号 | `ChinaSiteAdapter` | `https://www.xiaohongshu.com` | `%LOCALAPPDATA%\\BayRent\\browser` |
| 海外账号 | `OverseasSiteAdapter` | `https://www.rednote.com/zh` | `%LOCALAPPDATA%\\BayRent\\browser-overseas` |

两个区域共用 `%LOCALAPPDATA%\\BayRent\\history.db`，但使用独立登录 session。帖子 ID 是共享数据库中的主键，避免跨账号重复建档和提醒。

中国和海外页面的排序控件可能不同，但都必须验证“最新”已选中。无法验证时不会把默认顺序冒充最新，也不会建立本轮记录。

国内页面可能把 `/search_result?keyword=...` 规范化为 `/search_result/?keyword=...`，从而让 Playwright 报告导航被打断。程序只在 host、路径和 `keyword` 都匹配时恢复，并等待页面完成加载；跨站点或登录验证跳转仍然报错。

## 4. 数据模型与去重

国内和海外账号共用本地 SQLite 文件 `%LOCALAPPDATA%\BayRent\history.db`。

| 表 | 字段 | 用途 |
| --- | --- | --- |
| `sources` | `q`（主键） | 记录已完成首轮扫描的关键词。 |
| `notes` | `id`（主键）、`q`、`title`、`url`、`status`、`found` | 记录帖子 ID、首次发现它的关键词、标题、链接、提醒状态和本地建档时间。 |
| `note_analysis` | `note_id`（主键）、`provider`、`model`、`result`、`analyzed` | 按帖子 ID 保存一份 JSON 分析结果、提供方、模型和本地分析时间。 |

首次看到关键词时，符合条件的帖子标为 `baseline` 并静默建档；标题命中排除词时标为 `excluded`；后续新帖子标为 `pending`，通知成功后更新为 `sent`。重启后继续使用同一个数据库。

帖子 ID 在账号和关键词之间共用，同一帖子只建档一次。分析结果包含房型、租金、宠物、做饭、洗衣和证据片段。`details` 保存原帖明确给出的人均月租、入住、到期和费用。`metadata.source=post_body_v1` 标记使用过正文的结果。正文在分析时保留于内存，数据库只保存提取结果及其证据片段。提供方、模型和所需输入来源匹配时可以复用缓存，重新分析会覆盖旧结果。

## 5. 登录与浏览器生命周期

程序通过 Playwright persistent context 复用所选区域的浏览器 session。登录目录不在仓库中。需要登录、验证或访问受限时，程序显示原因并等待用户处理。不要复制、提交或发送浏览器目录、Cookie、验证码和账号凭据。

## 6. 通知与隐私

默认使用 Windows `winsound.MessageBeep()` 和终端输出。Bark Key 只在当前进程中使用，不写入配置、日志或 Git；启动时先发送测试通知。帖子通知只使用公开帖子链接，不带搜索查询参数。

### 6.1 搜索、正文读取和逐条提醒

需要调用本地模型时，程序先用两秒超时检查 Ollama。服务不可用或分析失败时，仍可发送标题和原帖链接。每次尝试 Bark 前先写入 `sending`。连接被拒绝或 DNS 解析失败会回到 `pending` 并退避重试。服务器明确拒绝的请求保留在 `pending`，等待人工重试。送达结果未知时标记 `uncertain`。重启后，`sending` 和 `uncertain` 都留待人工核对。

1. 每轮先处理上轮遗留的待提醒记录。随后按关键词扫描，默认验证“最新”已选中，再把当前加载的卡片 ID、标题和链接写入数据库。
2. 每个关键词扫描后，按入队顺序处理待提醒帖子。启用本地 Ollama 且没有可复用的缓存时，使用当前登录会话的新标签页打开一条帖子，保留原搜索页。海外版使用搜索卡片的详情路由。
3. 读取可见正文后关闭详情标签页，将标题和正文交给本地模型整理。读不到正文时记录警告并使用标题，遇到登录、验证或访问限制时暂停。
4. 当前帖子的摘要生成后立即发送，再处理下一条。重试耗尽或收到明确拒绝时保留 `pending` 并结束本次发送，下一次可复用匹配的分析结果。启用 Bark 时发送标题、关键词、公开链接和 AI 摘要。

## 7. 日志与恢复

项目根目录下的 `log/activity.log` 记录运行状态，`log/errors.log` 只保留最近 200 条错误。`INFO` 表示正常流程，`WARNING` 表示自动重试、页面诊断或 URL 规范化恢复，`ERROR` 表示暂停、浏览器关闭、登录/验证失败或推送失败。

搜索或页面加载的临时错误按 30、60、120 秒退避。登录、验证码和访问限制需要人工处理。Bark 明确拒绝请求或连接重试耗尽时，也需人工恢复。扫描失败时保留原有去重基线，通知失败时保留该轮已保存的帖子记录。

## 8. 配置

启动时可输入本次运行的租房搜索词，包含任意城市及出租、转租等文字。直接回车使用 `config.json` 的默认关键词列表。本次输入仅在当前进程使用。新关键词独立静默建档，各关键词继续共享帖子 ID 去重。

`config.json` 的 `keywords` 配置搜索词，`minutes` 和 `minutes_max` 配置成功轮次后的随机等待范围，`budget` 用于预算判断，`exclude` 配置排除词，`latest_required` 控制是否强制确认最新排序，`analysis` 配置可选的本地/兼容 API 分析 Provider。默认范围为 5–20 分钟，用于限速而不是规避检测。修改后需要重启 `start.cmd`。

本地 Ollama 的 `/api/generate` 接收标题和可见正文，并按 JSON Schema 返回分析结果。房型拆分为户型、房屋类型和入住安排。程序会检查证据是否出现在输入文本中，以及租金是否为证据中的完整金额，无法确认时标记为 `unknown`。显式启用 OpenAI-compatible 接口时，该接口接收帖子标题。

## 9. 测试与验收

项目维护者已确认 V3.0 启动时输入关键词的本机验证通过。合成测试覆盖输入提示、回车使用默认值、两套区域搜索 URL 及将关键词传入监控循环。各区域真实结果与「最新」排序仍单独验收。

运行 `.venv\\Scripts\\python.exe -m unittest discover -p "test*.py" -v` 或 `test.cmd`。当前测试覆盖区域 URL、海外路径、最新状态、透明节点、ID 去重、静默建档、通知队列、日志等级、错误日志上限、国内 URL 规范化恢复、跨站点保护、合成 HTML 浏览器交互、Provider 请求格式、证据安全和部署脚本。真实 Ollama 测试需要显式设置 `BAYRENT_RUN_OLLAMA_TEST=1`。

发布依据以 [docs/ACCEPTANCE.md](ACCEPTANCE.md) 为准。模拟测试通过不等于 Bark 真机、连续三轮或真实新增帖子全部验收通过。

## 10. 常见排查

登录或验证时在所选区域浏览器中完成操作，再回终端按回车。若搜索导航只增加了同站点路径尾斜杠，程序会记录 `WARNING 搜索页 URL 已规范化` 并继续；如果跳到登录验证页、另一站点或其他路径，应查看 `errors.log`。

日志目录是项目根目录下的 `D:\\BayRent\\log`，不是 `%LOCALAPPDATA%\\BayRent`。停止程序时在运行 `start.cmd` 的终端按 `Ctrl+C`。

首次部署时运行 `setup.cmd`，它会创建虚拟环境、安装 Python/Playwright 依赖和 Chromium，并调用 `setup_ollama.ps1`。Ollama 使用本地 HTTP 地址 `http://127.0.0.1:11434`，不是 HTTPS；若连接被拒绝，应在同一台电脑的 PowerShell 启动并验证 Ollama。完整命令见 [docs/DEPLOYMENT.md](DEPLOYMENT.md)。

## 11. 开发约束

后续改动应先补复现测试，再做最小修改，并同步更新 README、BACKLOG、HANDOFF 和 CHANGELOG。当前 V2.0 继续聚焦本地分析；管理面板、云部署和多平台通知暂不扩展。
