import re
import shlex
import difflib
import secrets
import datetime
from typing import Dict, Any, List, Optional, Tuple

import core.database as db
import os
from core.config import LOCAL_TZ, BOT_NAME, OWNER_NAME, PREFIX as COMMAND_PREFIX
from core.security import sanitize

AMOUNT_REGEX = re.compile(r"^[1-9][0-9]{0,10}$")

# ==========================================
# 1. FORMATTER & VALIDATOR INTEGER RUPIAH (FR-F3, FR-F9, SI-15)
# ==========================================
def format_idr(amount: int) -> str:
    """Formats an integer amount as Rp1.250.000 (or -Rp50.000 if negative)."""
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise TypeError("SI-15 Violation: Nominal uang wajib bertipe integer murni.")
    sign = "-" if amount < 0 else ""
    formatted = f"{abs(amount):,}".replace(",", ".")
    return f"{sign}Rp{formatted}"

def mask_amount_for_audit(amount: int) -> str:
    """Masks exact financial figures for audit logs (FR-F11)."""
    digits = len(str(abs(int(amount))))
    return f"REDACTED_IDR(digits={digits})"

def parse_strict_amount(raw_token: str) -> int:
    """
    Validates nominal string strictly against ^[1-9][0-9]{0,10}$ (max Rp 99.999.999.999).
    Rejects dots, commas, 'k', 'rb', 'jt', zero, negative, or decimals (FR-F3).
    """
    token = raw_token.strip()
    if not AMOUNT_REGEX.match(token):
        raise ValueError(
            f"Nominal `{sanitize(token, 30)}` tidak valid. "
            f"Tulis angka digit saja dalam rupiah tanpa titik/koma/singkatan (contoh: `100000` untuk Rp100.000)."
        )
    val = int(token)
    if val <= 0 or val > 99_999_999_999:
        raise ValueError("Nominal harus antara 1 s.d. 99999999999 rupiah.")
    return val

# ==========================================
# 2. QUERY AKUN, KATEGORI, & PERHITUNGAN SALDO LEDGER (FR-F5, FR-F6, FR-F7)
# ==========================================
async def list_accounts(include_archived: bool = False) -> List[Dict[str, Any]]:
    conn = await db.get_db()
    try:
        q = "SELECT * FROM fin_accounts" if include_archived else "SELECT * FROM fin_accounts WHERE archived_at IS NULL"
        q += " ORDER BY is_default DESC, account_id ASC"
        async with conn.execute(q) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

async def list_categories(kind_filter: Optional[str] = None, include_archived: bool = False) -> List[Dict[str, Any]]:
    conn = await db.get_db()
    try:
        clauses = []
        params = []
        if not include_archived:
            clauses.append("archived_at IS NULL")
        if kind_filter in ("income", "expense"):
            clauses.append("kind IN (?, 'both')")
            params.append(kind_filter)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        q = f"SELECT * FROM fin_categories {where_sql} ORDER BY sort_order ASC, name ASC"
        async with conn.execute(q, tuple(params)) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

async def resolve_account(account_name: Optional[str] = None) -> Dict[str, Any]:
    accounts = await list_accounts(include_archived=False)
    if not accounts:
        raise ValueError("Belum ada akun keuangan aktif.")

    if not account_name:
        for a in accounts:
            if a["is_default"] == 1:
                return a
        return accounts[0]

    clean_target = account_name.lstrip("@").strip().lower()
    for a in accounts:
        if a["name"].lower() == clean_target:
            return a

    active_names = ", ".join(f"`@{a['name']}`" for a in accounts)
    raise ValueError(
        f"Akun `@{sanitize(clean_target, 30)}` tidak ditemukan atau sudah diarsipkan. "
        f"Akun aktif saat ini: {active_names}"
    )

async def resolve_category(cat_name: str, expected_kind: str) -> Dict[str, Any]:
    cats = await list_categories(kind_filter=expected_kind, include_archived=False)
    clean_target = cat_name.strip().lower()
    for c in cats:
        if c["name"].lower() == clean_target:
            return c

    all_names = [c["name"] for c in cats]
    suggestions = difflib.get_close_matches(cat_name.strip(), all_names, n=3, cutoff=0.35)
    sug_str = f" Maksud kamu mungkin: {', '.join(f'`{s}`' for s in suggestions)}?" if suggestions else ""
    avail_str = ", ".join(f"`{n}`" for n in all_names)
    raise ValueError(
        f"Kategori `{sanitize(cat_name, 40)}` tidak ditemukan untuk {expected_kind}.{sug_str}\n"
        f"Daftar kategori aktif: {avail_str}\n"
        f"*(Kategori baru dapat ditambahkan melalui tab Keuangan di Web Dashboard)*"
    )

async def compute_account_balances(include_archived: bool = False) -> Tuple[List[Dict[str, Any]], int]:
    """
    Computes exact integer balance for every account directly from the append-only ledger (FR-F5, D8):
      Balance = opening_balance_idr
              + SUM(income on account)
              - SUM(expense on account)
              + SUM(transfer into to_account_id)
              - SUM(transfer out of account_id)
              + SUM(adjustment on account_id) / - SUM(adjustment out of to_account_id)
              + Reversal effects (exact opposite of the reversed transaction!)
    """
    conn = await db.get_db()
    try:
        q_acc = "SELECT * FROM fin_accounts" if include_archived else "SELECT * FROM fin_accounts WHERE archived_at IS NULL"
        q_acc += " ORDER BY is_default DESC, account_id ASC"
        async with conn.execute(q_acc) as cur:
            accounts = [dict(r) for r in await cur.fetchall()]

        # Fetch all ledger rows joined with original reversed txn if any
        q_txn = """
            SELECT
                t.txn_id, t.kind, t.amount_idr, t.account_id, t.to_account_id,
                t.reverses_txn_id,
                orig.kind AS orig_kind,
                orig.account_id AS orig_account_id,
                orig.to_account_id AS orig_to_account_id
            FROM fin_transactions t
            LEFT JOIN fin_transactions orig ON t.reverses_txn_id = orig.txn_id
            ORDER BY t.txn_id ASC
        """
        async with conn.execute(q_txn) as cur:
            txns = await cur.fetchall()

        deltas: Dict[int, int] = {a["account_id"]: int(a["opening_balance_idr"]) for a in accounts}

        def _add_delta(acc_id: Optional[int], delta_val: int):
            if acc_id is not None and acc_id in deltas:
                deltas[acc_id] += int(delta_val)

        for row in txns:
            amt = int(row["amount_idr"])
            k = row["kind"]
            if k == "income":
                _add_delta(row["account_id"], +amt)
            elif k == "expense":
                _add_delta(row["account_id"], -amt)
            elif k == "transfer":
                _add_delta(row["account_id"], -amt)
                _add_delta(row["to_account_id"], +amt)
            elif k == "adjustment":
                # If to_account_id is set (negative adjustment), subtract from to_account_id; else add to account_id
                if row["to_account_id"] is not None and row["to_account_id"] == row["account_id"]:
                    _add_delta(row["account_id"], -amt)
                else:
                    _add_delta(row["account_id"], +amt)
            elif k == "reversal":
                okind = row["orig_kind"]
                if okind == "income":
                    _add_delta(row["orig_account_id"], -amt)
                elif okind == "expense":
                    _add_delta(row["orig_account_id"], +amt)
                elif okind == "transfer":
                    _add_delta(row["orig_account_id"], +amt)
                    _add_delta(row["orig_to_account_id"], -amt)
                elif okind == "adjustment":
                    if row["orig_to_account_id"] is not None and row["orig_to_account_id"] == row["orig_account_id"]:
                        _add_delta(row["orig_account_id"], +amt)
                    else:
                        _add_delta(row["orig_account_id"], -amt)

        total_idr = 0
        for a in accounts:
            bal = deltas.get(a["account_id"], int(a["opening_balance_idr"]))
            a["balance_idr"] = bal
            total_idr += bal

        return accounts, total_idr
    finally:
        await conn.close()

# ==========================================
# 3. ATOMIC LEDGER WRITERS (FR-F6, FR-F8, FR-F10, SI-13)
# ==========================================
async def record_transaction(
    kind: str,
    amount_idr: int,
    account_id: int,
    source: str,
    source_ref: str,
    category_id: Optional[int] = None,
    to_account_id: Optional[int] = None,
    note: str = "",
    ts_override: Optional[str] = None
) -> Tuple[Dict[str, Any], bool]:
    """
    Atomically inserts a transaction into fin_transactions with synchronous=FULL.
    Idempotent on (source, source_ref) (FR-F8): returns (existing_row, False) if duplicate.
    """
    if not isinstance(amount_idr, int) or isinstance(amount_idr, bool) or amount_idr <= 0:
        raise ValueError("Nominal harus berupa integer positif.")

    clean_note = sanitize(note.strip(), 200) if note else ""
    now_str = ts_override or db.utc_now_str()

    conn = await db.get_db()
    try:
        await conn.execute("PRAGMA synchronous = FULL")
        # Check idempotency first
        async with conn.execute(
            "SELECT * FROM fin_transactions WHERE source=? AND source_ref=?",
            (source, source_ref)
        ) as cur:
            existing = await cur.fetchone()
            if existing:
                return dict(existing), False

        cur = await conn.execute("""
            INSERT INTO fin_transactions (
                ts, kind, amount_idr, account_id, to_account_id, category_id,
                note, source, source_ref, reverses_txn_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
        """, (
            now_str, kind, int(amount_idr), int(account_id),
            int(to_account_id) if to_account_id is not None else None,
            int(category_id) if category_id is not None else None,
            clean_note, source, source_ref
        ))
        txn_id = cur.lastrowid
        await conn.commit()

        async with conn.execute("SELECT * FROM fin_transactions WHERE txn_id=?", (txn_id,)) as c2:
            row = dict(await c2.fetchone())
    finally:
        await conn.close()

    await db.write_audit_log(
        actor=f"owner:{source}",
        event=f"fin_{kind}_recorded",
        ref_id=str(txn_id),
        details={"amount_mask": mask_amount_for_audit(amount_idr), "account_id": account_id}
    )
    return row, True

async def reverse_transaction(
    target_txn_id: Optional[int] = None,
    source: str = "command",
    source_ref: Optional[str] = None
) -> Dict[str, Any]:
    """
    Creates an append-only 'reversal' entry for the specified transaction (or latest unreversed transaction) (FR-F10).
    """
    conn = await db.get_db()
    try:
        await conn.execute("PRAGMA synchronous = FULL")
        if target_txn_id is not None:
            async with conn.execute("SELECT * FROM fin_transactions WHERE txn_id=?", (int(target_txn_id),)) as cur:
                orig = await cur.fetchone()
            if not orig:
                raise ValueError(f"Transaksi `#{target_txn_id}` tidak ditemukan.")
        else:
            # Find latest non-reversal transaction that has not yet been reversed
            q_latest = """
                SELECT t.* FROM fin_transactions t
                LEFT JOIN fin_transactions rev ON rev.reverses_txn_id = t.txn_id
                WHERE t.kind != 'reversal' AND rev.txn_id IS NULL
                ORDER BY t.txn_id DESC LIMIT 1
            """
            async with conn.execute(q_latest) as cur:
                orig = await cur.fetchone()
            if not orig:
                raise ValueError("Tidak ada transaksi yang dapat di-undo saat ini.")

        orig_dict = dict(orig)
        if orig_dict["kind"] == "reversal":
            raise ValueError(f"Transaksi `#{orig_dict['txn_id']}` adalah entri pembalik (reversal) dan tidak bisa dibalik lagi.")

        # Check if already reversed
        async with conn.execute(
            "SELECT txn_id FROM fin_transactions WHERE reverses_txn_id=?",
            (orig_dict["txn_id"],)
        ) as cur:
            already = await cur.fetchone()
            if already:
                raise ValueError(f"Transaksi `#{orig_dict['txn_id']}` sudah pernah dibatalkan sebelumnya (oleh `#{already['txn_id']}`).")

        ref_val = source_ref or f"undo_{orig_dict['txn_id']}_{secrets.token_hex(4)}"
        now_str = db.utc_now_str()
        cur = await conn.execute("""
            INSERT INTO fin_transactions (
                ts, kind, amount_idr, account_id, to_account_id, category_id,
                note, source, source_ref, reverses_txn_id
            ) VALUES (?, 'reversal', ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            now_str,
            int(orig_dict["amount_idr"]),
            int(orig_dict["account_id"]),
            orig_dict["to_account_id"],
            orig_dict["category_id"],
            f"Reversal #{orig_dict['txn_id']}",
            source,
            ref_val,
            int(orig_dict["txn_id"])
        ))
        rev_id = cur.lastrowid
        await conn.commit()
    finally:
        await conn.close()

    await db.write_audit_log(
        actor=f"owner:{source}",
        event="fin_transaction_reversed",
        ref_id=str(rev_id),
        details={"reversed_txn_id": orig_dict["txn_id"], "amount_mask": mask_amount_for_audit(orig_dict["amount_idr"])}
    )
    return {
        "reversal_txn_id": rev_id,
        "original": orig_dict
    }

async def get_recent_transactions(limit: int = 10) -> List[Dict[str, Any]]:
    lim = max(1, min(int(limit), 25))
    conn = await db.get_db()
    try:
        q = """
            SELECT t.*, a.name AS account_name, ta.name AS to_account_name, c.name AS category_name,
                   rev.txn_id AS reversed_by_id
            FROM fin_transactions t
            LEFT JOIN fin_accounts a ON t.account_id = a.account_id
            LEFT JOIN fin_accounts ta ON t.to_account_id = ta.account_id
            LEFT JOIN fin_categories c ON t.category_id = c.category_id
            LEFT JOIN fin_transactions rev ON rev.reverses_txn_id = t.txn_id
            ORDER BY t.txn_id DESC LIMIT ?
        """
        async with conn.execute(q, (lim,)) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

async def compute_monthly_report(period_spec: str = "ini") -> Dict[str, Any]:
    now_wib = datetime.datetime.now(LOCAL_TZ)
    spec = (period_spec or "ini").strip().lower()

    if spec in ("ini", "bulan ini", ""):
        yr, mn = now_wib.year, now_wib.month
    elif spec in ("lalu", "bulan lalu"):
        first_this = now_wib.replace(day=1)
        last_prev = first_this - datetime.timedelta(days=1)
        yr, mn = last_prev.year, last_prev.month
    elif re.match(r"^\d{4}-\d{2}$", spec):
        yr, mn = map(int, spec.split("-"))
    else:
        raise ValueError("Format periode laporan tidak valid. Gunakan: `ini`, `lalu`, atau `YYYY-MM` (contoh: `2026-11`).")

    import calendar
    last_day = calendar.monthrange(yr, mn)[1]
    start_wib = datetime.datetime(yr, mn, 1, 0, 0, 0, tzinfo=LOCAL_TZ)
    end_wib = datetime.datetime(yr, mn, last_day, 23, 59, 59, tzinfo=LOCAL_TZ)
    start_utc_str = start_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    end_utc_str = end_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    conn = await db.get_db()
    try:
        # Exclude transactions that have been reversed!
        q = """
            SELECT t.*, c.name AS category_name
            FROM fin_transactions t
            LEFT JOIN fin_categories c ON t.category_id = c.category_id
            LEFT JOIN fin_transactions rev ON rev.reverses_txn_id = t.txn_id
            WHERE t.ts >= ? AND t.ts <= ?
              AND t.kind IN ('income', 'expense')
              AND rev.txn_id IS NULL
        """
        async with conn.execute(q, (start_utc_str, end_utc_str)) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

    total_income = 0
    total_expense = 0
    cat_expenses: Dict[str, int] = {}

    for r in rows:
        amt = int(r["amount_idr"])
        if r["kind"] == "income":
            total_income += amt
        elif r["kind"] == "expense":
            total_expense += amt
            cname = r.get("category_name") or "Lainnya"
            cat_expenses[cname] = cat_expenses.get(cname, 0) + amt

    top_5_cats = sorted(cat_expenses.items(), key=lambda x: x[1], reverse=True)[:5]
    return {
        "period": f"{yr:04d}-{mn:02d}",
        "total_income_idr": total_income,
        "total_expense_idr": total_expense,
        "net_idr": total_income - total_expense,
        "top_categories": top_5_cats
    }

# ==========================================
# 4. COMMAND DISPATCHER & PERSONA TEMPLATE RENDERER (FR-F1, FR-F9)
# ==========================================
def _tokenize_finance_args(raw_args_str: str) -> List[str]:
    try:
        return shlex.split(raw_args_str)
    except ValueError:
        return raw_args_str.split()

async def handle_finance_command(
    command: str,
    raw_args_list: List[str],
    message_id: str,
    is_dm: bool
) -> str:
    """
    Deterministic Finance Command Handler (Section 2.4 & 4.3).
    Never invokes LLM. Strictly enforces DM-only (FR-F1, SI-14).
    """
    if not is_dm:
        await db.write_audit_log("owner", "fin_non_dm_blocked", command, {})
        return f"{OWNER_NAME}, perintah keuangan hanya tersedia di **DM (Pesan Pribadi)**, bukan di kanal publik."

    PREFIX = COMMAND_PREFIX
    raw_joined = " ".join(raw_args_list).strip()
    tokens = _tokenize_finance_args(raw_joined) if raw_joined else []

    # 1. {PREFIX}income / {PREFIX}expense <nominal> <kategori> [@akun] [catatan]
    if command in ("income", "expense"):
        if len(tokens) < 2:
            return "Format perintah tidak valid."

        try:
            amt = parse_strict_amount(tokens[0])
        except ValueError as e:
            return str(e)

        try:
            cat_rec = await resolve_category(
                tokens[1],
                expected_kind=command
            )
        except ValueError as e:
            return str(e)

    # Lanjutkan kode asli di bawahnya.

        acc_token = None
        note_parts = []
        for tk in tokens[2:]:
            if tk.startswith("@") and acc_token is None:
                acc_token = tk
            else:
                note_parts.append(tk)

        acc_rec = await resolve_account(acc_token)
        note_str = " ".join(note_parts).strip()

        txn_row, created = await record_transaction(
            kind=command,
            amount_idr=amt,
            account_id=acc_rec["account_id"],
            source="command",
            source_ref=str(message_id),
            category_id=cat_rec["category_id"],
            note=note_str
        )

        accounts, _ = await compute_account_balances()
        new_bal = next((a["balance_idr"] for a in accounts if a["account_id"] == acc_rec["account_id"]), 0)

        dup_tag = " *(Idempoten: sudah tercatat sebelumnya)*" if not created else ""
        kind_label = "Pemasukan" if command == "income" else "Pengeluaran"
        icon = "📈" if command == "income" else "💸"
        note_line = f"\n📝 Catatan: *{txn_row['note']}*" if txn_row.get("note") else ""

        warn_line = ""
        if new_bal < 0:
            warn_line = f"\n⚠️ *Peringatan: Saldo akun `@{acc_rec['name']}` saat ini bernilai negatif ({format_idr(new_bal)})!*"
        elif acc_rec.get("low_balance_warn_idr") and new_bal < int(acc_rec["low_balance_warn_idr"]):
            warn_line = f"\n⚠️ *Peringatan: Saldo akun `@{acc_rec['name']}` berada di bawah batas aman ({format_idr(int(acc_rec['low_balance_warn_idr']))})!*"

        return (
            f"{icon} **{kind_label} Tercatat `#{txn_row['txn_id']}`**{dup_tag}\n"
            f"• **Nominal:** {format_idr(amt)}\n"
            f"• **Kategori:** {cat_rec['name']}\n"
            f"• **Akun:** @{acc_rec['name']} *(Saldo kini: **{format_idr(new_bal)}**)*"
            f"{note_line}{warn_line}\n"
            f"Semua catatan uangmu aman bersamaku, {OWNER_NAME}."
        )

    # 2. {PREFIX}transfer <nominal> <@dari> <@ke> [catatan]
    if command == "transfer":
        if len(tokens) < 3:
            return f"⚠️ Format transfer: `{PREFIX}transfer <nominal> <@dari> <@ke> [catatan]`\nContoh: `{PREFIX}transfer 50000 @BCA @Tunai tarik tunai`"

        amt = parse_strict_amount(tokens[0])
        from_acc = await resolve_account(tokens[1])
        to_acc = await resolve_account(tokens[2])
        if from_acc["account_id"] == to_acc["account_id"]:
            raise ValueError("Akun asal dan akun tujuan transfer tidak boleh sama.")

        note_str = " ".join(tokens[3:]).strip()
        txn_row, created = await record_transaction(
            kind="transfer",
            amount_idr=amt,
            account_id=from_acc["account_id"],
            to_account_id=to_acc["account_id"],
            source="command",
            source_ref=str(message_id),
            note=note_str
        )
        accounts, _ = await compute_account_balances()
        b_from = next((a["balance_idr"] for a in accounts if a["account_id"] == from_acc["account_id"]), 0)
        b_to = next((a["balance_idr"] for a in accounts if a["account_id"] == to_acc["account_id"]), 0)
        dup_tag = " *(Idempoten)*" if not created else ""

        return (
            f"🔄 **Transfer Antar-Akun `#{txn_row['txn_id']}`**{dup_tag}\n"
            f"• **Nominal:** {format_idr(amt)}\n"
            f"• **Dari:** @{from_acc['name']} *(Sisa: **{format_idr(b_from)}**)*\n"
            f"• **Ke:** @{to_acc['name']} *(Kini: **{format_idr(b_to)}**)*"
            + (f"\n📝 Catatan: *{txn_row['note']}*" if txn_row.get("note") else "")
        )

    # 3. {PREFIX}money subcommands
    sub = tokens[0].lower() if tokens else "balance"

    if sub in ("help", "bantuan"):
        return (
            f"💰 **Panduan Manajemen Keuangan {BOT_NAME} (DM-Only)**\n"
            f"`{PREFIX}income <nominal> <kategori> [@akun] [catatan]` — Catat pemasukan\n"
            f"`{PREFIX}expense <nominal> <kategori> [@akun] [catatan]` — Catat pengeluaran\n"
            f"`{PREFIX}transfer <nominal> <@dari> <@ke> [catatan]` — Pindah dana antar akun\n"
            f"`{PREFIX}money balance [@akun]` — Cek saldo per akun & total\n"
            f"`{PREFIX}money history [n]` — Lihat riwayat transaksi terakhir (maks 25)\n"
            f"`{PREFIX}money report [ini|lalu|YYYY-MM]` — Ringkasan arus kas bulanan\n"
            f"`{PREFIX}money undo [id]` — Batalkan (reverse) transaksi terakhir / ID tertentu\n"
            f"`{PREFIX}money accounts` / `categories` — Daftar akun & kategori aktif"
        )

    if sub in ("balance", "saldo"):
        await db.write_audit_log("owner:command", "fin_balance_viewed", None, {})
        if len(tokens) >= 2:
            acc = await resolve_account(tokens[1])
            accounts, _ = await compute_account_balances()
            bal = next((a["balance_idr"] for a in accounts if a["account_id"] == acc["account_id"]), 0)
            return f"💳 **Saldo Akun @{acc['name']}:** **{format_idr(bal)}**, {OWNER_NAME}."

        accounts, total_idr = await compute_account_balances()
        lines = [f"💰 **Ringkasan Saldo Dompet & Akun {OWNER_NAME}:**"]
        for a in accounts:
            def_badge = " *(Default)*" if a["is_default"] else ""
            lines.append(f"• **@{a['name']}** ({a['type']}){def_badge}: **{format_idr(a['balance_idr'])}**")
        lines.append(f"\n📊 **Total Saldo Keseluruhan:** **{format_idr(total_idr)}**")
        return "\n".join(lines)

    if sub in ("history", "riwayat"):
        n_val = 10
        if len(tokens) >= 2 and tokens[1].isdigit():
            n_val = int(tokens[1])
        await db.write_audit_log("owner:command", "fin_history_viewed", str(n_val), {})
        rows = await get_recent_transactions(limit=n_val)
        if not rows:
            return f"📜 Belum ada riwayat transaksi yang tercatat, {OWNER_NAME}."
        lines = [f"📜 **{len(rows)} Transaksi Terakhir {OWNER_NAME}:**"]
        for r in rows:
            rev_mark = f" ~(Dibatalkan oleh #{r['reversed_by_id']})~" if r.get("reversed_by_id") else ""
            sign = "+" if r["kind"] == "income" else ("-" if r["kind"] == "expense" else "↔")
            cat_or_to = f"→ @{r['to_account_name']}" if r["kind"] == "transfer" else (r.get("category_name") or r["kind"])
            note_s = f" ({r['note']})" if r.get("note") else ""
            lines.append(
                f"`#{r['txn_id']}` [{r['ts'][:16]}] **{sign}{format_idr(int(r['amount_idr']))}** "
                f"| @{r.get('account_name','?')} | {cat_or_to}{note_s}{rev_mark}"
            )
        return "\n".join(lines)

    if sub in ("report", "laporan"):
        per_arg = tokens[1] if len(tokens) >= 2 else "ini"
        await db.write_audit_log("owner:command", "fin_report_viewed", per_arg, {})
        rep = await compute_monthly_report(per_arg)
        lines = [
            f"📊 **Laporan Arus Kas Periode {rep['period']}:**",
            f"• 📈 **Total Pemasukan:** {format_idr(rep['total_income_idr'])}",
            f"• 💸 **Total Pengeluaran:** {format_idr(rep['total_expense_idr'])}",
            f"• ⚖️ **Selisih Bersih:** **{format_idr(rep['net_idr'])}**"
        ]
        if rep["top_categories"]:
            lines.append("\n🔥 **5 Kategori Pengeluaran Teratas:**")
            for idx, (cname, camt) in enumerate(rep["top_categories"], 1):
                lines.append(f"  {idx}. **{cname}**: {format_idr(camt)}")
        return "\n".join(lines)

    if sub == "undo":
        target_id = int(tokens[1]) if (len(tokens) >= 2 and tokens[1].isdigit()) else None
        res = await reverse_transaction(target_txn_id=target_id, source="command", source_ref=f"undo_{message_id}")
        orig = res["original"]
        return (
            f"↩️ **Undo Berhasil (`#{res['reversal_txn_id']}`):**\n"
            f"Transaksi `#{orig['txn_id']}` ({orig['kind']} sebesar **{format_idr(int(orig['amount_idr']))}**) "
            f"telah dibalik dengan entri *reversal* di ledger. Saldo akunmu sudah dikembalikan, {OWNER_NAME}."
        )

    if sub in ("accounts", "akun"):
        accs = await list_accounts()
        lines = ["🏦 **Daftar Akun Aktif:**"] + [
            f"• `@{a['name']}` ({a['type']})" + (" — **[Default]**" if a["is_default"] else "")
            for a in accs
        ]
        return "\n".join(lines)

    if sub in ("categories", "kategori"):
        cats = await list_categories()
        inc = [f"`{c['name']}`" for c in cats if c["kind"] in ("income", "both")]
        exp = [f"`{c['name']}`" for c in cats if c["kind"] in ("expense", "both")]
        return (
            f"🏷️ **Daftar Kategori Aktif:**\n"
            f"• **Pemasukan:** {', '.join(inc)}\n"
            f"• **Pengeluaran:** {', '.join(exp)}\n"
            f"*(Kelola/tambah kategori lewat Web Dashboard)*"
        )

    return f"Sub-command `{sanitize(sub, 20)}` tidak dikenal. Ketik `{PREFIX}money help` untuk panduan ya, {OWNER_NAME}."


# ==========================================
# 5. PHASE 7c: ACCOUNT & CATEGORY MANAGEMENT + CSV EXPORT
# ==========================================
async def create_or_update_account(
    name: str,
    acc_type: str = "cash",
    opening_balance_idr: int = 0,
    is_default: bool = False,
    low_balance_warn_idr: Optional[int] = None
) -> Dict[str, Any]:
    clean_name = sanitize(name.strip().lstrip("@"), 40)
    if not clean_name:
        raise ValueError("Nama akun tidak boleh kosong.")
    if acc_type not in ("cash", "bank", "ewallet", "other"):
        raise ValueError("Tipe akun harus salah satu dari: cash, bank, ewallet, other.")
    if not isinstance(opening_balance_idr, int) or isinstance(opening_balance_idr, bool) or opening_balance_idr < 0:
        raise ValueError("Saldo awal harus berupa integer >= 0.")

    now_s = db.utc_now_str()
    conn = await db.get_db()
    try:
        await conn.execute("PRAGMA synchronous = FULL")
        if is_default:
            await conn.execute("UPDATE fin_accounts SET is_default = 0")

        async with conn.execute("SELECT * FROM fin_accounts WHERE LOWER(name) = LOWER(?)", (clean_name,)) as cur:
            existing = await cur.fetchone()

        if existing:
            acc_id = existing["account_id"]
            await conn.execute(
                """UPDATE fin_accounts
                   SET type = ?, opening_balance_idr = ?, is_default = ?, low_balance_warn_idr = ?, archived_at = NULL
                   WHERE account_id = ?""",
                (acc_type, int(opening_balance_idr), 1 if is_default else existing["is_default"], low_balance_warn_idr, acc_id)
            )
        else:
            cur = await conn.execute(
                """INSERT INTO fin_accounts (name, type, opening_balance_idr, is_default, low_balance_warn_idr, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (clean_name, acc_type, int(opening_balance_idr), 1 if is_default else 0, low_balance_warn_idr, now_s)
            )
            acc_id = cur.lastrowid

        # Ensure at least one default account exists
        async with conn.execute("SELECT COUNT(*) AS c FROM fin_accounts WHERE is_default = 1 AND archived_at IS NULL") as cur:
            if (await cur.fetchone())["c"] == 0:
                await conn.execute("UPDATE fin_accounts SET is_default = 1 WHERE account_id = ?", (acc_id,))

        await conn.commit()
        async with conn.execute("SELECT * FROM fin_accounts WHERE account_id = ?", (acc_id,)) as cur2:
            res = dict(await cur2.fetchone())
    finally:
        await conn.close()

    await db.write_audit_log("owner:web", "fin_account_saved", str(acc_id), {"name": clean_name, "type": acc_type})
    return res

async def set_account_archive_or_default(account_id: int, action: str) -> Dict[str, Any]:
    conn = await db.get_db()
    try:
        async with conn.execute("SELECT * FROM fin_accounts WHERE account_id = ?", (int(account_id),)) as cur:
            acc = await cur.fetchone()
        if not acc:
            raise ValueError("Akun tidak ditemukan.")

        if action == "set_default":
            await conn.execute("UPDATE fin_accounts SET is_default = 0")
            await conn.execute("UPDATE fin_accounts SET is_default = 1, archived_at = NULL WHERE account_id = ?", (int(account_id),))
        elif action == "archive":
            if acc["is_default"] == 1:
                raise ValueError("Akun default utama tidak boleh diarsipkan. Pindahkan status default ke akun lain terlebih dahulu.")
            await conn.execute("UPDATE fin_accounts SET archived_at = ? WHERE account_id = ?", (db.utc_now_str(), int(account_id)))
        elif action == "unarchive":
            await conn.execute("UPDATE fin_accounts SET archived_at = NULL WHERE account_id = ?", (int(account_id),))
        else:
            raise ValueError("Aksi akun tidak dikenal.")

        await conn.commit()
        async with conn.execute("SELECT * FROM fin_accounts WHERE account_id = ?", (int(account_id),)) as cur2:
            res = dict(await cur2.fetchone())
    finally:
        await conn.close()

    await db.write_audit_log("owner:web", f"fin_account_{action}", str(account_id), {})
    return res

async def create_or_update_category(name: str, kind: str = "expense", sort_order: int = 50) -> Dict[str, Any]:
    clean_name = sanitize(name.strip(), 40)
    if not clean_name:
        raise ValueError("Nama kategori tidak boleh kosong.")
    if kind not in ("income", "expense", "both"):
        raise ValueError("Jenis kategori harus income, expense, atau both.")

    now_s = db.utc_now_str()
    conn = await db.get_db()
    try:
        async with conn.execute("SELECT * FROM fin_categories WHERE LOWER(name) = LOWER(?)", (clean_name,)) as cur:
            existing = await cur.fetchone()
        if existing:
            cid = existing["category_id"]
            await conn.execute(
                "UPDATE fin_categories SET kind = ?, sort_order = ?, archived_at = NULL WHERE category_id = ?",
                (kind, int(sort_order), cid)
            )
        else:
            cur = await conn.execute(
                "INSERT INTO fin_categories (name, kind, sort_order, created_at) VALUES (?, ?, ?, ?)",
                (clean_name, kind, int(sort_order), now_s)
            )
            cid = cur.lastrowid
        await conn.commit()
        async with conn.execute("SELECT * FROM fin_categories WHERE category_id = ?", (cid,)) as cur2:
            res = dict(await cur2.fetchone())
    finally:
        await conn.close()

    await db.write_audit_log("owner:web", "fin_category_saved", str(cid), {"name": clean_name, "kind": kind})
    return res

async def archive_or_merge_category(category_id: int, action: str = "archive", merge_into_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Archives or unarchives a category.
    Note (SI-13): Because fin_transactions is strictly append-only at the SQLite trigger level,
    merging categories archives the old category for future use while keeping historical ledger rows immutable.
    """
    conn = await db.get_db()
    try:
        async with conn.execute("SELECT * FROM fin_categories WHERE category_id = ?", (int(category_id),)) as cur:
            cat = await cur.fetchone()
        if not cat:
            raise ValueError("Kategori tidak ditemukan.")

        if action in ("archive", "merge"):
            await conn.execute("UPDATE fin_categories SET archived_at = ? WHERE category_id = ?", (db.utc_now_str(), int(category_id)))
        elif action == "unarchive":
            await conn.execute("UPDATE fin_categories SET archived_at = NULL WHERE category_id = ?", (int(category_id),))
        else:
            raise ValueError("Aksi kategori tidak valid.")

        await conn.commit()
        async with conn.execute("SELECT * FROM fin_categories WHERE category_id = ?", (int(category_id),)) as cur2:
            res = dict(await cur2.fetchone())
    finally:
        await conn.close()

    await db.write_audit_log(
        "owner:web", f"fin_category_{action}", str(category_id),
        {"merge_into_id": merge_into_id} if merge_into_id else {}
    )
    return res

async def export_transactions_csv(period_spec: Optional[str] = None) -> str:
    import io, csv
    conn = await db.get_db()
    try:
        params = []
        where_clause = ""
        if period_spec and re.match(r"^\d{4}-\d{2}$", period_spec.strip()):
            yr, mn = map(int, period_spec.strip().split("-"))
            import calendar
            last_day = calendar.monthrange(yr, mn)[1]
            s_utc = datetime.datetime(yr, mn, 1, 0, 0, 0, tzinfo=LOCAL_TZ).astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            e_utc = datetime.datetime(yr, mn, last_day, 23, 59, 59, tzinfo=LOCAL_TZ).astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            where_clause = "WHERE t.ts >= ? AND t.ts <= ?"
            params.extend([s_utc, e_utc])

        q = f"""
            SELECT t.txn_id, t.ts, t.kind, t.amount_idr,
                   a.name AS account_name, ta.name AS to_account_name,
                   c.name AS category_name, t.note, t.source, t.source_ref,
                   t.reverses_txn_id, rev.txn_id AS reversed_by_txn_id
            FROM fin_transactions t
            LEFT JOIN fin_accounts a ON t.account_id = a.account_id
            LEFT JOIN fin_accounts ta ON t.to_account_id = ta.account_id
            LEFT JOIN fin_categories c ON t.category_id = c.category_id
            LEFT JOIN fin_transactions rev ON rev.reverses_txn_id = t.txn_id
            {where_clause}
            ORDER BY t.txn_id ASC
        """
        async with conn.execute(q, tuple(params)) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "txn_id", "timestamp_utc", "kind", "amount_idr",
        "account", "to_account", "category", "note",
        "source", "reverses_txn_id", "reversed_by_txn_id", "status"
    ])
    for r in rows:
        status = "REVERSED" if r.get("reversed_by_txn_id") else ("REVERSAL_ENTRY" if r["kind"] == "reversal" else "ACTIVE")
        writer.writerow([
            r["txn_id"], r["ts"], r["kind"], r["amount_idr"],
            r.get("account_name") or "", r.get("to_account_name") or "",
            r.get("category_name") or "", r.get("note") or "",
            r["source"], r.get("reverses_txn_id") or "", r.get("reversed_by_txn_id") or "", status
        ])
    return output.getvalue()


# ==========================================
# 6. PRO FINANCE: FILTERED LEDGER, ANALYTICS, BUDGETS, RECURRING & GOALS
# ==========================================
def _resolve_period_bounds(period_spec: str = "ini") -> Tuple[str, datetime.datetime, datetime.datetime, str, str]:
    import calendar
    now_wib = datetime.datetime.now(LOCAL_TZ)
    spec = (period_spec or "ini").strip().lower()
    if spec in ("ini", "bulan ini", ""):
        yr, mn = now_wib.year, now_wib.month
    elif spec in ("lalu", "bulan lalu"):
        first_this = now_wib.replace(day=1)
        last_prev = first_this - datetime.timedelta(days=1)
        yr, mn = last_prev.year, last_prev.month
    elif re.match(r"^\d{4}-\d{2}$", spec):
        yr, mn = map(int, spec.split("-"))
    else:
        raise ValueError("Format periode tidak valid. Gunakan: ini, lalu, atau YYYY-MM.")

    last_day = calendar.monthrange(yr, mn)[1]
    start_wib = datetime.datetime(yr, mn, 1, 0, 0, 0, tzinfo=LOCAL_TZ)
    end_wib = datetime.datetime(yr, mn, last_day, 23, 59, 59, tzinfo=LOCAL_TZ)
    start_utc_str = start_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    end_utc_str = end_wib.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return f"{yr:04d}-{mn:02d}", start_wib, end_wib, start_utc_str, end_utc_str


async def search_transactions(
    period_spec: Optional[str] = None,
    kind: Optional[str] = None,
    account_id: Optional[int] = None,
    category_id: Optional[int] = None,
    q_text: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []

    if period_spec and period_spec.strip().lower() not in ("all", "*"):
        _, _, _, s_utc, e_utc = _resolve_period_bounds(period_spec)
        clauses.append("t.ts >= ? AND t.ts <= ?")
        params.extend([s_utc, e_utc])
    if kind and kind.strip().lower() in ("income", "expense", "transfer", "reversal", "adjustment"):
        clauses.append("t.kind = ?")
        params.append(kind.strip().lower())
    if account_id:
        clauses.append("(t.account_id = ? OR t.to_account_id = ?)")
        params.extend([int(account_id), int(account_id)])
    if category_id:
        clauses.append("t.category_id = ?")
        params.append(int(category_id))
    if q_text and q_text.strip():
        like = f"%{q_text.strip()}%"
        clauses.append("(COALESCE(t.note, '') LIKE ? OR COALESCE(c.name, '') LIKE ? OR COALESCE(a.name, '') LIKE ?)")
        params.extend([like, like, like])

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    lim = max(1, min(int(limit), 200))
    off = max(0, int(offset))

    conn = await db.get_db()
    try:
        sql = f"""
            SELECT t.*, a.name AS account_name, ta.name AS to_account_name,
                   c.name AS category_name, rev.txn_id AS reversed_by_id
            FROM fin_transactions t
            LEFT JOIN fin_accounts a ON t.account_id = a.account_id
            LEFT JOIN fin_accounts ta ON t.to_account_id = ta.account_id
            LEFT JOIN fin_categories c ON t.category_id = c.category_id
            LEFT JOIN fin_transactions rev ON rev.reverses_txn_id = t.txn_id
            {where_sql}
            ORDER BY t.txn_id DESC
            LIMIT ? OFFSET ?
        """
        params.extend([lim, off])
        async with conn.execute(sql, tuple(params)) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            r["amount_formatted"] = format_idr(int(r["amount_idr"]))
        return rows
    finally:
        await conn.close()


async def upsert_budget(category_id: int, monthly_limit_idr: int, warn_pct: int = 80) -> Dict[str, Any]:
    if not isinstance(monthly_limit_idr, int) or isinstance(monthly_limit_idr, bool) or monthly_limit_idr <= 0:
        raise ValueError("Batas budget bulanan wajib bilangan bulat positif.")
    warn_val = max(10, min(int(warn_pct), 100))
    now_str = db.utc_now_str()
    conn = await db.get_db()
    try:
        async with conn.execute("SELECT category_id, name, kind FROM fin_categories WHERE category_id=?", (int(category_id),)) as cur:
            cat = await cur.fetchone()
        if not cat:
            raise ValueError("Kategori tidak ditemukan.")
        await conn.execute(
            """
            INSERT INTO fin_budgets (category_id, monthly_limit_idr, warn_pct, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(category_id) DO UPDATE SET
                monthly_limit_idr=excluded.monthly_limit_idr,
                warn_pct=excluded.warn_pct,
                updated_at=excluded.updated_at
            """,
            (int(category_id), monthly_limit_idr, warn_val, now_str, now_str),
        )
        await conn.commit()
        async with conn.execute("SELECT * FROM fin_budgets WHERE category_id=?", (int(category_id),)) as cur:
            rec = dict(await cur.fetchone())
    finally:
        await conn.close()
    await db.write_audit_log("owner:web", "fin_budget_saved", str(category_id), {"limit": mask_amount_for_audit(monthly_limit_idr)})
    return rec


async def delete_budget(budget_id: int) -> bool:
    conn = await db.get_db()
    try:
        cur = await conn.execute("DELETE FROM fin_budgets WHERE budget_id=?", (int(budget_id),))
        ok = cur.rowcount > 0
        await conn.commit()
        return ok
    finally:
        await conn.close()


async def list_budgets_with_usage(period_spec: str = "ini") -> List[Dict[str, Any]]:
    period_ym, _, _, s_utc, e_utc = _resolve_period_bounds(period_spec)
    conn = await db.get_db()
    try:
        async with conn.execute("""
            SELECT b.*, c.name AS category_name,
                   COALESCE((
                       SELECT SUM(t.amount_idr)
                       FROM fin_transactions t
                       LEFT JOIN fin_transactions rev ON rev.reverses_txn_id = t.txn_id
                       WHERE t.category_id = b.category_id
                         AND t.kind = 'expense'
                         AND rev.txn_id IS NULL
                         AND t.ts >= ? AND t.ts <= ?
                   ), 0) AS spent_idr
            FROM fin_budgets b
            JOIN fin_categories c ON b.category_id = c.category_id
            WHERE c.archived_at IS NULL
            ORDER BY c.sort_order ASC, c.name ASC
        """, (s_utc, e_utc)) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

    for r in rows:
        lim = int(r["monthly_limit_idr"])
        spent = int(r["spent_idr"] or 0)
        pct = round((spent / lim) * 100, 1) if lim > 0 else 0.0
        rem = lim - spent
        r["period"] = period_ym
        r["used_pct"] = pct
        r["remaining_idr"] = rem
        r["limit_formatted"] = format_idr(lim)
        r["spent_formatted"] = format_idr(spent)
        r["remaining_formatted"] = format_idr(rem)
        r["status"] = "over" if spent > lim else ("warn" if pct >= int(r.get("warn_pct") or 80) else "ok")
    return rows


async def create_recurring_bill(
    title: str,
    kind: str,
    amount_idr: int,
    account_id: int,
    category_id: Optional[int] = None,
    to_account_id: Optional[int] = None,
    day_of_month: int = 1,
    auto_post: bool = True,
    note: str = "",
) -> Dict[str, Any]:
    clean_title = sanitize(title, 80)
    if not clean_title:
        raise ValueError("Judul tagihan berulang tidak boleh kosong.")
    if kind not in ("income", "expense", "transfer"):
        raise ValueError("Jenis recurring tidak valid.")
    if not isinstance(amount_idr, int) or isinstance(amount_idr, bool) or amount_idr <= 0:
        raise ValueError("Nominal wajib integer positif.")
    dom = max(1, min(int(day_of_month), 31))
    now_str = db.utc_now_str()
    conn = await db.get_db()
    try:
        cur = await conn.execute("""
            INSERT INTO fin_recurring (title, kind, amount_idr, account_id, to_account_id, category_id, day_of_month, auto_post, enabled, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """, (clean_title, kind, amount_idr, int(account_id), int(to_account_id) if to_account_id else None, int(category_id) if category_id else None, dom, 1 if auto_post else 0, sanitize(note, 150), now_str))
        rid = cur.lastrowid
        await conn.commit()
        async with conn.execute("SELECT * FROM fin_recurring WHERE rec_id=?", (rid,)) as c2:
            return dict(await c2.fetchone())
    finally:
        await conn.close()


async def list_recurring_bills() -> List[Dict[str, Any]]:
    conn = await db.get_db()
    try:
        async with conn.execute("""
            SELECT r.*, a.name AS account_name, ta.name AS to_account_name, c.name AS category_name
            FROM fin_recurring r
            LEFT JOIN fin_accounts a ON r.account_id = a.account_id
            LEFT JOIN fin_accounts ta ON r.to_account_id = ta.account_id
            LEFT JOIN fin_categories c ON r.category_id = c.category_id
            ORDER BY r.enabled DESC, r.day_of_month ASC, r.rec_id DESC
        """) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            r["amount_formatted"] = format_idr(int(r["amount_idr"]))
        return rows
    finally:
        await conn.close()


async def toggle_recurring_bill(rec_id: int) -> Optional[Dict[str, Any]]:
    conn = await db.get_db()
    try:
        await conn.execute("UPDATE fin_recurring SET enabled = CASE WHEN enabled=1 THEN 0 ELSE 1 END WHERE rec_id=?", (int(rec_id),))
        await conn.commit()
        async with conn.execute("SELECT * FROM fin_recurring WHERE rec_id=?", (int(rec_id),)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None
    finally:
        await conn.close()


async def delete_recurring_bill(rec_id: int) -> bool:
    conn = await db.get_db()
    try:
        cur = await conn.execute("DELETE FROM fin_recurring WHERE rec_id=?", (int(rec_id),))
        ok = cur.rowcount > 0
        await conn.commit()
        return ok
    finally:
        await conn.close()


async def run_due_recurring_bills(now_utc: Optional[datetime.datetime] = None) -> List[Dict[str, Any]]:
    """Processes due monthly recurring bills/income idempotently."""
    import calendar
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    now_wib = now_utc.astimezone(LOCAL_TZ)
    ym = now_wib.strftime("%Y-%m")
    last_dom = calendar.monthrange(now_wib.year, now_wib.month)[1]

    conn = await db.get_db()
    try:
        async with conn.execute("SELECT * FROM fin_recurring WHERE enabled=1 AND last_run_ym != ?", (ym,)) as cur:
            due_rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

    processed: List[Dict[str, Any]] = []
    for rec in due_rows:
        eff_dom = min(int(rec["day_of_month"]), last_dom)
        if now_wib.day < eff_dom:
            continue
        rid = int(rec["rec_id"])
        if rec.get("auto_post"):
            try:
                txn, created = await record_transaction(
                    kind=rec["kind"],
                    amount_idr=int(rec["amount_idr"]),
                    account_id=int(rec["account_id"]),
                    to_account_id=int(rec["to_account_id"]) if rec.get("to_account_id") else None,
                    category_id=int(rec["category_id"]) if rec.get("category_id") else None,
                    note=f"[Auto Recurring] {rec['title']}" + (f" — {rec['note']}" if rec.get("note") else ""),
                    source="recurring",
                    source_ref=f"rec_{rid}_{ym}",
                )
                processed.append({"rec": rec, "auto_posted": created, "txn": txn})
            except Exception as e:
                print(f"[FINANCE RECURRING WARN] rec_id={rid} gagal diposting: {e}")
        else:
            processed.append({"rec": rec, "auto_posted": False, "txn": None})

        conn2 = await db.get_db()
        try:
            await conn2.execute("UPDATE fin_recurring SET last_run_ym=? WHERE rec_id=?", (ym, rid))
            await conn2.commit()
        finally:
            await conn2.close()
    return processed


async def create_savings_goal(name: str, target_idr: int, current_idr: int = 0, account_id: Optional[int] = None, deadline: str = "") -> Dict[str, Any]:
    clean_name = sanitize(name, 80)
    if not clean_name:
        raise ValueError("Nama target tabungan wajib diisi.")
    if not isinstance(target_idr, int) or target_idr <= 0:
        raise ValueError("Target tabungan wajib integer positif.")
    cur_val = max(0, int(current_idr))
    status = "completed" if cur_val >= target_idr else "active"
    now_str = db.utc_now_str()
    conn = await db.get_db()
    try:
        cur = await conn.execute("""
            INSERT INTO fin_goals (name, target_idr, current_idr, account_id, deadline, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                target_idr=excluded.target_idr,
                current_idr=excluded.current_idr,
                account_id=excluded.account_id,
                deadline=excluded.deadline,
                status=excluded.status
        """, (clean_name, target_idr, cur_val, int(account_id) if account_id else None, sanitize(deadline, 30), status, now_str))
        await conn.commit()
        async with conn.execute("SELECT * FROM fin_goals WHERE name=?", (clean_name,)) as c2:
            return dict(await c2.fetchone())
    finally:
        await conn.close()


async def list_savings_goals() -> List[Dict[str, Any]]:
    conn = await db.get_db()
    try:
        async with conn.execute("""
            SELECT g.*, a.name AS account_name
            FROM fin_goals g
            LEFT JOIN fin_accounts a ON g.account_id = a.account_id
            ORDER BY CASE g.status WHEN 'active' THEN 0 ELSE 1 END, g.goal_id DESC
        """) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            tgt = int(r["target_idr"])
            cur_v = int(r["current_idr"])
            r["progress_pct"] = min(100.0, round((cur_v / tgt) * 100, 1)) if tgt > 0 else 0.0
            r["target_formatted"] = format_idr(tgt)
            r["current_formatted"] = format_idr(cur_v)
            r["remaining_formatted"] = format_idr(max(0, tgt - cur_v))
        return rows
    finally:
        await conn.close()


async def contribute_savings_goal(goal_id: int, delta_idr: int) -> Dict[str, Any]:
    if not isinstance(delta_idr, int) or delta_idr <= 0:
        raise ValueError("Nominal setoran target tabungan wajib integer positif.")
    conn = await db.get_db()
    try:
        async with conn.execute("SELECT * FROM fin_goals WHERE goal_id=?", (int(goal_id),)) as cur:
            row = await cur.fetchone()
        if not row:
            raise ValueError("Target tabungan tidak ditemukan.")
        new_val = int(row["current_idr"]) + delta_idr
        new_status = "completed" if new_val >= int(row["target_idr"]) else "active"
        await conn.execute("UPDATE fin_goals SET current_idr=?, status=? WHERE goal_id=?", (new_val, new_status, int(goal_id)))
        await conn.commit()
        async with conn.execute("SELECT * FROM fin_goals WHERE goal_id=?", (int(goal_id),)) as c2:
            return dict(await c2.fetchone())
    finally:
        await conn.close()


async def delete_savings_goal(goal_id: int) -> bool:
    conn = await db.get_db()
    try:
        cur = await conn.execute("DELETE FROM fin_goals WHERE goal_id=?", (int(goal_id),))
        ok = cur.rowcount > 0
        await conn.commit()
        return ok
    finally:
        await conn.close()


async def compute_pro_analytics(period_spec: str = "ini") -> Dict[str, Any]:
    import calendar
    period_ym, start_wib, end_wib, s_utc, e_utc = _resolve_period_bounds(period_spec)
    yr, mn = map(int, period_ym.split("-"))

    # Previous month for MoM delta
    prev_dt = start_wib - datetime.timedelta(days=1)
    prev_rep = await compute_monthly_report(f"{prev_dt.year:04d}-{prev_dt.month:02d}")
    cur_rep = await compute_monthly_report(period_ym)

    inc = int(cur_rep["total_income_idr"])
    exp = int(cur_rep["total_expense_idr"])
    net = int(cur_rep["net_idr"])
    savings_rate = round(((inc - exp) / inc) * 100, 1) if inc > 0 else 0.0

    prev_exp = int(prev_rep["total_expense_idr"])
    mom_exp_delta_pct = round(((exp - prev_exp) / prev_exp) * 100, 1) if prev_exp > 0 else (100.0 if exp > 0 else 0.0)

    # Burn rate & month-end projection
    now_wib = datetime.datetime.now(LOCAL_TZ)
    days_in_month = calendar.monthrange(yr, mn)[1]
    if yr == now_wib.year and mn == now_wib.month:
        elapsed_days = max(1, now_wib.day)
    else:
        elapsed_days = days_in_month
    daily_avg_exp = round(exp / elapsed_days)
    projected_exp = daily_avg_exp * days_in_month

    # Full expense breakdown by category
    conn = await db.get_db()
    try:
        async with conn.execute("""
            SELECT COALESCE(c.name, 'Lainnya') AS name, SUM(t.amount_idr) AS total_idr
            FROM fin_transactions t
            LEFT JOIN fin_categories c ON t.category_id = c.category_id
            LEFT JOIN fin_transactions rev ON rev.reverses_txn_id = t.txn_id
            WHERE t.ts >= ? AND t.ts <= ? AND t.kind = 'expense' AND rev.txn_id IS NULL
            GROUP BY COALESCE(c.name, 'Lainnya')
            ORDER BY total_idr DESC
        """, (s_utc, e_utc)) as cur:
            cat_rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

    cat_breakdown = []
    for cr in cat_rows:
        amt = int(cr["total_idr"] or 0)
        share = round((amt / exp) * 100, 1) if exp > 0 else 0.0
        cat_breakdown.append({
            "name": cr["name"],
            "amount_idr": amt,
            "formatted": format_idr(amt),
            "share_pct": share,
        })

    # 6-month trend ending at selected period
    trend_6m = []
    cur_y, cur_m = yr, mn
    ym_list = []
    for _ in range(6):
        ym_list.append(f"{cur_y:04d}-{cur_m:02d}")
        cur_m -= 1
        if cur_m == 0:
            cur_m = 12
            cur_y -= 1
    for ym_item in reversed(ym_list):
        m_rep = await compute_monthly_report(ym_item)
        trend_6m.append({
            "period": ym_item,
            "income_idr": m_rep["total_income_idr"],
            "expense_idr": m_rep["total_expense_idr"],
            "net_idr": m_rep["net_idr"],
            "income_formatted": format_idr(m_rep["total_income_idr"]),
            "expense_formatted": format_idr(m_rep["total_expense_idr"]),
        })

    budgets = await list_budgets_with_usage(period_ym)
    accounts, _ = await compute_account_balances(include_archived=False)
    low_bal_alerts = [
        {"name": a["name"], "balance_formatted": format_idr(int(a["balance_idr"])), "warn_formatted": format_idr(int(a["low_balance_warn_idr"]))}
        for a in accounts
        if a.get("low_balance_warn_idr") and int(a["balance_idr"]) <= int(a["low_balance_warn_idr"])
    ]
    budget_alerts = [b for b in budgets if b["status"] in ("warn", "over")]

    return {
        "period": period_ym,
        "savings_rate_pct": savings_rate,
        "mom_expense_delta_pct": mom_exp_delta_pct,
        "prev_expense_formatted": format_idr(prev_exp),
        "daily_avg_expense_idr": daily_avg_exp,
        "daily_avg_expense_formatted": format_idr(daily_avg_exp),
        "projected_expense_idr": projected_exp,
        "projected_expense_formatted": format_idr(projected_exp),
        "category_breakdown": cat_breakdown,
        "trend_6m": trend_6m,
        "budgets": budgets,
        "budget_alerts": budget_alerts,
        "low_balance_alerts": low_bal_alerts,
        "recurring_bills": await list_recurring_bills(),
        "goals": await list_savings_goals(),
    }
