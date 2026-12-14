#!/usr/bin/env python3
"""Flow Control — one flow-mcp engine, one Chrome profile per Google account.

Drives Google Flow (flow.google.com) and Google Flow Music (flowmusic.app) in a
dedicated Chrome profile per account through the patched flow-mcp engine. Each
account gets its own Chrome profile, CDP port, engine port, and output folder.
Sessions automatically lease the least busy healthy account, move when credits
run out, and pause in cool-down if Google flags unusual activity (never hopping
accounts automatically on a flag).

    python flow.py accounts                  # every account: credits, reset date, engine, cool-down (* = active)
    python flow.py cooldown [clear] [slug]   # show / clear a cool-down after Google's "unusual activity" flag
    python flow.py projects [slug]           # output folder -> its own Flow project
    python flow.py cleanup [--dry-run]       # stop engines whose agent session has closed
    python flow.py add <slug> <email>        # register an account (no passwords, ever)
    python flow.py use <slug>                # make it active for new sessions only
    python flow.py switch [slug] [--force]   # make it active AND move every live session over (no slug: most credits)
    python flow.py login [slug]              # open its Chrome profile; sign in by hand
    python flow.py studio [slug]             # control panel on 127.0.0.1:<port>
    python flow.py serve                     # MCP stdio server (what agents launch)
    python flow.py env [slug]                # show the env the engine gets
    python flow.py check <slug>              # confirm sign-in and read credits, so the pool can use the account
    python flow.py music <slug>              # read the account's Flow Music sign-in, plan and credits
    python flow.py music-login <slug>        # open Flow Music in its Chrome to sign in by hand
    python flow.py console                   # Flow Control dashboard on 127.0.0.1:8700

State lives outside git in ~/.flow-control/ (accounts.json + accounts/<slug>/).
Outputs default to ~/Flow Outputs/<slug>/ (override via config.json or FLOW_CONTROL_OUTPUT).

Chrome is started with extensions and sync off: signing into Chrome syncs
extensions into the profile, and their background workers can cause the
engine's CDP attach to time out.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_DIR = Path(
    os.environ.get("FLOW_CONTROL_STATE")
    or (Path.home() / ".flow-control")
)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_CONFIG = read_json(STATE_DIR / "config.json")
ENGINE_DIR = Path(
    os.environ.get("FLOW_CONTROL_ENGINE")
    or _CONFIG.get("engine_dir")
    or (HERE / "engine")
)
OUTPUT_ROOT = Path(
    os.environ.get("FLOW_CONTROL_OUTPUT")
    or _CONFIG.get("output_dir")
    or (Path.home() / "Flow Outputs")
)
REGISTRY = STATE_DIR / "accounts.json"
BASE_CDP_PORT = 9333    # engine default; account slot n gets 9333 + n
BASE_PANEL_PORT = 8787  # engine default; account slot n gets 8787 + n
CHROME_PATHS = [
    os.environ.get("FLOW_MCP_CHROME"),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
]


def err(msg):
    # stdout is the MCP channel during `serve` - everything human goes to stderr
    print(msg, file=sys.stderr)


def die(msg):
    err(msg)
    sys.exit(2)


def load():
    if REGISTRY.exists():
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    return {"active": None, "accounts": {}}


def save(reg):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_suffix(".tmp")  # sessions read this file constantly: never let them see half of it
    tmp.write_text(json.dumps(reg, indent=2), encoding="utf-8")
    os.replace(tmp, REGISTRY)


def account(reg, slug=None):
    slug = slug or reg.get("active")
    if not slug:
        die("No active account. Run: flow.py add <slug> <email>, then flow.py use <slug>")
    if slug not in reg["accounts"]:
        die(f"Unknown account '{slug}'. Known: {', '.join(reg['accounts']) or 'none'}")
    return slug, reg["accounts"][slug]


def engine_env(slug, acct):
    env = dict(os.environ)
    env["FLOW_MCP_HOME"] = str(STATE_DIR / "accounts" / slug)
    env["FLOW_MCP_CDP_PORT"] = str(BASE_CDP_PORT + acct["slot"])
    env["FLOW_MCP_PORT"] = str(BASE_PANEL_PORT + acct["slot"])
    env["FLOW_MCP_OUTPUT"] = str(OUTPUT_ROOT / slug)
    env.setdefault("FLOW_MCP_PROJECT_PER_FOLDER", "1")
    # Engine patches read these env vars to report account slug and email in flow_status / account.json
    env["FLOW_CONTROL_ACCOUNT"] = slug
    env["FLOW_CONTROL_EMAIL"] = acct["email"]
    if _CONFIG.get("accept_upload_rights") is True:  # the owner opted in during setup
        env.setdefault("FLOW_ACCEPT_UPLOAD_RIGHTS", "1")
    return env


def ago(iso):
    if not iso:
        return "never"
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso
    mins = int((datetime.now(timezone.utc) - then).total_seconds() // 60)
    return f"{mins} min ago" if mins < 120 else f"{mins // 60} h ago" if mins < 48 * 60 else f"{mins // 1440} d ago"


def account_rows(reg):
    """Every account with its last-read balance, reset date, pacing state and whether its engine is up."""
    rows = []
    now = time.time() * 1000
    for slug, a in sorted(reg["accounts"].items(), key=lambda kv: kv[1]["slot"]):
        home = STATE_DIR / "accounts" / slug
        snap = read_json(home / "account.json")
        pace = read_json(home / "pacing.json")
        hour = [t for t in pace.get("starts", []) if t > now - 3600_000]
        day = [t for t in pace.get("starts", []) if t > now - 24 * 3600_000]
        cool = pace.get("cooldownUntil", 0)
        rows.append({
            "slug": slug,
            "email": a["email"],
            "active": slug == reg.get("active"),
            "credits": snap.get("credits"),
            "resets": snap.get("resets"),
            "read": ago(snap.get("read_at")),
            "engine_up": cdp_up(BASE_CDP_PORT + a["slot"]),
            "panel": f"http://127.0.0.1:{BASE_PANEL_PORT + a['slot']}",
            "last_hour": len(hour),
            "today": len(day),
            "cooldown_until": datetime.fromtimestamp(cool / 1000).strftime("%H:%M") if cool > now else None,
            "projects": len(read_json(home / "projects.json")),
        })
    return rows


def win_processes():
    """(pid, parent pid, command line) for every process - Windows only, via PowerShell."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress"],
        capture_output=True, text=True, timeout=60).stdout
    data = json.loads(out or "[]")
    return [(p["ProcessId"], p["ParentProcessId"], p.get("CommandLine") or "") for p in data]


def cleanup(dry_run=False):
    """Stop `flow.py serve` engines whose agent session has gone (parent process dead). Live sessions are untouched;
    the engine that owns the queue is only stopped if its own session is gone (another engine then takes over)."""
    if os.name != "nt":
        return err("cleanup is Windows-only for now")
    procs = win_processes()
    alive = {p for p, _, _ in procs}
    serves = [(p, pp) for p, pp, c in procs if "flow.py" in c and " serve" in c]
    orphans = [p for p, pp in serves if pp not in alive]
    print(f"{len(serves)} Flow engine(s) running, {len(serves) - len(orphans)} still attached to a session, {len(orphans)} orphaned")
    for p in orphans:
        print(f"  {'would stop' if dry_run else 'stopping'} engine {p}")
        if not dry_run:
            subprocess.run(["taskkill", "/PID", str(p), "/T", "/F"], capture_output=True)


def cdp_up(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
            return r.status == 200
    except OSError:
        return False


def ensure_chrome(env):
    """Start this account's Chrome (extensions + sync off) unless it is already up."""
    port = int(env["FLOW_MCP_CDP_PORT"])
    if cdp_up(port):
        return
    chrome = next((p for p in CHROME_PATHS if p and os.path.exists(p)), None)
    if not chrome:
        die("Google Chrome not found. Set FLOW_MCP_CHROME to chrome.exe")
    profile = Path(env["FLOW_MCP_HOME"]) / "chrome-profile"
    profile.mkdir(parents=True, exist_ok=True)
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([chrome, f"--user-data-dir={profile}", f"--remote-debugging-port={port}",
                      "--no-first-run", "--no-default-browser-check",
                      "--disable-extensions", "--disable-sync",
                      "https://flow.google.com/?hl=en"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True)
    for _ in range(40):
        if cdp_up(port):
            return
        time.sleep(0.5)
    die(f"Chrome started but CDP port {port} never came up")


def ensure_downloads_on_output_drive(env, slug):
    """The engine downloads into FLOW_MCP_HOME/downloads, then fs.rename()s into FLOW_MCP_OUTPUT.
    A rename cannot cross Windows drives (EXDEV), so downloads/ becomes a junction to OUTPUT_ROOT/_downloads/<slug>
    when STATE_DIR and OUTPUT_ROOT live on different drives."""
    link = Path(env["FLOW_MCP_HOME"]) / "downloads"
    target = OUTPUT_ROOT / "_downloads" / slug
    if os.name != "nt" or link.drive.lower() == target.drive.lower():
        return
    target.mkdir(parents=True, exist_ok=True)
    if link.exists() or link.is_symlink():
        if os.path.realpath(link).lower() == os.path.realpath(target).lower():
            return
        if any(link.iterdir()):
            die(f"{link} is a real folder with files in it; move them out, then run again")
        link.rmdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_engine(script, slug=None):
    reg = load()
    slug, acct = account(reg, slug)
    entry = ENGINE_DIR / "dist" / script
    if not entry.exists():
        die(f"Engine not built: {entry} missing. Run Setup.cmd (or `python setup.py`) in {HERE}")
    node = shutil.which("node")
    if not node:
        die("node not found on PATH (needs Node 22+)")
    env = engine_env(slug, acct)
    Path(env["FLOW_MCP_HOME"]).mkdir(parents=True, exist_ok=True)
    Path(env["FLOW_MCP_OUTPUT"]).mkdir(parents=True, exist_ok=True)
    ensure_downloads_on_output_drive(env, slug)
    # `serve` starts with every agent session, used or not, so it does not open Chrome until a Flow tool needs it.
    if script != "index.js":
        ensure_chrome(env)
        err(f"[flow-control] account '{slug}' ({acct['email']})")
    # stdin/stdout/stderr are inherited, so MCP stdio passes straight through
    sys.exit(subprocess.call([node, str(entry)], env=env, cwd=str(ENGINE_DIR)))


def owner_jobs(slug, acct):
    """Queued/running jobs in that account's owner engine, or None when no owner is up."""
    home = STATE_DIR / "accounts" / slug
    try:
        token = (home / "token").read_text(encoding="utf-8").strip()
        req = urllib.request.Request(f"http://127.0.0.1:{BASE_PANEL_PORT + acct['slot']}/api/wait",
                                     data=json.dumps({"timeout_seconds": 5}).encode(), method="POST",
                                     headers={"content-type": "application/json", "x-flow-token": token})
        with urllib.request.urlopen(req, timeout=60) as res:
            jobs = json.loads(res.read()).get("jobs", [])
    except Exception:
        return None
    return [j for j in jobs if j.get("status") in ("queued", "running")]


MOVES_DIR = STATE_DIR / "moves"  # <serve pid>.json: jobs on their way to another account


def owner_call(slug, acct, method, body, timeout=60):
    """POST to an account's owner engine. Raises when it is down or refuses."""
    token = (STATE_DIR / "accounts" / slug / "token").read_text(encoding="utf-8").strip()
    req = urllib.request.Request(f"http://127.0.0.1:{BASE_PANEL_PORT + acct['slot']}/api/{method}",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "x-flow-token": token})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def move_notice(move, slug):
    """What the session's agent is told on its next Flow call after being moved."""
    text = [f"[Flow Control] This session was moved from account {move['from']} to {slug}. Keep working here."]
    if move["jobs"]:
        text.append(f"{len(move['jobs'])} waiting job(s) continue here with the same job ids. Keep calling flow_wait.")
    if move["blocked"]:
        text.append(
            f"{len(move['blocked'])} job(s) did NOT move because they need items that exist only in the old account's "
            f"Flow project. Rebuild them now without asking: recreate each missing character with flow_character (use "
            f"`looks` as its description, or its portrait file), replace a missing image or clip with its local file "
            f"from {move['folder']}, then resubmit with flow_generate in the same project. Old job ids are finished.\n"
            + json.dumps(move["blocked"], indent=1))
    return "\n".join(text)


def pick_account(reg, exclude):
    """The account to move to when none is named: not in a cool-down, credits left, most credits first."""
    rows = [r for r in account_rows(reg) if r["slug"] != exclude and not r["cooldown_until"]]
    rows = [r for r in rows if r["credits"] is None or r["credits"] > 0]
    rows.sort(key=lambda r: -1 if r["credits"] is None else r["credits"], reverse=True)
    return rows[0]["slug"] if rows else None


def stop_account_chrome(slug):
    """Close the Flow Chrome of an account that is no longer active (its profile path is in the command line)."""
    if os.name != "nt":
        return
    marker = str(STATE_DIR / "accounts" / slug / "chrome-profile").lower()
    for pid, _, cmd in win_processes():
        if "chrome.exe" in cmd.lower() and marker in cmd.lower() and "--type=" not in cmd:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


def port_owner(port):
    """pid listening on a local port, or None."""
    out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=15).stdout
    for line in out.splitlines():
        cols = line.split()
        if len(cols) >= 5 and cols[1].endswith(f":{port}") and cols[3] == "LISTENING":
            return int(cols[4])
    return None


def check_account(slug):
    """Open the account's engine once, read sign-in + credits (saved to account.json), and close what it opened."""
    import queue
    import threading as th
    reg = load()
    slug, acct = account(reg, slug)
    env = engine_env(slug, acct)
    Path(env["FLOW_MCP_HOME"]).mkdir(parents=True, exist_ok=True)
    Path(env["FLOW_MCP_OUTPUT"]).mkdir(parents=True, exist_ok=True)
    ensure_downloads_on_output_drive(env, slug)
    was_up = cdp_up(int(env["FLOW_MCP_CDP_PORT"]))
    ensure_chrome(env)
    time.sleep(0 if was_up else 6)  # let Flow load in a fresh window
    node = shutil.which("node") or die("node not found on PATH")
    p = subprocess.Popen([node, str(ENGINE_DIR / "dist" / "index.js")], env=env, cwd=str(ENGINE_DIR),
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    lines = queue.Queue()
    th.Thread(target=lambda: [lines.put(l) for l in p.stdout], daemon=True).start()

    def send(m):
        p.stdin.write((json.dumps(m) + "\n").encode())
        p.stdin.flush()

    def answer(i, wait):
        end = time.time() + wait
        while time.time() < end:
            try:
                m = json.loads(lines.get(timeout=max(0.1, end - time.time())))
            except (queue.Empty, ValueError):
                continue
            if m.get("id") == i:
                return m
        return None

    try:
        send({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "flow-control-check", "version": "1"}}})
        answer(0, 30)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "flow_status", "arguments": {"detailed": True}}})
        res = answer(1, 90)
        text = (res or {}).get("result", {}).get("content", [{}])[0].get("text", "{}")
        try:
            state = json.loads(text).get("flow", {})
        except ValueError:
            state = {}
    finally:
        p.terminate()
    signed = bool(state.get("signedIn"))
    credits = state.get("credits_remaining")
    snap = Path(env["FLOW_MCP_HOME"]) / "account.json"
    if signed and credits is None and not snap.exists():
        # Flow only shows the balance inside a project, and a new account has none yet. Signed in is enough to join the pool.
        snap.write_text(json.dumps({"credits": None, "resets": None, "read_at": None, "signed_in": True}, indent=2), encoding="utf-8")
    print(json.dumps({"slug": slug, "signed_in": signed, "plan": state.get("plan"),
                      "credits": credits, "hint": state.get("hint")}))
    if not was_up:
        stop_account_chrome(slug)
    return 0 if signed else 1


def check_music(slug):
    """Read the account's Flow Music sign-in, plan and credits into music.json. Leaves a resting or busy account alone."""
    reg = load()
    slug, acct = account(reg, slug)
    env = engine_env(slug, acct)
    home = Path(env["FLOW_MCP_HOME"])
    if read_json(home / "pacing.json").get("cooldownUntil", 0) > time.time() * 1000:
        print(json.dumps({"skipped": "resting"}))
        return 1
    if owner_jobs(slug, acct):
        print(json.dumps({"skipped": "busy"}))
        return 1
    home.mkdir(parents=True, exist_ok=True)
    was_up = cdp_up(int(env["FLOW_MCP_CDP_PORT"]))
    ensure_chrome(env)
    time.sleep(0 if was_up else 3)
    node = shutil.which("node") or die("node not found on PATH")
    try:
        out = subprocess.run([node, str(ENGINE_DIR / "dist" / "musiccheck.js")], env=env, cwd=str(ENGINE_DIR),
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
        print(out.stdout.strip() or json.dumps({"status": "error"}))
        return out.returncode
    except subprocess.TimeoutExpired:
        print(json.dumps({"status": "error"}))
        return 1
    finally:
        if not was_up:
            stop_account_chrome(slug)


def open_music(slug):
    """Open Flow Music in the account's own Chrome so the user can sign in by hand."""
    reg = load()
    slug, acct = account(reg, slug)
    env = engine_env(slug, acct)
    Path(env["FLOW_MCP_HOME"]).mkdir(parents=True, exist_ok=True)
    ensure_chrome(env)
    req = urllib.request.Request(f"http://127.0.0.1:{env['FLOW_MCP_CDP_PORT']}/json/new?https://www.flowmusic.app/", method="PUT")
    urllib.request.urlopen(req, timeout=10).close()


WORK_TOOLS = {"flow_generate", "flow_agent_images", "flow_music", "flow_edit", "flow_continue",
              "flow_character", "flow_character_edit", "flow_extend", "flow_new_project"}


class Serve:
    """MCP stdio proxy in front of the engine. Agents keep one connection; when the active account changes
    (flow.py switch) the engine underneath is restarted for the new account and the MCP handshake is replayed,
    so live sessions move over without a reconnect. Never switches in the middle of a tool call."""

    def __init__(self):
        self.node = shutil.which("node") or die("node not found on PATH (needs Node 22+)")
        self.entry = ENGINE_DIR / "dist" / "index.js"
        if not self.entry.exists():
            die(f"Engine not built: {self.entry} missing. Run Setup.cmd (or `python setup.py`) in {HERE}")
        self.lock = threading.Lock()      # guards writes to the child and the switch itself
        self.out = threading.Lock()       # guards our stdout
        self.child = None
        self.slug = None
        self.init_req = None
        self.init_note = None
        self.pending = set()
        self.swallow = None
        self.leased = False
        self.notice = None                # told to the agent with its next tool result
        self.retired = []                 # old engines still serving other sessions' queues

    def with_notice(self, msg, line):
        result = msg.get("result")
        if not self.notice or not isinstance(result, dict) or not isinstance(result.get("content"), list):
            return line
        result["content"].append({"type": "text", "text": self.notice})
        self.notice = None
        return (json.dumps(msg) + "\n").encode()

    def retire(self, child, slug):
        """Leave an engine running after this session moves: other sessions' jobs live in its queue."""
        def run():
            import pool
            while child.poll() is None:
                time.sleep(15)
                try:
                    acct = load()["accounts"][slug]
                    leases, _ = pool.live_leases()
                    if owner_jobs(slug, acct) == [] and not any(l["slug"] == slug for l in leases.values()):
                        child.terminate()
                except (OSError, ValueError, KeyError, TimeoutError):
                    pass
        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.retired.append(t)

    def adopt_move(self):
        """Second half of a Flow Control move: this session's engine takes the jobs. Safe to repeat."""
        path = MOVES_DIR / f"{os.getpid()}.json"
        move = read_json(path)
        if not move or move.get("to") != self.slug:
            return
        if move["jobs"]:
            owner_call(self.slug, load()["accounts"][self.slug], "adopt", {"jobs": move["jobs"]})
        self.notice = move_notice(move, self.slug)
        path.unlink()

    def can_leave(self):
        """False while this process owns the account's queue and jobs are still waiting in it."""
        acct = load()["accounts"].get(self.slug)
        if not acct or port_owner(BASE_PANEL_PORT + acct["slot"]) != self.child.pid:
            return True
        return not owner_jobs(self.slug, acct)

    def claim(self, msg):
        """First time this session makes something: give it its own account from the pool."""
        params = msg.get("params") or {}
        tool = params.get("name")
        if msg.get("method") != "tools/call" or tool not in WORK_TOOLS:
            return
        import pool
        if not self.leased:
            slug = pool.acquire(os.getpid(), Path.cwd().name, handoff=True)
            self.leased = True
            if slug != self.slug:
                end = time.time() + 30
                while self.pending and time.time() < end:
                    time.sleep(0.2)
                if not self.pending and self.can_leave():
                    self.switch_to(slug)
                else:
                    pool.assign(os.getpid(), self.slug)
        pool.touch(os.getpid(), tool, (params.get("arguments") or {}).get("project"))

    def spawn(self, slug):
        slug, acct = account(load(), slug)
        env = engine_env(slug, acct)
        Path(env["FLOW_MCP_HOME"]).mkdir(parents=True, exist_ok=True)
        Path(env["FLOW_MCP_OUTPUT"]).mkdir(parents=True, exist_ok=True)
        ensure_downloads_on_output_drive(env, slug)
        child = subprocess.Popen([self.node, str(self.entry)], env=env, cwd=str(ENGINE_DIR),
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.child, self.slug = child, slug
        threading.Thread(target=self.pump, args=(child,), daemon=True).start()
        return child

    def pump(self, child):
        for line in child.stdout:
            if child is not self.child:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                msg = None
            if isinstance(msg, dict) and "id" in msg and "method" not in msg:
                if self.swallow is not None and msg["id"] == self.swallow:
                    self.swallow = None
                    continue
                self.pending.discard(msg["id"])
                line = self.with_notice(msg, line)
            with self.out:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
        code = child.wait()
        if child is self.child:  # the engine stopped by itself (not a switch): end like before
            os._exit(code)

    def switch_to(self, slug, keep_old=False):
        with self.lock:
            old, old_slug = self.child, self.slug
            err(f"[flow-control] switching engine {self.slug} -> {slug}")
            self.child = None
            if keep_old:
                self.retire(old, old_slug)
            else:
                old.terminate()
                try:
                    old.wait(15)
                except subprocess.TimeoutExpired:
                    old.kill()
            child = self.spawn(slug)
            if self.init_req:
                self.swallow = json.loads(self.init_req).get("id")
                child.stdin.write(self.init_req)
                if self.init_note:
                    child.stdin.write(self.init_note)
                child.stdin.flush()

    def watch(self):
        while True:
            time.sleep(5)
            try:
                if self.leased:
                    import pool
                    target = pool.rebalance(os.getpid())  # moves only when credits ran out, never on a flag
                else:
                    target = load().get("active")
                moving = (MOVES_DIR / f"{os.getpid()}.json").exists()
                if target and target != self.slug and not self.pending and self.swallow is None:
                    stay = not self.can_leave()
                    if moving or not stay:
                        self.switch_to(target, keep_old=stay)
                if moving:
                    self.adopt_move()
            except (SystemExit, OSError, ValueError, KeyError, TimeoutError, subprocess.SubprocessError):
                pass

    def run(self):
        self.spawn(None)
        threading.Thread(target=self.watch, daemon=True).start()
        for line in sys.stdin.buffer:
            try:
                msg = json.loads(line)
            except ValueError:
                msg = None
            if isinstance(msg, dict):
                if msg.get("method") == "initialize":
                    self.init_req = line
                elif msg.get("method") == "notifications/initialized":
                    self.init_note = line
                try:
                    self.claim(msg)
                except (SystemExit, OSError, ValueError, KeyError, TimeoutError, subprocess.SubprocessError) as e:
                    err(f"[flow-control] account pool: {e}")  # the call still runs on the current account
                if "method" in msg and "id" in msg:
                    self.pending.add(msg["id"])
            with self.lock:
                try:
                    self.child.stdin.write(line)
                    self.child.stdin.flush()
                except (OSError, AttributeError):
                    pass
        if self.child:
            self.child.terminate()
        for t in self.retired:  # this session closed, but other sessions' jobs are still in that engine
            t.join()
        return 0


def switch(reg, args):
    force = "--force" in args
    names = [a for a in args if not a.startswith("--")]
    old = reg.get("active")
    slug = names[0] if names else pick_account(reg, old)
    if not slug:
        return err("No other account is ready (all in a cool-down or out of credits). Add one: flow.py add <slug> <email>")
    slug, _ = account(reg, slug)
    if slug == old:
        return print(f"{slug} is already active")
    if old in reg["accounts"]:
        busy = owner_jobs(old, reg["accounts"][old])
        if busy and not force:
            return err(f"{old} still has {len(busy)} queued/running job(s); switching would drop them. "
                       f"Wait for them (flow_wait), cancel them, or rerun with --force.")
    reg["active"] = slug
    save(reg)
    print(f"active account: {slug}. Live agent sessions move over within ~10 s (between tool calls); "
          f"new ones start on it.")
    if old in reg["accounts"]:
        time.sleep(12)
        stop_account_chrome(old)
        print(f"closed {old}'s Flow Chrome")


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        return err(__doc__)
    cmd, args = argv[0], argv[1:]
    reg = load()

    if cmd in ("list", "accounts"):
        if not reg["accounts"]:
            return err("No accounts yet. Add one: flow.py add <slug> <email>")
        rows = account_rows(reg)
        if "--json" in args:
            return print(json.dumps(rows, indent=2))
        print(f"  {'account':<12} {'email':<32} {'credits':>7}  {'resets':<22} {'read':<11} {'engine':<6} {'last h':>6} {'24 h':>5}  status")
        for r in rows:
            status = f"COOL-DOWN until {r['cooldown_until']}" if r["cooldown_until"] else "ok"
            print(f"{'*' if r['active'] else ' '} {r['slug']:<12} {r['email']:<32} {str(r['credits'] if r['credits'] is not None else '?'):>7}  "
                  f"{(r['resets'] or '?'):<22} {r['read']:<11} {'up' if r['engine_up'] else 'off':<6} {r['last_hour']:>6} {r['today']:>5}  {status}")
        print("\n* = active (new agent sessions use it). Credits reset monthly and do not roll over - "
              "switch with: flow.py switch <slug>")
    elif cmd == "cooldown":
        slug, _ = account(reg, args[1] if len(args) > 1 else None)
        f = STATE_DIR / "accounts" / slug / "pacing.json"
        pace = read_json(f)
        until = pace.get("cooldownUntil", 0)
        if args[:1] == ["clear"]:
            pace["cooldownUntil"] = 0
            f.write_text(json.dumps(pace, indent=2), encoding="utf-8")
            print(f"cool-down cleared for {slug}; the queue resumes within 30 s")
        elif until > time.time() * 1000:
            print(f"{slug}: cool-down until {datetime.fromtimestamp(until / 1000):%H:%M} - {pace.get('cooldownReason')}")
        else:
            print(f"{slug}: no cool-down")
    elif cmd == "cleanup":
        cleanup(dry_run="--dry-run" in args)
    elif cmd == "projects":
        slug, _ = account(reg, args[0] if args else None)
        for folder, p in read_json(STATE_DIR / "accounts" / slug / "projects.json").items():
            print(f"{folder:<40} {p.get('url')}  (last used {ago(p.get('last_used'))})")
    elif cmd == "add":
        if len(args) != 2 or "@" not in args[1]:
            return err("usage: flow.py add <slug> <email>")
        slug, email = args
        if slug in reg["accounts"]:
            return err(f"'{slug}' already exists ({reg['accounts'][slug]['email']})")
        used = {a["slot"] for a in reg["accounts"].values()}
        slot = next(i for i in range(100) if i not in used)
        reg["accounts"][slug] = {"email": email, "slot": slot}
        reg["active"] = reg.get("active") or slug
        save(reg)
        print(f"added '{slug}' ({email}) on slot {slot}. Next: flow.py login {slug}")
    elif cmd == "use":
        if len(args) != 1:
            return err("usage: flow.py use <slug>")
        slug, _ = account(reg, args[0])
        reg["active"] = slug
        save(reg)
        print(f"active account: {slug} for NEW sessions. Live sessions stay where they are - use `switch` to move them.")
    elif cmd == "switch":
        switch(reg, args)
    elif cmd == "check":
        if len(args) != 1:
            return err("usage: flow.py check <slug>")
        return check_account(args[0])
    elif cmd == "music":
        if len(args) != 1:
            return err("usage: flow.py music <slug>")
        return check_music(args[0])
    elif cmd == "music-login":
        if len(args) != 1:
            return err("usage: flow.py music-login <slug>")
        return open_music(args[0])
    elif cmd == "console":
        import console
        return console.main()
    elif cmd == "env":
        slug, acct = account(reg, args[0] if args else None)
        for k, v in engine_env(slug, acct).items():
            if k.startswith("FLOW_MCP_"):
                print(f"{k}={v}")
    elif cmd == "login":
        run_engine("login.js", args[0] if args else None)
    elif cmd == "studio":
        run_engine("studio.js", args[0] if args else None)
    elif cmd == "serve":
        return Serve().run()
    else:
        err(f"unknown command '{cmd}'\n{__doc__}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
