import re
import json
import calendar
import datetime
from zoneinfo import ZoneInfo
from typing import List, Optional, Tuple, Dict, Any
from pydantic import BaseModel, Field, model_validator

from core.config import BOT_TIMEZONE, LOCAL_TZ, PREFIX, TZ_LABEL
from core.security import sanitize

WEEKDAY_MAP = {
    "senin": 0, "selasa": 1, "rabu": 2, "kamis": 3,
    "jumat": 4, "jum'at": 4, "sabtu": 5, "minggu": 6, "ahad": 6
}
WEEKDAY_NAMES_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]

MONTH_MAP = {
    "januari": 1, "jan": 1, "februari": 2, "feb": 2, "maret": 3, "mar": 3,
    "april": 4, "apr": 4, "mei": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
    "agustus": 8, "agu": 8, "ags": 8, "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "november": 11, "nov": 11, "desember": 12, "des": 12
}
MONTH_NAMES_ID = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember"
]

# ==========================================
# 1. SKEMA ATURAN JADWAL (PRD 3.2 & FR-S5)
# ==========================================
class ScheduleRule(BaseModel):
    model_config = {"extra": "forbid"}

    kind: str = Field(default="reminder", pattern=r"^(reminder|agenda|nag)$")
    title: str = Field(..., min_length=1, max_length=200)
    freq: str = Field(default="once", pattern=r"^(once|daily|weekly|monthly|yearly)$")
    interval: int = Field(default=1, ge=1, le=365)
    by_weekday: Optional[List[int]] = None
    by_monthday: Optional[List[int]] = None
    start_time: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    end_time: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    lead_minutes: Optional[int] = Field(default=None, ge=0, le=1440)
    until: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    count: Optional[int] = Field(default=None, ge=1, le=1000)
    tz: str = Field(default="Asia/Jakarta")
    nag_interval_min: int = Field(default=10, ge=1, le=240)
    nag_max: int = Field(default=6, ge=1, le=30)
    anchor_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    notes_warning: Optional[str] = None

    @model_validator(mode="after")
    def validate_consistency(self) -> "ScheduleRule":
        self.title = sanitize(self.title.strip(), 200)
        if not self.title:
            raise ValueError("Isi pesan pengingat/jadwal tidak boleh kosong.")

        try:
            ZoneInfo(self.tz)
        except Exception:
            raise ValueError(f"Zona waktu '{self.tz}' tidak valid.")

        if self.end_time is not None:
            if self.kind != "agenda":
                self.kind = "agenda"
            if self.end_time <= self.start_time:
                raise ValueError(f"Jam selesai ({self.end_time}) harus lebih besar dari jam mulai ({self.start_time}).")

        if self.by_weekday is not None:
            clean_wd = sorted(list(set(self.by_weekday)))
            if any(d < 0 or d > 6 for d in clean_wd):
                raise ValueError("Hari dalam minggu harus bernilai 0 (Senin) s.d. 6 (Minggu).")
            self.by_weekday = clean_wd

        if self.by_monthday is not None:
            clean_md = sorted(list(set(self.by_monthday)))
            for m in clean_md:
                if m != -1 and (m < 1 or m > 31):
                    raise ValueError("Tanggal bulanan harus bernilai 1..31 atau -1 (akhir bulan).")
            self.by_monthday = clean_md

        if self.until and self.anchor_date:
            if self.until < self.anchor_date:
                raise ValueError(f"Batas akhir ({self.until}) tidak boleh sebelum tanggal mulai ({self.anchor_date}).")
            d_start = datetime.date.fromisoformat(self.anchor_date)
            d_until = datetime.date.fromisoformat(self.until)
            if (d_until - d_start).days > 366 * 5:
                raise ValueError("Horizon jadwal melampaui batas maksimum 5 tahun (FR-S5).")

        return self


_CRON_DOW_NAMES = {
    "sun": 0, "min": 0, "minggu": 0, "ahad": 0,
    "mon": 1, "sen": 1, "senin": 1,
    "tue": 2, "sel": 2, "selasa": 2,
    "wed": 3, "rab": 3, "rabu": 3,
    "thu": 4, "kam": 4, "kamis": 4,
    "fri": 5, "jum": 5, "jumat": 5,
    "sat": 6, "sab": 6, "sabtu": 6,
}


def _pad_hhmm(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    m = re.match(r"^\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*$", str(raw))
    if not m:
        return str(raw)
    return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"


def _parse_cron_to_rule_fields(expr: str) -> Dict[str, Any]:
    """Converts a standard 5-field POSIX cron string (e.g. '50 4 * * 1-5') to ScheduleRule fields."""
    parts = str(expr or "").strip().split()
    if len(parts) != 5:
        raise ValueError("Format cron_expr harus 5 kolom (menit jam tanggal bulan hari).")
    min_f, hour_f, dom_f, mon_f, dow_f = parts
    if not (min_f.isdigit() and hour_f.isdigit()):
        raise ValueError(
            "cron_expr dengan wildcard/interval di menit/jam tidak didukung langsung; "
            "gunakan field ScheduleRule eksplisit: start_time ('HH:MM'), freq ('daily'|'weekly'|'monthly'|'once'), by_weekday ([0..6])."
        )
    mm, hh = int(min_f), int(hour_f)
    if mm < 0 or mm > 59 or hh < 0 or hh > 23:
        raise ValueError(f"Jam/menit cron tidak valid: {hour_f}:{min_f}")

    out: Dict[str, Any] = {"start_time": f"{hh:02d}:{mm:02d}"}
    if dow_f != "*":
        weekdays: List[int] = []
        for tok in dow_f.split(","):
            t = tok.strip().lower()
            if "-" in t:
                a_s, b_s = [p.strip() for p in t.split("-", 1)]
                a = _CRON_DOW_NAMES.get(a_s, int(a_s) if a_s.isdigit() else -1)
                b = _CRON_DOW_NAMES.get(b_s, int(b_s) if b_s.isdigit() else -1)
                if a < 0 or a > 7 or b < 0 or b > 7 or a > b:
                    raise ValueError(f"Rentang hari cron tidak valid: {tok}")
                for d in range(a, b + 1):
                    weekdays.append((d - 1) % 7)
            else:
                d = _CRON_DOW_NAMES.get(t, int(t) if t.isdigit() else -1)
                if d < 0 or d > 7:
                    raise ValueError(f"Hari cron tidak valid: {tok}")
                weekdays.append((d - 1) % 7)
        out["freq"] = "weekly"
        out["by_weekday"] = sorted(set(weekdays))
    elif dom_f != "*":
        mdays = [int(x.strip()) for x in dom_f.split(",") if x.strip().lstrip("-").isdigit()]
        if not mdays:
            raise ValueError(f"Tanggal bulanan cron tidak valid: {dom_f}")
        out["freq"] = "monthly"
        out["by_monthday"] = mdays
    elif mon_f == "*":
        out["freq"] = "daily"
    else:
        raise ValueError("Cron per-bulan tertentu belum didukung; gunakan ScheduleRule ('monthly'/'yearly' + anchor_date).")
    return out


def coerce_schedule_rule_dict(raw: Any) -> ScheduleRule:
    """Validates and normalizes raw dict/JSON from tool calls (including LLM aliases & 5-field cron) into a ScheduleRule."""
    data = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(data, dict):
        raise ValueError("Objek aturan jadwal harus berupa JSON object / dict.")

    d = dict(data)
    if not d.get("title"):
        for k in ("message", "payload", "name", "label", "summary"):
            val = d.get(k)
            if isinstance(val, str) and val.strip():
                d["title"] = val.strip()
                break

    if not d.get("kind"):
        for k in ("mode", "target"):
            val = str(d.get(k) or "").strip().lower()
            if val in ("reminder", "agenda", "nag"):
                d["kind"] = val
                break

    if not d.get("tz") and isinstance(d.get("timezone"), str) and d["timezone"].strip():
        d["tz"] = d["timezone"].strip()

    if not d.get("start_time"):
        for k in ("time", "at"):
            if d.get(k) is not None:
                d["start_time"] = _pad_hhmm(d[k])
                break
    else:
        d["start_time"] = _pad_hhmm(d["start_time"])

    if d.get("end_time") is not None:
        d["end_time"] = _pad_hhmm(d["end_time"])

    if not d.get("by_weekday") and (d.get("days") is not None or d.get("weekdays") is not None):
        raw_days = d.get("days") if d.get("days") is not None else d.get("weekdays")
        if isinstance(raw_days, list):
            parsed_days: List[int] = []
            for item in raw_days:
                if isinstance(item, int) and 0 <= item <= 6:
                    parsed_days.append(item)
                elif isinstance(item, str) and item.strip().lower() in WEEKDAY_MAP:
                    parsed_days.append(WEEKDAY_MAP[item.strip().lower()])
            if parsed_days:
                d["by_weekday"] = parsed_days

    cron_raw = d.get("cron_expr") or d.get("cron")
    if isinstance(cron_raw, str) and cron_raw.strip():
        cron_fields = _parse_cron_to_rule_fields(cron_raw)
        for ck, cv in cron_fields.items():
            d.setdefault(ck, cv)

    alias_wrapper_keys = {
        "cron_expr", "cron", "target", "mode", "payload", "message",
        "name", "label", "summary", "description", "enabled", "active",
        "is_active", "timezone", "time", "at", "days", "weekdays",
    }
    cleaned = {k: v for k, v in d.items() if k not in alias_wrapper_keys}
    return ScheduleRule.model_validate(cleaned)


# ==========================================
# 2. MESIN REKURENSI & PERHITUNGAN KEMUNCULAN (FR-S7, FR-S8)
# ==========================================
def _clamp_monthday(year: int, month: int, day_spec: int) -> int:
    last_day = calendar.monthrange(year, month)[1]
    if day_spec == -1 or day_spec > last_day:
        return last_day
    return day_spec

def compute_next_occurrences(
    rule: ScheduleRule,
    after_utc: datetime.datetime,
    limit: int = 5,
    include_equal: bool = False
) -> List[datetime.datetime]:
    """
    Calculates the next `limit` occurrence timestamps in UTC.
    Evaluates calendar arithmetic strictly in rule.tz (FR-S7) and clamps day 29-31 to month-end (FR-S8).
    """
    tz_obj = ZoneInfo(rule.tz)
    if after_utc.tzinfo is None:
        after_utc = after_utc.replace(tzinfo=datetime.timezone.utc)
    ref_local = after_utc.astimezone(tz_obj)

    hh, mm = map(int, rule.start_time.split(":"))
    anchor_local_date = (
        datetime.date.fromisoformat(rule.anchor_date)
        if rule.anchor_date else ref_local.date()
    )
    max_horizon_date = anchor_local_date + datetime.timedelta(days=365 * 5 + 2)
    until_date = datetime.date.fromisoformat(rule.until) if rule.until else max_horizon_date
    hard_end_date = min(until_date, max_horizon_date)

    results: List[datetime.datetime] = []
    max_count = rule.count or 100000

    # 1. ONCE
    if rule.freq == "once":
        cand_local = datetime.datetime(
            anchor_local_date.year, anchor_local_date.month, anchor_local_date.day,
            hh, mm, 0, tzinfo=tz_obj
        )
        if (cand_local >= ref_local if include_equal else cand_local > ref_local) and anchor_local_date <= hard_end_date:
            results.append(cand_local.astimezone(datetime.timezone.utc))
        return results[:limit]

    # 2. DAILY
    if rule.freq == "daily":
        cur_date = anchor_local_date
        generated_total = 0
        while cur_date <= hard_end_date and len(results) < limit and generated_total < max_count:
            cand_local = datetime.datetime(cur_date.year, cur_date.month, cur_date.day, hh, mm, 0, tzinfo=tz_obj)
            generated_total += 1
            if cand_local >= ref_local if include_equal else cand_local > ref_local:
                results.append(cand_local.astimezone(datetime.timezone.utc))
            cur_date += datetime.timedelta(days=rule.interval)
        return results

    # 3. WEEKLY
    if rule.freq == "weekly":
        weekdays = rule.by_weekday if rule.by_weekday else [anchor_local_date.weekday()]
        # Align week start (Monday) of anchor_local_date
        anchor_monday = anchor_local_date - datetime.timedelta(days=anchor_local_date.weekday())
        cur_monday = anchor_monday
        generated_total = 0
        while cur_monday <= hard_end_date and len(results) < limit and generated_total < max_count:
            for wd in weekdays:
                cand_date = cur_monday + datetime.timedelta(days=wd)
                if cand_date < anchor_local_date or cand_date > hard_end_date:
                    continue
                cand_local = datetime.datetime(cand_date.year, cand_date.month, cand_date.day, hh, mm, 0, tzinfo=tz_obj)
                generated_total += 1
                if cand_local >= ref_local if include_equal else cand_local > ref_local:
                    results.append(cand_local.astimezone(datetime.timezone.utc))
                if len(results) >= limit or generated_total >= max_count:
                    break
            cur_monday += datetime.timedelta(days=7 * rule.interval)
        return results

    # 4. MONTHLY
    if rule.freq == "monthly":
        monthdays = rule.by_monthday if rule.by_monthday else [anchor_local_date.day]
        y, m = anchor_local_date.year, anchor_local_date.month
        generated_total = 0
        while len(results) < limit and generated_total < max_count:
            first_of_month = datetime.date(y, m, 1)
            if first_of_month > hard_end_date:
                break
            # Compute unique clamped days in this month in ascending order
            clamped_days = sorted(list(set(_clamp_monthday(y, m, d) for d in monthdays)))
            for d_actual in clamped_days:
                cand_date = datetime.date(y, m, d_actual)
                if cand_date < anchor_local_date or cand_date > hard_end_date:
                    continue
                cand_local = datetime.datetime(y, m, d_actual, hh, mm, 0, tzinfo=tz_obj)
                generated_total += 1
                if cand_local >= ref_local if include_equal else cand_local > ref_local:
                    results.append(cand_local.astimezone(datetime.timezone.utc))
                if len(results) >= limit or generated_total >= max_count:
                    break
            # Advance by rule.interval months
            total_m = (y * 12 + (m - 1)) + rule.interval
            y, m = total_m // 12, (total_m % 12) + 1
        return results

    # 5. YEARLY
    if rule.freq == "yearly":
        y = anchor_local_date.year
        m = anchor_local_date.month
        d_spec = (rule.by_monthday[0] if rule.by_monthday else anchor_local_date.day)
        generated_total = 0
        while len(results) < limit and generated_total < max_count:
            d_actual = _clamp_monthday(y, m, d_spec)
            cand_date = datetime.date(y, m, d_actual)
            if cand_date > hard_end_date:
                break
            if cand_date >= anchor_local_date:
                cand_local = datetime.datetime(y, m, d_actual, hh, mm, 0, tzinfo=tz_obj)
                generated_total += 1
                if cand_local >= ref_local if include_equal else cand_local > ref_local:
                    results.append(cand_local.astimezone(datetime.timezone.utc))
            y += rule.interval
        return results

    return results


# ==========================================
# 3. RENDERER RINGKASAN & KARTU KONFIRMASI KODE (FR-S6)
# ==========================================
def format_rule_summary_id(rule: ScheduleRule) -> str:
    kind_label = {"reminder": "Pengingat", "agenda": "Agenda Berdurasi", "nag": "Pengingat Nag (Ulang s.d. Selesai)"}[rule.kind]
    time_part = f"pukul {rule.start_time}–{rule.end_time}" if rule.end_time else f"pukul {rule.start_time}"

    if rule.freq == "once":
        freq_str = f"Sekali jalan pada {rule.anchor_date or 'hari ini'}"
    elif rule.freq == "daily":
        freq_str = "Setiap hari" if rule.interval == 1 else f"Setiap {rule.interval} hari sekali"
    elif rule.freq == "weekly":
        days_str = ", ".join(WEEKDAY_NAMES_ID[d] for d in (rule.by_weekday or [0]))
        if rule.by_weekday == [0, 1, 2, 3, 4] and rule.interval == 1:
            freq_str = "Setiap hari kerja (Senin–Jumat)"
        else:
            freq_str = f"Mingguan setiap {days_str}" if rule.interval == 1 else f"Setiap {rule.interval} minggu sekali pada hari {days_str}"
    elif rule.freq == "monthly":
        mds = rule.by_monthday or [1]
        md_labels = ["akhir bulan" if d == -1 else f"tanggal {d}" for d in mds]
        freq_str = f"Bulanan setiap {', '.join(md_labels)}" if rule.interval == 1 else f"Setiap {rule.interval} bulan sekali ({', '.join(md_labels)})"
    elif rule.freq == "yearly":
        freq_str = "Tahunan" if rule.interval == 1 else f"Setiap {rule.interval} tahun sekali"
    else:
        freq_str = rule.freq

    extras = []
    if rule.kind == "nag":
        extras.append(f"diulang tiap {rule.nag_interval_min} menit (maks {rule.nag_max}x) sampai dikonfirmasi")
    if rule.lead_minutes:
        extras.append(f"pengingat awal {rule.lead_minutes} menit sebelumnya")
    if rule.until:
        extras.append(f"sampai {rule.until}")
    if rule.count:
        extras.append(f"sebanyak {rule.count} kali")
    if rule.notes_warning:
        extras.append(f"⚠️ Catatan: {rule.notes_warning}")

    extra_str = (" | " + "; ".join(extras)) if extras else ""
    return f"[{kind_label}] '{rule.title}' — {freq_str} {time_part} ({rule.tz}){extra_str}"

def build_confirmation_preview(rule: ScheduleRule, now_utc: Optional[datetime.datetime] = None) -> str:
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    tz_obj = ZoneInfo(rule.tz)
    summary = format_rule_summary_id(rule)
    next_3 = compute_next_occurrences(rule, now_utc, limit=3)
    occ_lines = [
        f"  {idx+1}. {dt.astimezone(tz_obj).strftime('%A, %d %b %Y %H:%M')} ({rule.tz})"
        for idx, dt in enumerate(next_3)
    ]
    occ_block = "\n".join(occ_lines) if occ_lines else "  (Tidak ada kemunculan mendatang dalam rentang aturan)"
    return f"📋 **Ringkasan Aturan Jadwal:**\n{summary}\n\n🗓️ **3 Kemunculan Berikutnya:**\n{occ_block}"


# ==========================================
# 4. PARSER DETERMINISTIK BAHASA INDONESIA (FR-S3 & 3.6)
# ==========================================
def parse_schedule_deterministic(
    raw_text: str,
    now_utc: Optional[datetime.datetime] = None,
    default_remind_time: str = "08:00"
) -> Tuple[Optional[ScheduleRule], bool, Optional[str]]:
    """
    Returns (ScheduleRule | None, requires_confirmation: bool, error_reason: str | None).
    Handles all PRD 3.6 Indonesian acceptance cases deterministically without LLM.
    """
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    now_wib = now_utc.astimezone(LOCAL_TZ)

    text = raw_text.strip()
    if not text:
        return None, False, "Teks perintah jadwal kosong."

    # Strip leading polite prefixes like "tolong", "ingatkan", "ingetin", "jadwalin"
    work = re.sub(r"^(?:tolong\s+)?(?:ingatkan|ingetin|jadwalkan|jadwalin|buat\s+jadwal)(?:\s+aku|\s+saya)?\s+", "", text, flags=re.I).strip()

    # 1. Check simple one-off relative time first: e.g. "30m ambil paket" or "30 menit lagi ambil paket" or "2 jam lagi rapat"
    rel_m = re.match(
        r"^(\d+)\s*(s|detik|m|menit|j|jam|h|hour)s?(?:\s+lagi)?\s+(?:untuk\s+|buat\s+)?(.+)$",
        work, re.I
    )
    if rel_m and not re.search(r"\b(setiap|tiap|sampai\s+aku\s+balas)\b", work, re.I):
        amount = int(rel_m.group(1))
        unit = rel_m.group(2).lower()
        msg = rel_m.group(3).strip()
        if unit in ("s", "detik"):
            target_wib = now_wib + datetime.timedelta(seconds=amount)
        elif unit in ("m", "menit"):
            target_wib = now_wib + datetime.timedelta(minutes=amount)
        else:
            target_wib = now_wib + datetime.timedelta(hours=amount)

        rule = ScheduleRule(
            kind="reminder",
            title=msg,
            freq="once",
            interval=1,
            start_time=target_wib.strftime("%H:%M"),
            anchor_date=target_wib.strftime("%Y-%m-%d"),
            tz="Asia/Jakarta"
        )
        return rule, False, None

    # 2. Check legacy one-off "besok HH:MM pesan" or "HH:MM pesan"
    legacy_besok = re.match(r"^(besok|lusa)\s+(?:jam\s+|pukul\s+)?(\d{1,2})[:.](\d{2})\s+(?:untuk\s+|buat\s+)?(.+)$", work, re.I)
    if legacy_besok and not re.search(r"\b(setiap|tiap|sampai\s+aku\s+balas)\b", work, re.I):
        days_add = 1 if legacy_besok.group(1).lower() == "besok" else 2
        hh, mm = int(legacy_besok.group(2)), int(legacy_besok.group(3))
        msg = legacy_besok.group(4).strip()
        t_date = now_wib.date() + datetime.timedelta(days=days_add)
        rule = ScheduleRule(
            kind="reminder",
            title=msg,
            freq="once",
            interval=1,
            start_time=f"{hh:02d}:{mm:02d}",
            anchor_date=t_date.isoformat(),
            tz="Asia/Jakarta"
        )
        return rule, False, None

    legacy_abs = re.match(r"^(?:jam\s+|pukul\s+)?(\d{1,2})[:.](\d{2})\s+(?:untuk\s+|buat\s+)?(.+)$", work, re.I)
    if legacy_abs and not re.search(r"\b(setiap|tiap|sampai\s+aku\s+balas)\b", work, re.I):
        hh, mm = int(legacy_abs.group(1)), int(legacy_abs.group(2))
        msg = legacy_abs.group(3).strip()
        target_dt = now_wib.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if target_dt <= now_wib:
            target_dt += datetime.timedelta(days=1)
        rule = ScheduleRule(
            kind="reminder",
            title=msg,
            freq="once",
            interval=1,
            start_time=f"{hh:02d}:{mm:02d}",
            anchor_date=target_dt.date().isoformat(),
            tz="Asia/Jakarta"
        )
        return rule, False, None

    # 3. Complex / Recurring Indonesian Schedule Grammar Parser
    rem = work
    warnings: List[str] = []
    kind = "reminder"
    freq: Optional[str] = None
    interval = 1
    by_weekday: Optional[List[int]] = None
    by_monthday: Optional[List[int]] = None
    start_time = default_remind_time
    end_time: Optional[str] = None
    until_str: Optional[str] = None
    count_val: Optional[int] = None
    anchor_date = now_wib.date()

    # Detect conditional 'jika' / 'kalau' ambiguity
    if re.search(r"\b(jika|kalau|bila)\b", rem, re.I):
        warnings.append("Kata 'jika/kalau' ditafsirkan sebagai jadwal/agenda berdurasi tetap")
        rem = re.sub(r"\b(jika|kalau|bila)\b", " ", rem, flags=re.I)

    # Detect Nag keyword ("sampai aku balas" / "sampai dikonfirmasi" / "sampai selesai")
    if re.search(r"\bsampai\s+(?:aku\s+|saya\s+)?(?:balas|konfirmasi|selesai|jawab)\b", rem, re.I):
        kind = "nag"
        rem = re.sub(r"\bsampai\s+(?:aku\s+|saya\s+)?(?:balas|konfirmasi|selesai|jawab)\b", " ", rem, flags=re.I)

    # Detect Until ("sampai desember 2026" or "sampai 2026-12-31" or "sampai 31 desember 2026")
    m_until_iso = re.search(r"\bsampai\s+(\d{4})-(\d{2})-(\d{2})\b", rem, re.I)
    if m_until_iso:
        until_str = f"{m_until_iso.group(1)}-{m_until_iso.group(2)}-{m_until_iso.group(3)}"
        rem = rem[:m_until_iso.start()] + " " + rem[m_until_iso.end():]
    else:
        m_until_month = re.search(
            r"\bsampai\s+(?:(\d{1,2})\s+)?(" + "|".join(MONTH_MAP.keys()) + r")\s+(\d{4})\b",
            rem, re.I
        )
        if m_until_month:
            u_day = int(m_until_month.group(1)) if m_until_month.group(1) else None
            u_mon = MONTH_MAP[m_until_month.group(2).lower()]
            u_yr = int(m_until_month.group(3))
            last_d = calendar.monthrange(u_yr, u_mon)[1]
            until_str = datetime.date(u_yr, u_mon, min(u_day, last_d) if u_day else last_d).isoformat()
            rem = rem[:m_until_month.start()] + " " + rem[m_until_month.end():]

    # Detect Count ("sebanyak 5 kali" / "5 kali")
    m_cnt = re.search(r"\b(?:sebanyak\s+)?(\d+)\s+kali\b", rem, re.I)
    if m_cnt and not re.search(r"\bminggu\s+sekali\b", rem, re.I):
        count_val = int(m_cnt.group(1))
        rem = rem[:m_cnt.start()] + " " + rem[m_cnt.end():]

    # Detect Time Range (Agenda): "jam 8-12", "pukul 08:00-12:00", "jam 08.00 sampai 12.00"
    m_range = re.search(
        r"\b(?:jam|pukul)\s*(\d{1,2})(?:[:.](\d{2}))?\s*(?:-|–|s/d|sampai)\s*(\d{1,2})(?:[:.](\d{2}))?(?:\s*(pagi|siang|sore|malam))?\b",
        rem, re.I
    )
    if m_range:
        h1, m1 = int(m_range.group(1)), int(m_range.group(2) or 0)
        h2, m2 = int(m_range.group(3)), int(m_range.group(4) or 0)
        mer = (m_range.group(5) or "").lower()
        if mer in ("sore", "malam") and h1 < 12:
            h1 += 12
        if mer in ("sore", "malam") and h2 < 12:
            h2 += 12
        start_time = f"{h1:02d}:{m1:02d}"
        end_time = f"{h2:02d}:{m2:02d}"
        kind = "agenda"
        rem = rem[:m_range.start()] + " " + rem[m_range.end():]
    else:
        # Detect Single Time: "jam 7 pagi", "jam 22.00", "pukul 08:30"
        m_time = re.search(
            r"\b(?:jam|pukul)\s*(\d{1,2})(?:[:.](\d{2}))?(?:\s*(pagi|siang|sore|malam))?\b",
            rem, re.I
        )
        if m_time:
            hh = int(m_time.group(1))
            mm = int(m_time.group(2) or 0)
            mer = (m_time.group(3) or "").lower()
            if mer == "pagi" and hh == 12:
                hh = 0
            elif mer in ("siang", "sore", "malam") and hh < 12:
                if mer != "siang" or hh < 10:
                    hh += 12
            start_time = f"{hh:02d}:{mm:02d}"
            rem = rem[:m_time.start()] + " " + rem[m_time.end():]
        else:
            warnings.append(f"Jam tidak disebutkan, menggunakan jam default {default_remind_time} {TZ_LABEL}")

    # Detect Frequency & Day Patterns
    # Pattern A: "tiap/setiap N minggu (sekali)"
    m_n_week = re.search(r"\b(?:setiap|tiap)\s+(\d+)\s+minggu(?:\s+sekali)?\b", rem, re.I)
    if m_n_week:
        freq = "weekly"
        interval = int(m_n_week.group(1))
        rem = rem[:m_n_week.start()] + " " + rem[m_n_week.end():]

    # Pattern B: "tiap/setiap hari kerja"
    m_workday = re.search(r"\b(?:setiap|tiap)\s+hari\s+kerja\b", rem, re.I)
    if m_workday:
        freq = "weekly"
        by_weekday = [0, 1, 2, 3, 4]
        rem = rem[:m_workday.start()] + " " + rem[m_workday.end():]

    # Pattern C: "akhir bulan" / "setiap akhir bulan" / "tiap akhir bulan"
    m_eom = re.search(r"\b(?:(?:setiap|tiap)\s+)?akhir\s+bulan\b", rem, re.I)
    if m_eom:
        freq = "monthly"
        by_monthday = [-1]
        rem = rem[:m_eom.start()] + " " + rem[m_eom.end():]

    # Pattern D: "setiap tanggal X (tiap bulan)" or "tanggal X tiap/setiap bulan"
    m_mday = re.search(
        r"\b(?:(?:setiap|tiap)\s+)?(?:tanggal|tgl)\s+(\d{1,2})(?:\s+(?:setiap|tiap)\s+bulan)?\b",
        rem, re.I
    )
    if m_mday:
        day_num = int(m_mday.group(1))
        freq = "monthly"
        by_monthday = [day_num]
        if day_num >= 29:
            warnings.append(
                f"Tanggal {day_num} otomatis dimajukan ke tanggal terakhir bulan pada bulan pendek (mis. Februari/30 hari)"
            )
        rem = rem[:m_mday.start()] + " " + rem[m_mday.end():]

    # Pattern E: Explicit weekdays ("setiap hari senin", "tiap jumat", "senin")
    found_wds = []
    for wd_word, wd_idx in WEEKDAY_MAP.items():
        pat = r"\b(?:(?:setiap|tiap)\s+)?(?:hari\s+)?" + wd_word + r"\b"
        if re.search(pat, rem, re.I):
            found_wds.append(wd_idx)
            rem = re.sub(pat, " ", rem, flags=re.I)
    if found_wds:
        freq = "weekly"
        by_weekday = sorted(list(set(found_wds)))
        # Anchor to the nearest upcoming matching weekday if interval > 1
        days_ahead = (by_weekday[0] - anchor_date.weekday()) % 7
        anchor_date = anchor_date + datetime.timedelta(days=days_ahead)

    # Pattern F: "setiap hari" / "tiap hari" / "harian"
    m_daily = re.search(r"\b(?:(?:setiap|tiap)\s+hari|harian)\b", rem, re.I)
    if m_daily:
        if freq is None:
            freq = "daily"
        rem = rem[:m_daily.start()] + " " + rem[m_daily.end():]

    # Clean leftover connectors ("untuk", "buat", "ada", "tiap bulan", "setiap bulan")
    rem = re.sub(r"\b(?:setiap|tiap)\s+bulan\b", " ", rem, flags=re.I)
    rem = re.sub(r"^\s*(?:untuk|buat|ada|agar)\s+", "", rem, flags=re.I)
    rem = re.sub(r"\s+(?:untuk|buat|ada)\s+", " ", rem, flags=re.I)
    clean_title = re.sub(r"\s+", " ", rem).strip(" ,.-")

    if not clean_title:
        return None, False, f"Isi pesan pengingat belum disebutkan. Contoh: `{PREFIX}remind setiap senin jam 08:00 rapat tim`"

    if freq is None:
        return None, True, None  # Let fallback LLM handle unstructured natural text

    try:
        rule = ScheduleRule(
            kind=kind,
            title=clean_title,
            freq=freq,
            interval=interval,
            by_weekday=by_weekday,
            by_monthday=by_monthday,
            start_time=start_time,
            end_time=end_time,
            until=until_str,
            count=count_val,
            tz=BOT_TIMEZONE,
            anchor_date=anchor_date.isoformat(),
            notes_warning="; ".join(warnings) if warnings else None
        )
        return rule, True, None
    except Exception as val_err:
        return None, False, str(val_err)


# ==========================================
# 5. FALLBACK LLM STRUCTURED PARSER (FR-S4)
# ==========================================
SCHEDULE_LLM_PROMPT = """
You are an isolated Schedule Rule Parser. You receive ONLY a short Indonesian schedule command and current date/timezone.
Convert it strictly into a JSON object matching this exact schema:
{
  "kind": "reminder" | "agenda" | "nag",
  "title": "short task title without time/recurrence words",
  "freq": "once" | "daily" | "weekly" | "monthly" | "yearly",
  "interval": 1,
  "by_weekday": [0..6] or null (Monday=0 .. Sunday=6),
  "by_monthday": [1..31 or -1] or null (-1 = last day of month),
  "start_time": "HH:MM" (default "08:00"),
  "end_time": "HH:MM" or null,
  "lead_minutes": integer or null,
  "until": "YYYY-MM-DD" or null,
  "count": integer or null,
  "tz": "Asia/Jakarta"
}
Output valid JSON only.
"""

async def parse_schedule_input(
    raw_text: str,
    now_utc: Optional[datetime.datetime] = None,
    allow_llm_fallback: bool = True
) -> Tuple[ScheduleRule, bool]:
    """
    Main entry point for schedule parsing (3.5).
    1. Runs deterministic parser first.
    2. Falls back to isolated structured-output LLM (FR-S4) if needed.
    3. Validates with ScheduleRule (FR-S5).
    """
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    rule, requires_confirm, err_msg = parse_schedule_deterministic(raw_text, now_utc=now_utc)
    if err_msg:
        raise ValueError(err_msg)
    if rule is not None:
        return rule, requires_confirm

    if not allow_llm_fallback:
        raise ValueError(
            f"Format jadwal tidak dikenali. Contoh: `{PREFIX}remind setiap tanggal 1 jam 08:00 bayar tagihan` atau `{PREFIX}remind 30m cek alat`"
        )

    import asyncio
    from google.genai import types
    from core.llm import llm_provider

    now_wib = now_utc.astimezone(LOCAL_TZ)
    user_payload = f"Current Date: {now_wib.strftime('%Y-%m-%d (%A)')}, TZ: {BOT_TIMEZONE}\nCommand: {sanitize(raw_text, 250)}"
    try:
        response, _used_model = await llm_provider.generate_content_with_fallback(
            contents=[types.Content(role="user", parts=[types.Part.from_text(text=user_payload)])],
            config=types.GenerateContentConfig(
                system_instruction=SCHEDULE_LLM_PROMPT,
                max_output_tokens=250,
                temperature=0.0,
                response_mime_type="application/json",
                tools=None
            ),
        )
        data = json.loads((response.text or "{}").strip())
        if not data.get("anchor_date"):
            data["anchor_date"] = now_wib.date().isoformat()
        parsed_rule = ScheduleRule.model_validate(data)
        return parsed_rule, True
    except Exception as e:
        raise ValueError(f"Gagal memahami aturan jadwal: {e}")
