#!/usr/bin/env python3
"""Flow Control account pool: which agent session works on which Google account.

A session gets an account the first time it makes something, and keeps it, so its Flow projects stay together.
Sessions spread across free accounts. An account that runs out of credits hands its session to the next one.
A Google flag never moves a session: that account rests and the user decides.

State: <STATE_DIR>/leases.json, keyed by the pid of the session's `flow.py serve` process.
"""
import contextlib
import json
import os
import socket
import time
from datetime import datetime, timezone

import flow

LOW_CREDITS = 20  # below this an account cannot pay for a clip
LEASES = flow.STATE_DIR / "leases.json"
LOCK = flow.STATE_DIR / "leases.lock"


@contextlib.contextmanager
def locked():
    """One writer at a time across all session processes."""
    flow.STATE_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + 10
    while True:
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError):
            with contextlib.suppress(OSError):
                if time.time() - LOCK.stat().st_mtime > 30:  # left behind by a killed process
                    LOCK.unlink()
                    continue
            if time.time() > deadline:
                raise TimeoutError("account pool is locked")
            time.sleep(0.05)
    try:
        yield
    finally:
        os.close(fd)
        with contextlib.suppress(OSError):
            LOCK.unlink()


def pid_alive(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def _read():
    return flow.read_json(LEASES)


def _write(leases):
    tmp = LEASES.with_suffix(".tmp")
    tmp.write_text(json.dumps(leases, indent=2), encoding="utf-8")
    os.replace(tmp, LEASES)


def live_leases():
    """Current leases, with finished sessions removed. Returns (leases, accounts that just lost a session)."""
    with locked():
        leases = _read()
        gone = [k for k in leases if not pid_alive(int(k))]
        released = sorted({leases[k]["slug"] for k in gone})
        if gone:
            for k in gone:
                del leases[k]
            _write(leases)
        return leases, released


def port_open(port):
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=0.2):
        return True
    return False


def home(slug):
    return flow.STATE_DIR / "accounts" / slug


def caps(slug):
    return {"max_per_hour": 24, "max_per_day": 150, **flow.read_json(home(slug) / "limits.json")}


def available(reg, exclude=()):
    """Accounts a session can be given: signed in, not parked, not resting, credits left, under the daily cap."""
    now = time.time() * 1000
    out = []
    for slug, a in reg["accounts"].items():
        if slug in exclude or a.get("disabled"):
            continue
        snap = flow.read_json(home(slug) / "account.json")
        if not snap:
            continue  # never confirmed as signed in
        pace = flow.read_json(home(slug) / "pacing.json")
        if pace.get("cooldownUntil", 0) > now:
            continue
        if snap.get("credits") is not None and snap["credits"] < LOW_CREDITS:
            continue
        if len([t for t in pace.get("starts", []) if t > now - 24 * 3600_000]) >= caps(slug)["max_per_day"]:
            continue
        out.append((slug, snap.get("credits") or 0, a["slot"]))
    return out


def _load(reg, slug, leases):
    n = sum(1 for l in leases.values() if l["slug"] == slug)
    # A session on an older engine holds the account without a lease.
    return n or int(port_open(flow.BASE_PANEL_PORT + reg["accounts"][slug]["slot"]))


def _pick(reg, leases, exclude=()):
    opts = available(reg, exclude)
    if not opts:
        return None
    return min(opts, key=lambda o: (_load(reg, o[0], leases), -o[1], o[2]))[0]


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def acquire(pid, label, handoff=False):
    """The session's account: its existing one, or the least busy healthy one. `handoff`: it can take moved jobs."""
    live_leases()
    with locked():
        leases = _read()
        key = str(pid)
        if key in leases:
            return leases[key]["slug"]
        reg = flow.load()
        slug = _pick(reg, leases) or reg.get("active")
        leases[key] = {"slug": slug, "label": label, "since": _stamp(), "last_used": _stamp(), "projects": [], "tool": None,
                       "handoff": handoff}
        _write(leases)
        return slug


def touch(pid, tool, project=None):
    with locked():
        leases = _read()
        lease = leases.get(str(pid))
        if not lease:
            return
        lease.update(last_used=_stamp(), tool=tool)
        if project and project not in lease["projects"]:
            lease["projects"] = (lease["projects"] + [project])[-8:]
        _write(leases)


def slug_of(pid):
    return _read().get(str(pid), {}).get("slug")


def assign(pid, slug):
    """Point a session at an account (Move button, or staying put when it cannot leave)."""
    with locked():
        leases = _read()
        if str(pid) not in leases:
            raise KeyError("that session has ended")
        leases[str(pid)]["slug"] = slug
        _write(leases)


def rebalance(pid):
    """Credits ran out and nothing is waiting on this account: move the session to the next account."""
    slug = slug_of(pid)
    reg = flow.load()
    if not slug or slug not in reg["accounts"]:
        return slug
    credits = flow.read_json(home(slug) / "account.json").get("credits")
    if credits is None or credits >= LOW_CREDITS or flow.owner_jobs(slug, reg["accounts"][slug]):
        return slug
    with locked():
        leases = _read()
        if str(pid) not in leases:
            return slug
        target = _pick(reg, leases, exclude=(slug,))
        if target:
            leases[str(pid)]["slug"] = target
            _write(leases)
        return target or slug
