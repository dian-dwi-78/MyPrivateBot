import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.database as db
from core.config import GLOBAL_OWNER_ID, BOT_NAME, PREFIX


async def main():
    await db.init_db()

    parser = argparse.ArgumentParser(description=f"{BOT_NAME} Shell Admin & Kill Switch CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("pair", help="Create a 5-minute pairing code for a new Discord account")

    p_ls = sub.add_parser("principals", help="List paired owner principals")
    p_ls.set_defaults(cmd="principals")

    p_rev = sub.add_parser("revoke", help="Revoke a principal_id")
    p_rev.add_argument("principal_id", type=int)

    p_ks = sub.add_parser("kill-switch", help="Turn Kill Switch ON or OFF")
    p_ks.add_argument("state", choices=["on", "off"])

    p_aud = sub.add_parser("audit", help="View recent tamper-evident audit logs")
    p_aud.add_argument("--limit", type=int, default=20)

    sub.add_parser("totp", help="Show current Web Control Plane TOTP code & URI")

    args = parser.parse_args()

    if args.cmd == "pair":
        code, exp = await db.create_pairing_code(GLOBAL_OWNER_ID, ttl_minutes=5)
        print(f"\n[PAIRING CODE CREATED]\nKode      : {code}\nExpires   : {exp} UTC\nCara Pakai: Kirim '{PREFIX}claim {code}' dari akun Discord baru.")

    elif args.cmd == "principals":
        rows = await db.list_owner_principals(GLOBAL_OWNER_ID)
        print("\n=== OWNER PRINCIPALS ===")
        for r in rows:
            status = "REVOKED" if r["revoked_at"] else "ACTIVE"
            print(f"ID={r['principal_id']} | {r['platform']}:{r['external_id']} | {status} | verified={r['verified_at']}")

    elif args.cmd == "revoke":
        ok = await db.revoke_principal(args.principal_id)
        print("Principal berhasil dicabut (REVOKED)." if ok else "Principal ID tidak ditemukan.")

    elif args.cmd == "kill-switch":
        target = (args.state == "on")
        await db.set_kill_switch(target, actor="shell_cli", global_owner_id=GLOBAL_OWNER_ID)
        print(f"Kill Switch berhasil diubah ke: {'AKTIF (LOCKED)' if target else 'NONAKTIF (NORMAL)'}")

    elif args.cmd == "audit":
        logs = await db.get_recent_audit_logs(args.limit)
        print(f"\n=== {len(logs)} AUDIT LOG TERBARU ===")
        for l in logs:
            print(f"#{l['id']} [{l['ts']}] actor={l['actor']} event={l['event']} hash={l['entry_hash'][:12]}.. | {l['details_json']}")

    elif args.cmd == "totp":
        from core.security import generate_totp_code
        from core.config import DASHBOARD_TOTP_SECRET, OWNER_NAME
        code = generate_totp_code(DASHBOARD_TOTP_SECRET)
        clean_issuer = "".join(c for c in BOT_NAME if c.isalnum()) or "MyPrivateBot"
        uri = f"otpauth://totp/{clean_issuer}:{OWNER_NAME}?secret={DASHBOARD_TOTP_SECRET}&issuer={clean_issuer}"
        print("\n=== DASHBOARD TOTP AUTHENTICATOR ===")
        print(f"Secret Base32 : {DASHBOARD_TOTP_SECRET}")
        print(f"URI OtpAuth   : {uri}")
        print(f"Kode Saat Ini : {code} (Berlaku 30 detik)")


if __name__ == "__main__":
    asyncio.run(main())
