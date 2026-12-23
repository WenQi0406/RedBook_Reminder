# BayRent Deployment Guide

This guide is written in English first for GitHub users. The Chinese reference follows below.

## Windows one-click setup

1. Download or clone the repository.
2. Double-click `setup.cmd` from the project root.
3. The script creates `.venv`, installs the Python dependencies and Playwright Chromium, then installs and starts Ollama through the official Windows installer.
4. Choose whether to download the default `gemma3:4b` model. The model download is optional because it can be large.
5. Start the monitor with `start.cmd`, choose the account region, and enter a rental search term or press Enter for the defaults.

The setup script never asks for or stores a Bark key, cookie, password, API key, or verification code. AI analysis remains disabled until `analysis.enabled` is explicitly set to `true` in `config.json`.

## Ollama verification

The local Ollama endpoint is HTTP by design:

```powershell
ollama --version
Invoke-RestMethod http://127.0.0.1:11434/api/tags
```

If the command line reports connection refused, start Ollama from the Windows Start menu or run:

```powershell
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve
```

The ChatGPT in-app web preview is not a reliable way to test a Windows localhost service. Run the verification commands in PowerShell on the same computer that runs BayRent.

To install only Ollama or pull the model later:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_ollama.ps1 -StartService
powershell -ExecutionPolicy Bypass -File .\setup_ollama.ps1 -StartService -PullModel -Model gemma3:4b
```

The installer script uses Ollama's official Windows installation endpoint. Review organizational network and software-installation policies before running it.

## Enable local analysis

After `ollama list` shows the selected model, edit `config.json`:

```json
"analysis": {
  "enabled": true,
  "provider": "ollama",
  "base_url": "http://127.0.0.1:11434",
  "model": "gemma3:4b",
  "timeout_seconds": 90
}
```

Restart `start.cmd`. The monitor sends the title and available visible post body to local Ollama for newly queued posts. The result can include housing type, rent, lease dates, utilities, rules, and laundry. Missing evidence is recorded as `unknown`.

## Troubleshooting

- `Python 3.10 or newer was not found`: install Python for Windows and enable the Python launcher, then run `setup.cmd` again.
- Playwright installation fails: check network access and rerun the setup script; it is safe to rerun.
- `127.0.0.1:11434` refuses the connection: Ollama is installed but its service is not running. Start it locally and verify `/api/tags`.
- The model download is too large: skip it during setup and pull a model later when local storage and bandwidth are available.

---

# BayRent 部署说明

本文档英文版本在上方，下面提供中文参考。

## Windows 一键安装

1. 下载或克隆仓库。
2. 在项目根目录双击 `setup.cmd`。
3. 脚本会创建 `.venv`、安装 Python 依赖和 Playwright Chromium，然后通过 Ollama 官方 Windows 安装脚本安装并启动 Ollama。
4. 选择是否现在下载默认模型 `gemma3:4b`。模型文件可能较大，因此下载是可选的。
5. 使用 `start.cmd` 启动监控，选择账号区域后输入本次租房搜索词，或直接回车使用默认配置。

安装脚本不会询问或保存 Bark Key、Cookie、密码、API Key 或验证码。只有手动把 `config.json` 中的 `analysis.enabled` 改为 `true` 后，才会启用 AI 分析。

## 验证 Ollama

Ollama 本地接口设计为 HTTP，不需要 HTTPS：

```powershell
ollama --version
Invoke-RestMethod http://127.0.0.1:11434/api/tags
```

如果命令行提示连接被拒绝，请从 Windows 开始菜单启动 Ollama，或运行：

```powershell
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve
```

ChatGPT 应用内网页预览不一定能访问 Windows 本机的 localhost，应在运行 BayRent 的同一台电脑的 PowerShell 中验证。

之后单独安装 Ollama 或下载模型：

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_ollama.ps1 -StartService
powershell -ExecutionPolicy Bypass -File .\setup_ollama.ps1 -StartService -PullModel -Model gemma3:4b
```

## 启用本地分析

确认 `ollama list` 能看到所选模型后，将 `config.json` 中的 `analysis.enabled` 改为 `true`，然后重启 `start.cmd`。待提醒的新帖会将标题和可见正文交给本地 Ollama，整理房型、租金、租期、费用、规则和洗衣设施。证据不足时记录为 `unknown`。

## 常见问题

- 找不到 Python：安装 Windows Python 3.10 或更高版本并启用 Python launcher，再重新运行 `setup.cmd`。
- Playwright 安装失败：检查网络后重新运行脚本，重复执行是安全的。
- `127.0.0.1:11434` 拒绝连接：Ollama 已安装但服务未运行，需要在本机启动并验证 `/api/tags`。
- 模型太大：安装时跳过模型下载，之后在存储空间和网络允许时再单独执行模型下载命令。
