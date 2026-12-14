#!/usr/bin/env python3
"""One-step setup for Flow Control (Windows 11).

1. Checks Python 3.10+, Git, Node.js 20+ / npm, and Google Chrome.
2. Clones GTAI-1/flow-mcp at pinned commit 25be199 into ./engine, applies
   engine-patches/*.patch, and runs `npm install && npm run build`.
3. Saves output folder configuration to ~/.flow-control/config.json.
4. Generates ready-to-use MCP config snippets in ./mcp-configs/ for
   Claude Code, Antigravity, Cursor, Codex, and OpenCode.
5. Optionally installs the agent skill (~/.claude/skills, ~/.agents/skills)
   and desktop/startup shortcuts (Install Flow Control.cmd).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE_REPO = "https://github.com/GTAI-1/flow-mcp.git"
ENGINE_COMMIT = "25be199"
ENGINE_BRANCH = "flow-control"
ENGINE_DIR = HERE / "engine"
PATCH_DIR = HERE / "engine-patches"
STATE_DIR = Path(
    os.environ.get("FLOW_CONTROL_STATE")
    or (Path.home() / ".flow-control")
)
CHROME_PATHS = [
    os.environ.get("FLOW_MCP_CHROME"),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
]


def run(cmd, cwd=None, check=True):
    print(f"  > {' '.join(str(c) for c in cmd)}")
    return subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None, check=check)


def capture(cmd, cwd=None):
    return subprocess.run(
        [str(c) for c in cmd],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
    )


def check_prereqs():
    print("\n[1/5] Checking prerequisites...")
    if sys.version_info < (3, 10):
        sys.exit(f"Python 3.10+ is required (found {sys.version.split()[0]}).")
    print(f"  Python : {sys.version.split()[0]} ({sys.executable})")

    git = shutil.which("git")
    if not git:
        sys.exit("Git was not found on PATH. Install Git for Windows: https://git-scm.com/download/win")
    print(f"  Git    : {capture([git, '--version']).stdout.strip()}")

    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        sys.exit("Node.js 22+ and npm are required. Install Node.js LTS: https://nodejs.org/")
    ver_str = capture([node, "-v"]).stdout.strip()
    m = re.match(r"v?(\d+)", ver_str)
    major = int(m.group(1)) if m else 0
    if major < 20:
        sys.exit(f"Node.js 20+ (22+ recommended) is required (found {ver_str}).")
    print(f"  Node   : {ver_str} ({node})")

    chrome = next((p for p in CHROME_PATHS if p and os.path.exists(p)), None)
    if chrome:
        print(f"  Chrome : {chrome}")
    else:
        print("  Chrome : NOT FOUND in default paths (install Chrome or set FLOW_MCP_CHROME before signing in).")
    return git, npm


def setup_engine(git, npm, rebuild=False):
    print("\n[2/5] Setting up flow-mcp engine...")
    patches = sorted(PATCH_DIR.glob("*.patch"))
    if not patches:
        sys.exit(f"No patches found in {PATCH_DIR}")

    if not ENGINE_DIR.exists():
        run([git, "clone", ENGINE_REPO, ENGINE_DIR])
    elif not (ENGINE_DIR / ".git").exists():
        sys.exit(f"{ENGINE_DIR} exists but is not a git repo. Move or remove it and re-run setup.")

    # Ensure local git identity exists inside engine/ so `git am` works even on a fresh PC
    if not capture([git, "-C", ENGINE_DIR, "config", "user.name"]).stdout.strip():
        run([git, "-C", ENGINE_DIR, "config", "user.name", "Flow Control Setup"])
    if not capture([git, "-C", ENGINE_DIR, "config", "user.email"]).stdout.strip():
        run([git, "-C", ENGINE_DIR, "config", "user.email", "setup@flow-control.local"])

    branch = capture([git, "-C", ENGINE_DIR, "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    # Running setup again after downloading a newer Flow Control rebuilds the engine when its version or patch changed.
    want = hashlib.sha256(ENGINE_COMMIT.encode() + b"".join(p.read_bytes() for p in patches)).hexdigest()
    marker = ENGINE_DIR / ".git" / "flow-control-version"
    have = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    already_patched = branch == ENGINE_BRANCH and have == want and (ENGINE_DIR / "dist" / "index.js").exists()

    if rebuild:
        already_patched = False
    if already_patched:
        print(f"  Engine already on branch '{ENGINE_BRANCH}' and built. (Pass --rebuild to refresh.)")
        return

    if not already_patched:
        capture([git, "-C", ENGINE_DIR, "am", "--abort"])
        run([git, "-C", ENGINE_DIR, "fetch", "--all", "--tags"])
        run([git, "-C", ENGINE_DIR, "checkout", "-f", "-B", ENGINE_BRANCH, ENGINE_COMMIT])
        run([git, "-C", ENGINE_DIR, "am", *[str(p) for p in patches]])

    print("\n  Installing npm dependencies and building TypeScript engine...")
    run([npm, "install"], cwd=ENGINE_DIR)
    run([npm, "run", "build"], cwd=ENGINE_DIR)

    if not (ENGINE_DIR / "dist" / "index.js").exists():
        sys.exit("Build finished, but engine/dist/index.js is missing.")
    marker.write_text(want, encoding="utf-8")
    print("  Engine built successfully.")


def configure_paths(output_arg=None, yes=False):
    print("\n[3/5] Configuring local state and output folder...")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    cfg_path = STATE_DIR / "config.json"
    existing = {}
    if cfg_path.exists():
        try:
            existing = json.loads(cfg_path.read_text(encoding="utf-8"))
        except ValueError:
            existing = {}

    default_out = existing.get("output_dir") or str(Path.home() / "Flow Outputs")
    if output_arg:
        chosen = str(Path(output_arg).expanduser())
    elif yes:
        chosen = default_out
    else:
        raw = input(f"  Where should generated images/videos/music be saved? [{default_out}]: ").strip()
        chosen = str(Path(raw).expanduser()) if raw else default_out

    Path(chosen).mkdir(parents=True, exist_ok=True)
    cfg = {
        **existing,
        "engine_dir": str(ENGINE_DIR),
        "output_dir": chosen,
    }
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"  State folder  : {STATE_DIR}")
    print(f"  Output folder : {chosen}")
    return cfg


def ask_upload_rights(yes=False):
    """Agreeing to Google's notice is the account owner's decision: never assumed, not even with --yes."""
    cfg_path = STATE_DIR / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    if yes:
        cfg.setdefault("accept_upload_rights", False)
    else:
        print("\n  On an account's first image upload, Flow asks you to confirm that you have the rights to what you")
        print("  upload and that you follow Google's Prohibited Use Policy.")
        ans = input("  Let the tool press 'I agree' on that notice for all your accounts? [y/N]: ").strip().lower()
        cfg["accept_upload_rights"] = ans in ("y", "yes")
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    if not cfg["accept_upload_rights"]:
        print("  OK: Flow will stop at that notice once per account, and you press 'I agree' yourself.")


def write_mcp_configs():
    print("\n[4/5] Generating MCP config snippets...")
    out_dir = HERE / "mcp-configs"
    out_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    flow_py = str(HERE / "flow.py")

    mcp_json = {
        "mcpServers": {
            "flow": {
                "command": py,
                "args": [flow_py, "serve"],
            }
        }
    }
    (out_dir / "mcp_config.json").write_text(json.dumps(mcp_json, indent=2) + "\n", encoding="utf-8")

    codex_toml = (
        "[mcp_servers.flow]\n"
        f'command = {json.dumps(py)}\n'
        f'args = [{json.dumps(flow_py)}, "serve"]\n'
    )
    (out_dir / "codex-config.toml").write_text(codex_toml, encoding="utf-8")

    claude_cmd = f'claude mcp add --scope user flow -- "{py}" "{flow_py}" serve'
    (out_dir / "claude-code-command.txt").write_text(claude_cmd + "\n", encoding="utf-8")

    print(f"  Saved snippets to: {out_dir}")
    print(f"  Claude Code command:\n    {claude_cmd}")


def install_skills_and_app(yes=False, install_skills=False, skip_skills=False, install_app=False):
    print("\n[5/5] Agent skill & desktop app...")
    skill_src = HERE / "skills" / "flow-control"

    do_skills = install_skills
    if skip_skills:
        do_skills = False
    elif not yes and not install_skills:
        ans = input("  Install the 'flow-control' skill for Claude Code / Antigravity / Codex (~/.claude & ~/.agents)? [Y/n]: ").strip().lower()
        do_skills = ans in ("", "y", "yes")
    elif yes and not install_skills:
        do_skills = True

    if do_skills and skill_src.exists():
        for root in (Path.home() / ".claude" / "skills", Path.home() / ".agents" / "skills"):
            root.mkdir(parents=True, exist_ok=True)
            dest = root / "flow-control"
            if dest.exists():
                print(f"  Skill already exists at {dest} (left unchanged)")
                continue
            shutil.copytree(skill_src, dest)
            print(f"  Installed skill -> {dest}")

    do_app = install_app
    if not yes and not install_app and os.name == "nt":
        ans = input("  Install the Flow Control desktop icon + Windows sign-in auto-start? [Y/n]: ").strip().lower()
        do_app = ans in ("", "y", "yes")

    if do_app and os.name == "nt":
        ps_script = HERE / "app" / "install.ps1"
        run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_script)])


def main():
    parser = argparse.ArgumentParser(description="Set up Flow Control")
    parser.add_argument("--output", help="Output directory for generated media")
    parser.add_argument("--rebuild", action="store_true", help="Re-apply patches and rebuild flow-mcp")
    parser.add_argument("--yes", "-y", action="store_true", help="Accept defaults without prompting")
    parser.add_argument("--install-skills", action="store_true", help="Copy skill to ~/.claude/skills and ~/.agents/skills")
    parser.add_argument("--skip-skills", action="store_true", help="Skip installing the agent skill")
    parser.add_argument("--install-app", action="store_true", help="Install desktop/startup shortcuts")
    args = parser.parse_args()

    print("=== Flow Control Setup ===")
    git, npm = check_prereqs()
    setup_engine(git, npm, rebuild=args.rebuild)
    configure_paths(output_arg=args.output, yes=args.yes)
    ask_upload_rights(yes=args.yes)
    write_mcp_configs()
    install_skills_and_app(
        yes=args.yes,
        install_skills=args.install_skills,
        skip_skills=args.skip_skills,
        install_app=args.install_app,
    )

    print("\n=== Setup Complete ===")
    print("Next steps:")
    print("  1. Open Flow Control (Desktop icon, or run: python flow.py console -> http://127.0.0.1:8700)")
    print("  2. Click '+ Attach accounts', paste your Gmail(s), then Sign in + Check each one.")
    print("  3. Connect your AI agent using mcp-configs/claude-code-command.txt or mcp-configs/mcp_config.json.")
    print("  4. Read README.md (for you) and AGENT_GUIDE.md (for your agents).")


if __name__ == "__main__":
    main()
