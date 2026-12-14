# Flow Control

Run **Google Flow** (`flow.google.com`) and **Google Flow Music** (`flowmusic.app`) through AI agents (Claude Code, Antigravity, Cursor, Codex, OpenCode) using your own Google AI Pro account(s), with a local dashboard, automatic account pooling, paced generation, and zero stored passwords.

> **Read this first.** This is an unofficial tool that automates a consumer website. It is not affiliated with Google, automated use may be against Google's terms, and Google can limit or suspend an account. Use only accounts that belong to you, keep them separate from your important ones, and use it at your own risk. It can also break whenever Google changes Flow.


---

## What it gives you

- **Local Dashboard (`http://127.0.0.1:8700`):**
  - **Accounts tab:** Status (`Ready`, `Working`, `Assigned`, `Resting`, `No credits`, `Sign in`, `Parked`), video & music credits, hourly/daily pacing counters, and 1-click Sign in / Check / Park.
  - **Sessions tab:** See which AI agent session is holding which account, move sessions manually, or **Move with jobs** if an account goes into rest.
  - **What was made tab:** Browse every generated image, video, and music track by project and account.
- **No passwords ever stored:** Each Google account gets its own isolated Chrome profile (`~/.flow-control/accounts/<slug>/chrome-profile/`). You sign in once by hand in Chrome.
- **Multi-account pool:** Multiple AI sessions automatically spread across healthy accounts. If an account runs low on credits (`< 20`), idle sessions automatically move to the next ready account.
- **Flag protection:** If Google shows an `"unusual activity"` notice, the engine never retries it blindly—it enters a cool-down (`2 h`, doubling up to `24 h`), saves state to disk, and waits. It never hops accounts automatically on a flag.
- **One Flow project per folder:** Each `project` name passed by your agent gets its own Google Flow project, so parallel sessions never collide.

---

## Prerequisites (Windows 11)

Install these before running setup:

1. **Python 3.10+** — <https://www.python.org/downloads/> *(check **"Add Python to PATH"** during install)*
2. **Node.js 22+ (LTS)** — <https://nodejs.org/> *(includes `npm`)*
3. **Git for Windows** — <https://git-scm.com/download/win>
4. **Google Chrome** — <https://www.google.com/chrome/>

---

## Quick Start (3 Steps)

### Step 1 — Run `Setup.cmd`
Double-click **`Setup.cmd`** (or run `python setup.py` in a terminal inside this folder).

`Setup.cmd` will:
1. Check Python, Git, Node.js, and Chrome.
2. Clone `GTAI-1/flow-mcp`, check out a fixed version, apply `engine-patches/*.patch`, and build the TypeScript engine into `./engine`.
3. Ask where to save generated outputs (default: `C:\Users\<You>\Flow Outputs`), and whether the tool may accept Flow's upload rights notice for you (default: no).
4. Generate ready-to-use MCP config snippets in `./mcp-configs/`.
5. Offer to install the `flow-control` agent skill (`~/.claude/skills/` and `~/.agents/skills/`) and the desktop app shortcuts.

> **Tip:** If you want to install/remove desktop, Start Menu, and Windows sign-in shortcuts later, double-click **`Install Flow Control.cmd`** or **`Uninstall Flow Control.cmd`** directly from Windows Explorer.

### Step 2 — Attach & Sign In to Your Google Account(s)
1. Double-click the **Flow Control** desktop icon (or run `python flow.py console` and open <http://127.0.0.1:8700>).
2. Click **`+ Attach accounts`** and paste one or more Gmail addresses (no passwords).
3. Click each account card:
   - Under **Google Flow**, click **Sign in** → log in by hand in the Chrome window that opens (open or create a Flow project once so Flow shows your credits) → come back and click **Check**.
   - *(Optional, for music)* Under **Flow Music**, click **Sign in** → sign in at `flowmusic.app` in that same Chrome window → click **Check**.
4. Once status says **Ready**, your pool is live.

> **Important Chrome rule:** Do **not** sign into Chrome Sync or install browser extensions inside a Flow account's Chrome window. Extensions slow down CDP automation and cause timeouts. (`flow.py` automatically launches Chrome with `--disable-extensions --disable-sync`.)

### Step 3 — Connect Your AI Agent
Setup generates exact copy-paste configs for your machine inside `./mcp-configs/`:

- **Claude Code:** Run the command saved in `mcp-configs/claude-code-command.txt`:
  ```powershell
  claude mcp add --scope user flow -- "C:\Path\To\python.exe" "C:\Path\To\flow.py" serve
  ```
  Verify with `claude mcp list` → `flow ✓ Connected`.
- **Antigravity / Cursor / generic MCP clients:** Copy the `mcpServers` block from `mcp-configs/mcp_config.json` into your client's `mcp_config.json`.
- **Codex:** Append `mcp-configs/codex-config.toml` to `~/.codex/config.toml`.

Also point your agent to **`AGENT_GUIDE.md`** (or let it auto-load the installed **`flow-control`** skill) so it follows credit, pacing, and project-naming rules.

---

## Updating

Close your agents, download the newest version of this folder (or run `git pull`) and double-click **`Setup.cmd`** again. It rebuilds the engine when there is something new. Your accounts and files stay as they are. Then reconnect `flow` in your agent.

---

## Everyday CLI Commands

Run from this folder (`python flow.py <command>`):

| Command | What it does |
|---|---|
| `python flow.py console` | Start the Flow Control dashboard on `http://127.0.0.1:8700` |
| `python flow.py accounts` | List all accounts, credits, reset dates, pacing counts, and status |
| `python flow.py add <slug> <email>` | Register an account from CLI |
| `python flow.py login <slug>` | Open that account's Chrome profile to sign in by hand |
| `python flow.py check <slug>` | Verify Flow sign-in and refresh credit balance |
| `python flow.py music-login <slug>` | Open Flow Music in that account's Chrome to sign in |
| `python flow.py music <slug>` | Check Flow Music sign-in and credits |
| `python flow.py use <slug>` | Set the default active account for new sessions |
| `python flow.py switch [slug]` | Switch active account and move live sessions (defaults to most credits) |
| `python flow.py cooldown [clear] [slug]` | Inspect or manually clear a flag cool-down |
| `python flow.py projects [slug]` | List Flow project URLs mapped to output folders |
| `python flow.py cleanup [--dry-run]` | Stop orphaned `flow.py serve` processes whose agent closed |

---

## How Pacing, Credits & Flags Work

- **Stills cost 0 credits.** Video clips spend monthly Flow credits: at 720p, Omni 1.2 Flash is about 3 credits a second up to 10 s and 6 a second after that; Veo 3.1 Lite is about 10 a clip. Flow Music uses its own separate Flow Music credit balance (~10 per song).
- **Default pace caps:** `24` generations/hour, `150` generations/day, a ~3 min break every `10` generations, and `30–75 s` pauses between generations.
  - To customize per account, edit `~/.flow-control/accounts/<slug>/limits.json` (`max_per_hour`, `max_per_day`, `break_every`, `break_seconds`, `pause_min_seconds`, `pause_max_seconds`). Changes apply live without restarting.
- **Google `"unusual activity"` flags:** The account pauses in cool-down (`2 h`, doubling up to `24 h`). Waiting jobs resume automatically after cool-down—do not manually retry in Chrome.
- **Upload rights dialog:** On an account's first image upload, Flow shows a `"Rights to use this image"` notice. By default the job stops and you read it and press `"I agree"` yourself in that account's Chrome window, once per account. If you chose to allow it during setup, the engine presses it for you, on that exact notice only. Change your answer with `"accept_upload_rights"` in `config.json`, then reconnect your agent.

---

## File Locations

| Item | Path |
|---|---|
| State, profiles, leases, logs | `%USERPROFILE%\.flow-control\` (override with `FLOW_CONTROL_STATE`) |
| Generated images, videos, music | `%USERPROFILE%\Flow Outputs\<slug>\<project>\` (configured in `config.json` or `FLOW_CONTROL_OUTPUT`) |
| Patched `flow-mcp` engine | `.\engine\` (override with `FLOW_CONTROL_ENGINE`) |
| Dashboard port | `8700` (override with `FLOW_CONTROL_CONSOLE_PORT`) |

---

## Troubleshooting

- **Dashboard doesn't start on sign-in:** Make sure you ran `Install Flow Control.cmd` by double-clicking it in Windows Explorer (not from an elevated/sandboxed agent shell that redirects Startup folders). Check `%USERPROFILE%\.flow-control\flow-control.log`.
- **MCP `flow` fails to connect:** Run `python flow.py accounts` to ensure at least one account is added, and confirm `.\engine\dist\index.js` exists (if not, run `Setup.cmd`).
- **"Chrome started but CDP port never came up":** Close any leftover Chrome windows tied to that account, make sure Chrome isn't syncing extensions into the profile, and retry `Check`.
- **Agent keeps hitting `"Agent"` button timeout:** Make sure setup applied the patch: `git -C engine log --oneline -n 1` should mention Flow Control. If not, run `python setup.py --rebuild`.

---

## License & Credits

- Our wrapper, pool manager, dashboard and engine changes: **ISC License** ([LICENSE](LICENSE)).
- The engine is [flow-mcp](https://github.com/GTAI-1/flow-mcp) by **GTAI-1**. It is not included here: setup downloads it from its own repository. Its `package.json` declares ISC, but the project has no licence file yet ([issue #39](https://github.com/GTAI-1/flow-mcp/issues/39)), so check with its author before redistributing the engine itself.

## Security

- While an account's Chrome window is open, it listens on a local debugging port (`9333` and up). Any program on your PC could control that signed-in window, so close it when you are done and do not run this on a shared PC.
- The dashboard and engine listen on `127.0.0.1` only.
- Never share or commit your `.flow-control` folder. It holds your account emails and signed-in Chrome profiles.
