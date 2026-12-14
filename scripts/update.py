#!/usr/bin/env python3
"""
Safe Non-Destructive Updater for MyPrivateBot:
1. Creates a hot SQLite backup (backups/pre_update_<timestamp>.db)
2. Pulls latest changes via git pull --ff-only (without touching ignored .env or DB)
3. Re-runs --post-pull using the newly updated code:
   - Updates pip dependencies from requirements.txt
   - Appends ONLY missing new keys from .env.example into .env (preserving all existing user settings)
   - Runs idempotent db.init_db() migrations (never resets or wipes user data)
   - Refreshes Desktop shortcut on Windows
"""

import argparse
import asyncio
import datetime
import os
import sqlite3
import subprocess
import sys
from typing import Dict, List, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

ENV_PATH = os.path.join(BASE_DIR, ".env")
ENV_EXAMPLE_PATH = os.path.join(BASE_DIR, ".env.example")


def backup_sqlite_db(db_path: str) -> str:
    if not os.path.isfile(db_path):
        print("[UPDATE] No existing database file found yet; skipping pre-update backup.")
        return ""
    backup_dir = os.path.join(BASE_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(backup_dir, f"pre_update_{ts}.db")

    src = sqlite3.connect(db_path, timeout=30.0)
    dst = sqlite3.connect(dest)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    print(f"[UPDATE] Database backup created: {dest}")
    return dest


def _parse_env_keys(path: str) -> Tuple[List[str], Dict[str, str]]:
    if not os.path.isfile(path):
        return [], {}
    lines: List[str] = []
    values: Dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            lines.append(line)
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            values[k.strip()] = v.strip()
    return lines, values


def sync_env_preserving_existing(
    env_path: str = ENV_PATH,
    example_path: str = ENV_EXAMPLE_PATH,
) -> List[str]:
    """
    Appends only missing keys from .env.example to .env.
    Never modifies or deletes any existing user key/value in .env.
    """
    if not os.path.isfile(example_path):
        return []
    if not os.path.isfile(env_path):
        print("[UPDATE] .env not found yet (run scripts/setup.py for initial configuration).")
        return []

    _, ex_vals = _parse_env_keys(example_path)
    cur_lines, cur_vals = _parse_env_keys(env_path)
    added_keys: List[str] = []
    new_lines: List[str] = []

    for k, default_v in ex_vals.items():
        if k not in cur_vals:
            new_lines.append(f"{k}={default_v}")
            added_keys.append(k)

    if added_keys:
        with open(env_path, "a", encoding="utf-8") as f:
            if cur_lines and cur_lines[-1].strip() != "":
                f.write("\n")
            f.write("# --- Added automatically by MyPrivateBot Updater ---\n")
            for nl in new_lines:
                f.write(nl + "\n")
        print(f"[UPDATE] Added {len(added_keys)} new default key(s) to .env: {', '.join(added_keys)}")
    else:
        print("[UPDATE] .env already contains all keys; existing values preserved untouched.")
    return added_keys


def ensure_user_custom_dir() -> str:
    """Ensures git-ignored user_custom/ exists with a starter custom.css if not present."""
    custom_dir = os.path.join(BASE_DIR, "user_custom")
    os.makedirs(custom_dir, exist_ok=True)
    css_path = os.path.join(custom_dir, "custom.css")
    if not os.path.isfile(css_path):
        with open(css_path, "w", encoding="utf-8") as f:
            f.write(
                "/* Personal UI CSS overrides preserved across updates.\n"
                " * Examples:\n"
                " * :root { --accent: #8b5cf6; --accent-hover: #7c3aed; }\n"
                " */\n"
            )
    return custom_dir


def _has_tracked_git_changes() -> bool:
    res = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
    )
    return bool(res.returncode == 0 and res.stdout.strip())


def run_git_pull() -> bool:
    if not os.path.isdir(os.path.join(BASE_DIR, ".git")):
        print("[UPDATE] Not a git checkout; skipping git pull.")
        return True

    stashed = False
    if _has_tracked_git_changes():
        print("[UPDATE] Stashing local tracked code customizations before pull...")
        st_res = subprocess.run(
            ["git", "stash", "push", "-m", "mpb-auto-update"],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
        )
        if st_res.returncode == 0 and "No local changes" not in (st_res.stdout + st_res.stderr):
            stashed = True

    res = subprocess.run(
        ["git", "pull", "--ff-only"],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
    )
    if res.stdout.strip():
        print(res.stdout.strip())
    if res.returncode != 0:
        print(f"[ERROR] git pull --ff-only failed:\n{res.stderr.strip()}")
        if stashed:
            print("[UPDATE] Restoring local stash after pull failure...")
            subprocess.run(["git", "stash", "pop"], cwd=BASE_DIR)
        print("Pastikan tidak ada konflik pada file kode ter-track (data .env, .db, & user_custom/ Anda tetap aman).")
        return False

    if stashed:
        print("[UPDATE] Re-applying local tracked customizations from stash...")
        pop_res = subprocess.run(
            ["git", "stash", "pop"],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
        )
        if pop_res.returncode != 0:
            print("[WARN] Beberapa kustomisasi kode berkonflik saat re-apply; perubahan Anda aman di `git stash list`.")
            if pop_res.stderr.strip():
                print(pop_res.stderr.strip())
    return True


def _resolved_db_path() -> str:
    from dotenv import load_dotenv
    load_dotenv(ENV_PATH, override=True)
    raw = os.getenv("DB_PATH", "myprivatebot.db").strip() or "myprivatebot.db"
    return raw if os.path.isabs(raw) else os.path.join(BASE_DIR, raw)


def run_post_pull_tasks(skip_pip: bool = False) -> int:
    if not skip_pip:
        req_file = os.path.join(BASE_DIR, "requirements.txt")
        if os.path.isfile(req_file):
            print("[UPDATE] Updating Python dependencies...")
            res = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", req_file, "--upgrade-strategy", "only-if-needed"],
                cwd=BASE_DIR,
            )
            if res.returncode != 0:
                print("[WARN] Dependency install returned non-zero status; continuing schema check.")

    sync_env_preserving_existing()
    ensure_user_custom_dir()

    import core.database as db
    asyncio.run(db.init_db())
    print("[UPDATE] Database schema verified/migrated safely (existing records preserved).")

    if sys.platform == "win32":
        from scripts.create_shortcut import create_windows_desktop_shortcut
        create_windows_desktop_shortcut()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Safe Non-Destructive MyPrivateBot Updater")
    parser.add_argument("--post-pull", action="store_true", help="Internal phase after git pull")
    parser.add_argument("--skip-git", action="store_true", help="Skip git pull step")
    parser.add_argument("--skip-pip", action="store_true", help="Skip pip install step")
    args = parser.parse_args()

    if args.post_pull:
        return run_post_pull_tasks(skip_pip=args.skip_pip)

    print("=== MyPrivateBot Safe Updater ===")
    db_path = _resolved_db_path()
    backup_sqlite_db(db_path)

    if not args.skip_git:
        if not run_git_pull():
            return 1

    # Re-exec with --post-pull so updated requirements/.env.example/db migrations are loaded cleanly
    cmd = [sys.executable, os.path.abspath(__file__), "--post-pull"]
    if args.skip_pip:
        cmd.append("--skip-pip")
    return subprocess.call(cmd, cwd=BASE_DIR)


if __name__ == "__main__":
    raise SystemExit(main())
