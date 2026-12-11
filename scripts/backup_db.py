import os
import sys
import glob
import gzip
import shutil
import sqlite3
import tempfile
import datetime
import argparse

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.config import DB_PATH, LOCAL_TZ, BOT_NAME
from core.security import encrypt_secret_blob, decrypt_secret_blob

BACKUP_DIR = os.path.join(ROOT_DIR, "data", "backups")
DEFAULT_KEEP_COUNT = 7


def create_encrypted_backup(keep_count: int = DEFAULT_KEEP_COUNT) -> str:
    """
    Performs a safe SQLite online hot-backup, compresses with gzip,
    encrypts with AES-256-GCM, sets chmod 600, and rotates old backups.
    """
    if not os.path.exists(DB_PATH):
        raise FileNotFoundError(f"Database utama tidak ditemukan di: {DB_PATH}")

    os.makedirs(BACKUP_DIR, exist_ok=True)
    now_local = datetime.datetime.now(LOCAL_TZ)
    ts_str = now_local.strftime("%Y%m%d_%H%M%S")
    out_filename = f"mpb_db_{ts_str}.db.gz.enc"
    out_path = os.path.join(BACKUP_DIR, out_filename)

    # 1. Safe Online SQLite Backup to a temporary file (handles WAL safely)
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp_f:
        tmp_db_path = tmp_f.name

    try:
        src_conn = sqlite3.connect(DB_PATH, timeout=15.0)
        dst_conn = sqlite3.connect(tmp_db_path)
        with dst_conn:
            src_conn.backup(dst_conn)
        dst_conn.close()
        src_conn.close()

        with open(tmp_db_path, "rb") as f:
            raw_db_bytes = f.read()
    finally:
        if os.path.exists(tmp_db_path):
            os.remove(tmp_db_path)

    # 2. Compress with Gzip & Encrypt with AES-256-GCM (hex encoded inside secret blob)
    compressed_bytes = gzip.compress(raw_db_bytes, compresslevel=6)
    encrypted_b64 = encrypt_secret_blob(compressed_bytes.hex())

    with open(out_path, "w", encoding="ascii") as f:
        f.write(encrypted_b64)

    # Enforce strict file permission 600 (Section 7.1 T8)
    try:
        os.chmod(out_path, 0o600)
    except Exception:
        pass

    # 3. Rotate old backups (keep only the newest `keep_count` files)
    all_backups = sorted(glob.glob(os.path.join(BACKUP_DIR, "mpb_db_*.db.gz.enc")))
    if keep_count > 0 and len(all_backups) > keep_count:
        for old_file in all_backups[:-keep_count]:
            try:
                os.remove(old_file)
            except Exception:
                pass

    return out_path


def restore_encrypted_backup(backup_file_path: str, target_db_path: str = DB_PATH) -> int:
    """
    Decrypts an AES-256-GCM backup file, decompresses gzip, verifies SQLite integrity,
    and restores it to target_db_path. Returns restored size in bytes.
    """
    if not os.path.exists(backup_file_path):
        raise FileNotFoundError(f"File backup tidak ditemukan: {backup_file_path}")

    with open(backup_file_path, "r", encoding="ascii") as f:
        encrypted_b64 = f.read().strip()

    compressed_hex = decrypt_secret_blob(encrypted_b64)
    compressed_bytes = bytes.fromhex(compressed_hex)
    raw_db_bytes = gzip.decompress(compressed_bytes)

    # Verify SQLite header magic bytes
    if not raw_db_bytes.startswith(b"SQLite format 3\x00"):
        raise ValueError("File hasil dekripsi bukan database SQLite yang valid!")

    # Create safety copy of current DB before overwriting
    if os.path.exists(target_db_path):
        pre_restore_copy = target_db_path + ".pre_restore"
        shutil.copy2(target_db_path, pre_restore_copy)

    # Remove stale WAL/SHM files before replacing DB
    for suffix in ("-wal", "-shm"):
        wal_file = target_db_path + suffix
        if os.path.exists(wal_file):
            os.remove(wal_file)

    with open(target_db_path, "wb") as f:
        f.write(raw_db_bytes)

    return len(raw_db_bytes)


def list_available_backups():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    files = sorted(glob.glob(os.path.join(BACKUP_DIR, "mpb_db_*.db.gz.enc")), reverse=True)
    if not files:
        print("Belum ada file cadangan terenkripsi di data/backups/.")
        return
    print(f"\n=== DAFTAR CADANGAN TERENKRIPSI ({len(files)} File) ===")
    for idx, path in enumerate(files, 1):
        size_kb = os.path.getsize(path) / 1024
        print(f"[{idx}] {os.path.basename(path)} ({size_kb:.2f} KB) -> {path}")


def main():
    parser = argparse.ArgumentParser(description=f"{BOT_NAME} Encrypted Database Backup & Restore Utility")
    sub = parser.add_subparsers(dest="cmd", required=True)

    b_cmd = sub.add_parser("create", help="Buat cadangan database terenkripsi sekarang")
    b_cmd.add_argument("--keep", type=int, default=DEFAULT_KEEP_COUNT, help="Jumlah cadangan terbaru yang disimpan")

    sub.add_parser("list", help="Lihat daftar cadangan terenkripsi yang tersedia")

    r_cmd = sub.add_parser("restore", help="Pulihkan (restore) database dari file cadangan terenkripsi")
    r_cmd.add_argument("file", help="Path ke file .db.gz.enc (atau ketik 'latest' untuk cadangan terbaru)")

    args = parser.parse_args()

    if args.cmd == "create":
        out = create_encrypted_backup(keep_count=args.keep)
        size_kb = os.path.getsize(out) / 1024
        print(f"[BACKUP SUCCESS] Cadangan terenkripsi dibuat: {out} ({size_kb:.2f} KB)")

    elif args.cmd == "list":
        list_available_backups()

    elif args.cmd == "restore":
        target_file = args.file
        if target_file.lower() == "latest":
            files = sorted(glob.glob(os.path.join(BACKUP_DIR, "mpb_db_*.db.gz.enc")))
            if not files:
                print("[ERROR] Tidak ada file cadangan untuk dipulihkan.")
                raise SystemExit(1)
            target_file = files[-1]

        restored_bytes = restore_encrypted_backup(target_file)
        print(f"[RESTORE SUCCESS] Database berhasil dipulihkan dari {target_file} ({restored_bytes // 1024} KB).")


if __name__ == "__main__":
    main()