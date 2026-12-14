#!/usr/bin/env python3
"""Flow Control: the local dashboard for every Google Flow account, session and piece of work.

    python console.py        # http://127.0.0.1:8700

Local only. Emails are stored in <STATE_DIR>/accounts.json (outside git). Passwords are never asked for or stored:
signing in happens by hand in each account's own Chrome window.
"""
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import flow
import pool

PORT = int(os.environ.get("FLOW_CONTROL_CONSOLE_PORT") or 8700)
HERE = Path(__file__).resolve().parent
TOKEN = secrets.token_hex(24)
IMAGE = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO = {".mp4", ".webm", ".mov"}
AUDIO = {".mp3", ".wav", ".m4a"}

busy = {}  # slug -> what the dashboard is doing for it right now
signing_in = {}  # slug -> when Sign in was pressed; its Chrome is left open
notes = {}  # slug -> problem found by the last Confirm sign-in
NO_CREDITS = "Signed in, but Flow did not show its credits. Press Confirm again."
state_lock = threading.Lock()
state = {"accounts": [], "sessions": [], "works": [], "updated": None}


def queue_of(slug, acct):
    """Live queue of an account's engine, if one is running."""
    port = flow.BASE_PANEL_PORT + acct["slot"]
    if not pool.port_open(port):
        return None
    try:
        token = (pool.home(slug) / "token").read_text(encoding="utf-8").strip()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/wait", data=b'{"timeout_seconds":5}', method="POST",
                                     headers={"content-type": "application/json", "x-flow-token": token})
        with urllib.request.urlopen(req, timeout=12) as res:
            data = json.loads(res.read())
    except Exception:
        return None
    jobs = data.get("jobs", [])
    return {
        "running": [j.get("scene") for j in jobs if j.get("status") == "running"],
        "queued": sum(1 for j in jobs if j.get("status") == "queued"),
        "done": sum(1 for j in jobs if j.get("status") == "done"),
        "failed": sum(1 for j in jobs if j.get("status") == "failed"),
        "pacing": data.get("pacing"),
    }


def account_view():
    reg = flow.load()
    leases, released = pool.live_leases()
    now = time.time() * 1000
    for slug in released:  # a session ended: close its account's Chrome unless someone still uses it
        if slug in reg["accounts"] and slug not in signing_in and not any(l["slug"] == slug for l in leases.values()) \
                and not pool.port_open(flow.BASE_PANEL_PORT + reg["accounts"][slug]["slot"]):
            threading.Thread(target=flow.stop_account_chrome, args=(slug,), daemon=True).start()
    with ThreadPoolExecutor(max_workers=8) as ex:
        queues = dict(zip(reg["accounts"], ex.map(lambda kv: queue_of(*kv), reg["accounts"].items())))
    rows = []
    for slug, a in sorted(reg["accounts"].items(), key=lambda kv: kv[1]["slot"]):
        home = pool.home(slug)
        snap = flow.read_json(home / "account.json")
        pace = flow.read_json(home / "pacing.json")
        starts = pace.get("starts", [])
        cool = pace.get("cooldownUntil", 0)
        q = queues.get(slug)
        mine = [{"id": k, **l} for k, l in leases.items() if l["slug"] == slug]
        credits = snap.get("credits")
        music = flow.read_json(home / "music.json")
        if a.get("disabled"):
            status = "parked"
        elif not snap:
            status = "signin"
        elif cool > now:
            status = "resting"
        elif credits is not None and credits < pool.LOW_CREDITS:
            status = "empty"
        elif q and (q["running"] or q["queued"]):
            status = "working"
        elif mine:
            status = "assigned"  # a session holds it, but nothing is generating
        else:
            status = "ready"
        limits = pool.caps(slug)
        rows.append({
            "slug": slug, "email": a["email"], "slot": a["slot"], "berth": a["slot"] + 1, "status": status,
            "active": slug == reg.get("active"), "credits": credits, "resets": snap.get("resets"),
            "read_at": snap.get("read_at"), "last_hour": len([t for t in starts if t > now - 3600_000]),
            "today": len([t for t in starts if t > now - 24 * 3600_000]),
            "max_per_hour": limits["max_per_hour"], "max_per_day": limits["max_per_day"],
            "cooldown_until": cool if cool > now else None, "cooldown_reason": pace.get("cooldownReason") if cool > now else None,
            "flags": pace.get("strikes", 0), "chrome": flow.cdp_up(flow.BASE_CDP_PORT + a["slot"]),
            "engine": pool.port_open(flow.BASE_PANEL_PORT + a["slot"]), "queue": q,
            "sessions": mine, "projects": len(flow.read_json(home / "projects.json")), "busy": busy.get(slug),
            "music": music.get("status"), "music_credits": music.get("credits"), "music_plan": music.get("plan"),
            "music_read": music.get("read_at"),
            "note": None if credits is not None and notes.get(slug) == NO_CREDITS else notes.get(slug),
        })
    return rows, [{"id": k, **l} for k, l in leases.items()]


def works_view():
    """What was made, by which account: every output folder is <account>/<project>."""
    reg = flow.load()
    out = []
    if not flow.OUTPUT_ROOT.exists():
        return out
    for acct_dir in flow.OUTPUT_ROOT.iterdir():
        if not acct_dir.is_dir() or acct_dir.name.startswith("_"):
            continue
        urls = flow.read_json(pool.home(acct_dir.name) / "projects.json")
        for proj in acct_dir.iterdir():
            if not proj.is_dir():
                continue
            counts = {"images": 0, "videos": 0, "music": 0}
            latest, thumb, thumb_t = 0, None, 0
            for f in proj.iterdir():
                if not f.is_file():
                    continue
                ext = f.suffix.lower()
                if ext not in IMAGE | VIDEO | AUDIO:
                    continue
                t = f.stat().st_mtime
                latest = max(latest, t)
                if ext in IMAGE:
                    counts["images"] += 1
                    if t > thumb_t:
                        thumb, thumb_t = f.name, t
                elif ext in VIDEO:
                    counts["videos"] += 1
                else:
                    counts["music"] += 1
            if not latest:
                continue
            entry = urls.get(proj.name) or {}
            out.append({"account": acct_dir.name, "email": reg["accounts"].get(acct_dir.name, {}).get("email"),
                        "project": proj.name, **counts, "updated": int(latest * 1000), "thumb": thumb, "url": entry.get("url")})
    return sorted(out, key=lambda w: -w["updated"])


def refresher():
    last_works = 0
    while True:
        try:
            rows, sessions = account_view()
            with state_lock:
                state.update(accounts=rows, sessions=sessions, updated=int(time.time() * 1000))
            if time.time() - last_works > 30:
                works = works_view()
                with state_lock:
                    state["works"] = works
                last_works = time.time()
        except Exception as e:
            print(f"[flow-control] refresh failed: {e}", file=sys.stderr)
        time.sleep(4)


def flow_cmd(*args):
    return subprocess.run([sys.executable, str(HERE / "flow.py"), *args], capture_output=True, text=True, timeout=240)


def in_background(slug, label, fn):
    if slug in busy:
        raise ValueError(f"{slug} is already busy: {busy[slug]}")
    busy[slug] = label

    def run():
        try:
            fn()
        finally:
            busy.pop(slug, None)
    threading.Thread(target=run, daemon=True).start()


def add_accounts(text):
    emails = list(dict.fromkeys(e.lower() for e in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text or "")))
    if not emails:
        raise ValueError("No email addresses found.")
    reg = flow.load()
    have = {a["email"].lower() for a in reg["accounts"].values()}
    added, skipped = [], []
    for email in emails:
        if email in have:
            skipped.append(email)
            continue
        base = re.sub(r"[^a-z0-9]+", "-", email.split("@")[0]).strip("-")[:24] or "account"
        slug, n = base, 2
        while slug in reg["accounts"]:
            slug, n = f"{base}-{n}", n + 1
        used = {a["slot"] for a in reg["accounts"].values()}
        reg["accounts"][slug] = {"email": email, "slot": next(i for i in range(200) if i not in used)}
        reg["active"] = reg.get("active") or slug
        added.append(slug)
    flow.save(reg)
    return {"added": added, "skipped": skipped}


def check_music(slug, keep_note=False):
    try:
        info = json.loads(flow_cmd("music", slug).stdout.strip().splitlines()[-1])
    except (IndexError, ValueError, OSError, subprocess.SubprocessError):
        info = {"status": "error"}
    text = {"resting": "Flow Music was not checked because this account is resting.",
            "busy": "Flow Music was not checked because this account is generating."}.get(info.get("skipped"))
    if info.get("status") == "signin":
        text = "Flow Music needs sign-in. Press Music sign-in."
    elif info.get("status") == "error":
        text = "Could not read Flow Music. Press Check music again."
    if info.get("status") == "ready":
        signing_in.pop(slug, None)
    if text and not (keep_note and notes.get(slug)):
        notes[slug] = text


def folder_name(project):
    return re.sub(r"[^\w.-]+", "_", project, flags=re.ASCII)  # same rule as the engine's projectDir


def save_move(path, move):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(move, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def move_session(reg, session, slug):
    """Move a session and its waiting jobs. Saved to disk before the old queue gives them up, so none can vanish."""
    leases, _ = pool.live_leases()
    if session not in leases:
        raise ValueError("That session has ended.")
    lease, old = leases[session], leases[session]["slug"]
    if old == slug:
        return {"message": "Already there."}
    if slug not in {o[0] for o in pool.available(reg)}:
        raise ValueError(f"{slug} is not Ready.")
    acct = reg["accounts"].get(old)
    waiting = flow.owner_jobs(old, acct) if acct else None
    if not waiting:
        pool.assign(int(session), slug)
        return {"message": f"Moving the session to {slug} between tool calls."}
    if not lease.get("handoff"):
        raise ValueError("This session uses the older Flow connection. Reconnect Flow in it, then move it.")
    mine = {folder_name(p) for p in lease["projects"]}
    shared = mine & {folder_name(p) for k, l in leases.items() if k != session and l["slug"] == old for p in l["projects"]}
    if shared:
        raise ValueError(f"Another session also uses {', '.join(sorted(shared))}, so its jobs cannot be split.")
    running = [j.get("scene") for j in waiting if j.get("status") == "running" and Path(j.get("project", "")).name in mine]
    if running:
        raise ValueError(f"{running[0]} is generating right now. Move the session when it finishes.")
    path = flow.MOVES_DIR / f"{session}.json"
    if path.exists():
        raise ValueError("This session is already moving.")
    flow.MOVES_DIR.mkdir(parents=True, exist_ok=True)
    try:
        plan = flow.owner_call(old, acct, "handoff", {"projects": sorted(mine)}) if mine else {"jobs": [], "blocked": []}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError(f"The engine on {old} is an older version. Its jobs can move after it restarts.") from e
        raise
    move = {"from": old, "to": slug, "folder": str(flow.OUTPUT_ROOT / old), **plan}
    save_move(path, move)
    try:
        ids = [j["id"] for j in plan["jobs"] + plan["blocked"]]
        taken = set(flow.owner_call(old, acct, "handoff", {"projects": sorted(mine), "take": ids})["taken"]) if ids else set()
    except Exception:
        path.unlink(missing_ok=True)  # the old queue still has every job
        raise
    move["jobs"] = [j for j in plan["jobs"] if j["id"] in taken]
    move["blocked"] = [j for j in plan["blocked"] if j["id"] in taken]
    save_move(path, move)
    pool.assign(int(session), slug)
    text = f"Moving {len(move['jobs'])} waiting job(s) to {slug}."
    if move["blocked"]:
        text += f" {len(move['blocked'])} use items from {old}, so the session's agent will rebuild them on its next Flow call."
    return {"message": text}


def do_action(body):
    action = body.get("action")
    reg = flow.load()
    if action == "add":
        return add_accounts(body.get("emails"))
    if action == "rescue":  # one click: the least busy Ready account
        session = str(body.get("session"))
        leases, _ = pool.live_leases()
        if session not in leases:
            raise ValueError("That session has ended.")
        with pool.locked():
            target = pool._pick(reg, leases, exclude=(leases[session]["slug"],))
        if not target:
            raise ValueError("No other account is Ready.")
        return move_session(reg, session, target)
    slug = body.get("slug")
    if slug not in reg["accounts"]:
        raise ValueError("Unknown account.")
    if action == "signin":
        signing_in[slug] = time.time()
        in_background(slug, "Opening Chrome", lambda: flow_cmd("login", slug))
        return {"message": f"Chrome is opening for {reg['accounts'][slug]['email']}. Sign in there, then press Confirm."}
    if action == "check":
        def run():
            try:
                info = json.loads(flow_cmd("check", slug).stdout.strip().splitlines()[-1])
            except (IndexError, ValueError, OSError, subprocess.SubprocessError):
                notes[slug] = "Could not read this account. Keep its Chrome open and press Confirm again."
                return
            if not info.get("signed_in"):
                notes[slug] = "Not signed in yet. Finish in its Chrome, then press Confirm again."
                return
            signing_in.pop(slug, None)
            if info.get("credits") is None:
                notes[slug] = NO_CREDITS
            busy[slug] = "Checking Flow Music"
            check_music(slug, keep_note=True)
        notes.pop(slug, None)
        in_background(slug, "Checking sign-in", run)
        return {"message": "Checking Flow and Flow Music."}
    if action == "music":
        notes.pop(slug, None)
        in_background(slug, "Checking Flow Music", lambda: check_music(slug))
        return {"message": "Checking Flow Music."}
    if action == "musicsignin":
        signing_in[slug] = time.time()
        notes.pop(slug, None)
        in_background(slug, "Opening Flow Music", lambda: flow_cmd("music-login", slug))
        return {"message": "Flow Music is opening in this account's Chrome. Sign in there, then press Check music."}
    if action == "park":
        reg["accounts"][slug]["disabled"] = not reg["accounts"][slug].get("disabled")
        flow.save(reg)
        return {"message": "Parked: no new sessions." if reg["accounts"][slug]["disabled"] else "Back in the pool."}
    if action == "move":
        return move_session(reg, str(body.get("session")), slug)
    if action == "folder":
        project = body.get("project")
        folder = flow.OUTPUT_ROOT / slug
        folder.mkdir(parents=True, exist_ok=True)  # a new account has made nothing yet
        if project:
            if project not in {p.name for p in folder.iterdir() if p.is_dir()}:
                raise ValueError("Unknown project.")
            folder = folder / project
        subprocess.Popen(["explorer", str(folder)])
        return {"message": "Opened."}
    raise ValueError("Unknown action.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def host_ok(self):
        return self.headers.get("host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.host_ok():
            return self.send_json(403, {"error": "Bad host."})
        url = urlparse(self.path)
        if url.path == "/":
            raw = (HERE / "console.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN).encode()
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.send_header("cache-control", "no-store")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            return self.wfile.write(raw)
        if url.path == "/favicon.ico":
            ico = HERE / "app" / "flow-control.ico"
            if not ico.is_file():
                self.send_response(204)
                return self.end_headers()
            raw = ico.read_bytes()
            self.send_response(200)
            self.send_header("content-type", "image/x-icon")
            self.send_header("cache-control", "no-cache")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            return self.wfile.write(raw)
        if self.headers.get("x-flow-control") != TOKEN and parse_qs(url.query).get("t", [""])[0] != TOKEN:
            return self.send_json(401, {"error": "Reload the page."})
        if url.path == "/api/state":
            with state_lock:
                return self.send_json(200, state)
        if url.path == "/thumb":
            q = parse_qs(url.query)
            acct, project, name = (q.get(k, [""])[0] for k in ("a", "p", "f"))
            with state_lock:
                known = any(w["account"] == acct and w["project"] == project and w["thumb"] == name for w in state["works"])
            if not known:
                return self.send_json(404, {"error": "Not found."})
            f = flow.OUTPUT_ROOT / acct / project / name
            raw = f.read_bytes()
            self.send_response(200)
            self.send_header("content-type", mimetypes.guess_type(name)[0] or "image/jpeg")
            self.send_header("cache-control", "max-age=60")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            return self.wfile.write(raw)
        self.send_json(404, {"error": "Not found."})

    def do_POST(self):
        if not self.host_ok() or self.headers.get("x-flow-control") != TOKEN:
            return self.send_json(403, {"error": "Reload the page."})
        try:
            length = min(int(self.headers.get("content-length") or 0), 100_000)
            self.send_json(200, do_action(json.loads(self.rfile.read(length) or b"{}")))
        except (ValueError, KeyError, OSError, TimeoutError) as e:
            self.send_json(400, {"error": str(e)})


def main():
    threading.Thread(target=refresher, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Flow Control: http://127.0.0.1:{PORT}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
