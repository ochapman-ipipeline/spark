---
sidebar_position: 2
title: "Installation"
description: "Install Spark Agent on Linux, macOS, native Windows, or WSL2."
---

# Installation

## One-command install

Paste this into your terminal. The installer handles Python 3.11, Node, ripgrep, ffmpeg, the repo, and a virtual environment for you:

```bash
curl -fsSL https://raw.githubusercontent.com/automatedigital/spark/main/scripts/install.sh | bash
```

Reload your shell when it's done, then launch:

```bash
spark
```

:::tip Using Windows?
Spark runs natively on Windows 10/11 — see [Native Windows](#native-windows) below. WSL2 also works with the Linux installer.
:::

## Native Windows

Run this in PowerShell (no administrator rights needed):

```powershell
irm https://raw.githubusercontent.com/automatedigital/spark/main/scripts/install.ps1 | iex
```

From `cmd.exe`, use `scripts/install.cmd` instead. To install a fork or branch, download the script and run
`.\install.ps1 -RepoUrl https://github.com/<you>/spark.git -Branch <branch>`.

What to expect on Windows:

- **Shell:** the agent's terminal tool runs commands in PowerShell 7 (`pwsh`) when installed, otherwise Windows PowerShell 5.1. Install [PowerShell 7](https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows) for the best results.
- **Text encoding:** Spark runs Python in UTF-8 mode automatically, so files and tool output keep characters such as emoji intact. Set `PYTHONUTF8=0` to opt out.
- **Gateway service:** `spark gateway install` registers a per-user Task Scheduler task that starts the gateway when you sign in and restarts it after crashes. `start`, `stop`, `restart`, `status` and `uninstall` work as on Linux/macOS; logs are in `%LOCALAPPDATA%\spark\logs\` (`gateway.service.log` holds the process output).
- **Code execution and the web UI terminal** work natively (loopback RPC and ConPTY respectively). Install the `pty` extra for the interactive terminal panel.

## Finish setting up

Once installed, run whichever of these apply to you:

```bash
spark model          # choose your AI provider and model
spark tools          # pick which toolsets to enable
spark gateway setup  # connect to Telegram, Slack, etc. (optional)
spark config set     # adjust individual settings
spark setup          # or run the full setup wizard
```

## Verify it works

```bash
spark version && spark doctor && spark chat -q "What tools do you have?"
```

## Manual install

Prefer to do it yourself? Here's the full process:

1. **Clone the repo** (with submodules):
   ```bash
   git clone --recurse-submodules https://github.com/automatedigital/spark.git && cd spark
   ```

2. **Create a virtual environment**:
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   uv venv venv --python 3.11
   export VIRTUAL_ENV="$(pwd)/venv"
   ```

3. **Install dependencies**:
   ```bash
   uv pip install -e ".[all]"   # everything
   # or: uv pip install -e "."  # core only
   ```

4. **Optional extras**:
   ```bash
   uv pip install -e "./tinker-atropos"   # RL training
   npm install                             # browser tools or WhatsApp
   ```

5. **Create your config folder**: `mkdir -p ~/.spark/{cron,sessions,logs,memories,skills,...}` — see [Configuration](../configuration.md). Copy `docs/cli-config.yaml.example` to `~/.spark/config.yaml` and add your API keys to `~/.spark/.env`.

6. **Add to PATH**:
   ```bash
   ln -sf "$(pwd)/venv/bin/spark" ~/.local/bin/spark
   ```
   Make sure `~/.local/bin` is in your `PATH`.

## Optional feature extras

Install only what you need. Combine multiple extras in one command:

```bash
uv pip install -e ".[messaging,cron,mcp]"
```

| Extra | What it adds |
|-------|---------|
| `all` | Everything |
| `dev` | Development tools (pytest, ruff, mypy, etc.) |
| `messaging` | Telegram, Discord, and Slack gateway support |
| `cron` | Schedule tasks using natural language |
| `mcp` | Connect to MCP tool servers |
| `acp` | Use Spark inside VS Code, Zed, or JetBrains |
| `voice` | Local speech-to-text (powered by faster-whisper) |
| `tts-premium` | ElevenLabs text-to-speech |
| `cli`, `pty`, `honcho`, `matrix`, … | See `pyproject.toml` for the full list |

## Contributing to Spark

```bash
pip install -e ".[dev]"
ruff check src/ --select UP015   # run the ratcheted lint gate
mypy src/agent/ src/spark_cli/   # check types
python -m pytest tests/ -q       # run tests
```

## Troubleshooting

| Problem | Fix |
|-------|-----|
| `spark: not found` | Run `source ~/.bashrc` (or `~/.zshrc`) and check that `~/.local/bin` is in your `PATH` |
| Missing API key error | Run `spark model` to set up a provider, or `spark config set OPENROUTER_API_KEY …` |
| Config looks wrong | Run `spark config check` or `spark config migrate` |
