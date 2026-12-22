import os
import re
import json
import secrets
import hashlib
import datetime
import aiosqlite
from typing import Optional, List, Tuple, Dict, Any
from core.config import DB_PATH, GLOBAL_OWNER_ID, DISCORD_OWNER_ID, TELEGRAM_OWNER_ID

def utc_now_str() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

async def get_db() -> aiosqlite.Connection:
    conn = await aiosqlite.connect(DB_PATH, timeout=15.0)
    await conn.execute("PRAGMA journal_mode=WAL;")
    await conn.execute("PRAGMA busy_timeout=15000;")
    await conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = aiosqlite.Row
    return conn

async def init_db():
    now = utc_now_str()
    conn = await get_db()
    try:
        # 1. Owner Profile (Single-Owner by Design)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS owner_profile (
                global_owner_id TEXT PRIMARY KEY,
                created_at      TEXT NOT NULL,
                settings_json   TEXT DEFAULT '{}',
                kill_switch     INTEGER DEFAULT 0
            )
        ''')

        # 2. Principals (Platform Identity Mapping -> FR-I1, FR-I2)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS principals (
                principal_id    INTEGER PRIMARY KEY AUTOINCREMENT,
                platform        TEXT NOT NULL,
                external_id     TEXT NOT NULL,
                global_owner_id TEXT,
                trust_level     TEXT NOT NULL CHECK(trust_level IN ('owner', 'stranger')),
                verified_at     TEXT,
                revoked_at      TEXT,
                UNIQUE(platform, external_id),
                FOREIGN KEY(global_owner_id) REFERENCES owner_profile(global_owner_id)
            )
        ''')

        # 3. Pairing Codes (One-Time TTL 5 Mins -> FR-I4)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS pairing_codes (
                code_hash       TEXT PRIMARY KEY,
                global_owner_id TEXT NOT NULL,
                expires_at      TEXT NOT NULL,
                used_at         TEXT,
                FOREIGN KEY(global_owner_id) REFERENCES owner_profile(global_owner_id)
            )
        ''')

        # 4. Conversations
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                principal_id    INTEGER NOT NULL,
                platform        TEXT NOT NULL,
                channel_id      TEXT NOT NULL,
                started_at      TEXT NOT NULL,
                UNIQUE(principal_id, platform, channel_id),
                FOREIGN KEY(principal_id) REFERENCES principals(principal_id)
            )
        ''')

        # 5. Messages (Evolution of legacy 'history' -> FR-M1)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS messages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER,
                principal_id    INTEGER NOT NULL,
                global_owner_id TEXT,
                platform        TEXT NOT NULL DEFAULT 'discord',
                role            TEXT NOT NULL,
                content         TEXT NOT NULL,
                source_trust    TEXT NOT NULL CHECK(source_trust IN ('owner', 'stranger', 'external')),
                timestamp       TEXT NOT NULL,
                persona_slug    TEXT NOT NULL DEFAULT 'assistant',
                FOREIGN KEY(principal_id) REFERENCES principals(principal_id)
            )
        ''')
        async with conn.execute("PRAGMA table_info(messages)") as cursor:
            msg_cols = [row["name"] for row in await cursor.fetchall()]
        if "persona_slug" not in msg_cols:
            await conn.execute(
                "ALTER TABLE messages ADD COLUMN persona_slug TEXT NOT NULL DEFAULT 'assistant'"
            )
        await conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_owner 
            ON messages(global_owner_id, id DESC)
        ''')
        await conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_owner_persona
            ON messages(global_owner_id, persona_slug, id DESC)
        ''')
        await conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_principal 
            ON messages(principal_id, id DESC)
        ''')

        # 5b. Semantic/Episodic/Procedural Memories (FR-M3, FR-M4, FR-M6)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS memories (
                memory_id       INTEGER PRIMARY KEY AUTOINCREMENT,
                global_owner_id TEXT NOT NULL,
                kind            TEXT NOT NULL CHECK(kind IN ('episodic', 'semantic', 'procedural')),
                content         TEXT NOT NULL,
                provenance      TEXT NOT NULL CHECK(provenance IN ('owner_verified', 'approved_action')),
                created_at      TEXT NOT NULL,
                deleted_at      TEXT,
                FOREIGN KEY(global_owner_id) REFERENCES owner_profile(global_owner_id)
            )
        ''')

        # 5b-fts. SQLite FTS5 Virtual Table & Sync Triggers for Fast Approved Memory Retrieval
        try:
            await conn.execute('''
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
                USING fts5(content, content='memories', content_rowid='memory_id', tokenize='unicode61')
            ''')
            await conn.execute('''
                CREATE TRIGGER IF NOT EXISTS trg_memories_ai AFTER INSERT ON memories
                WHEN new.deleted_at IS NULL
                BEGIN
                    INSERT INTO memories_fts(rowid, content) VALUES (new.memory_id, new.content);
                END
            ''')
            await conn.execute('''
                CREATE TRIGGER IF NOT EXISTS trg_memories_ad AFTER DELETE ON memories
                BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content)
                    SELECT 'delete', old.memory_id, old.content WHERE old.deleted_at IS NULL;
                END
            ''')
            await conn.execute('''
                CREATE TRIGGER IF NOT EXISTS trg_memories_au AFTER UPDATE ON memories
                BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content)
                    SELECT 'delete', old.memory_id, old.content WHERE old.deleted_at IS NULL;
                    INSERT INTO memories_fts(rowid, content)
                    SELECT new.memory_id, new.content WHERE new.deleted_at IS NULL;
                END
            ''')
            async with conn.execute("SELECT COUNT(*) AS c FROM memories WHERE deleted_at IS NULL") as cur_m:
                active_mem_count = (await cur_m.fetchone())["c"]
            if active_mem_count > 0:
                async with conn.execute("SELECT COUNT(*) AS c FROM memories_fts") as cur_f:
                    fts_count = (await cur_f.fetchone())["c"]
                if fts_count == 0:
                    await conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
        except Exception as fts_err:
            print(f"[DB WARNING] FTS5 memories_fts initialization skipped: {fts_err}")

        # 5c. Memory Candidates (owner approval workflow)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_candidates (
                candidate_id    INTEGER PRIMARY KEY AUTOINCREMENT,
                global_owner_id TEXT NOT NULL,
                kind            TEXT NOT NULL
                                CHECK(kind IN ('episodic', 'semantic', 'procedural')),
                content         TEXT NOT NULL,
                source_message_id INTEGER,
                status          TEXT NOT NULL DEFAULT 'pending'
                                CHECK(status IN ('pending', 'approved', 'rejected')),
                memory_id       INTEGER UNIQUE,
                created_at      TEXT NOT NULL,
                decided_at      TEXT,
                FOREIGN KEY(global_owner_id)
                    REFERENCES owner_profile(global_owner_id),
                FOREIGN KEY(source_message_id)
                    REFERENCES messages(id) ON DELETE SET NULL,
                FOREIGN KEY(memory_id)
                    REFERENCES memories(memory_id),
                CHECK(
                    (status = 'approved' AND memory_id IS NOT NULL)
                    OR
                    (status IN ('pending', 'rejected') AND memory_id IS NULL)
                )
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_memory_candidates_owner_status
            ON memory_candidates(global_owner_id, status, candidate_id DESC)
        """)


        # 5d. Persistent Memory Extraction Queue
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_extraction_jobs (
                job_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_message_id INTEGER NOT NULL UNIQUE,
                global_owner_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK(status IN ('pending', 'processing', 'completed', 'failed')),
                attempts INTEGER NOT NULL DEFAULT 0
                    CHECK(attempts >= 0),
                next_attempt_at TEXT NOT NULL,
                locked_at TEXT,
                created_at TEXT NOT NULL,
                processed_at TEXT,
                last_error TEXT,
                FOREIGN KEY(source_message_id)
                    REFERENCES messages(id) ON DELETE CASCADE,
                FOREIGN KEY(global_owner_id)
                    REFERENCES owner_profile(global_owner_id),
                CHECK(
                    (status = 'processing' AND locked_at IS NOT NULL)
                    OR
                    (status != 'processing' AND locked_at IS NULL)
                )
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_memory_jobs_status_retry
            ON memory_extraction_jobs(status, next_attempt_at, job_id)
        """)

        # 6. Reminders
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS reminders (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id           TEXT NOT NULL,
                global_owner_id   TEXT,
                remind_at         TEXT NOT NULL,
                message           TEXT NOT NULL,
                done              INTEGER DEFAULT 0,
                created_at        TEXT,
                delivery_platform TEXT DEFAULT 'discord'
            )
        ''')

        async with conn.execute("PRAGMA table_info(reminders)") as cursor:
            rem_cols = [row["name"] for row in await cursor.fetchall()]
        if "global_owner_id" not in rem_cols:
            await conn.execute("ALTER TABLE reminders ADD COLUMN global_owner_id TEXT")
        if "delivery_platform" not in rem_cols:
            await conn.execute("ALTER TABLE reminders ADD COLUMN delivery_platform TEXT DEFAULT 'discord'")

        # 7. Bot State (Key-Value Store)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS bot_state (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        ''')

        # 8. Outbox Queue
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS outbox (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                platform          TEXT NOT NULL,
                target_id         TEXT NOT NULL,
                content           TEXT NOT NULL,
                meta_json         TEXT NOT NULL DEFAULT '{}',
                delivered         INTEGER DEFAULT 0,
                desktop_delivered INTEGER NOT NULL DEFAULT 0,
                mobile_delivered  INTEGER NOT NULL DEFAULT 0,
                created_at        TEXT NOT NULL
            )
        ''')

        async with conn.execute("PRAGMA table_info(outbox)") as cur_outbox:
            outbox_cols = [row["name"] for row in await cur_outbox.fetchall()]
        if "meta_json" not in outbox_cols:
            await conn.execute("ALTER TABLE outbox ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'")
        if "desktop_delivered" not in outbox_cols:
            await conn.execute("ALTER TABLE outbox ADD COLUMN desktop_delivered INTEGER NOT NULL DEFAULT 0")
            await conn.execute("UPDATE outbox SET desktop_delivered = 1")
        if "mobile_delivered" not in outbox_cols:
            await conn.execute("ALTER TABLE outbox ADD COLUMN mobile_delivered INTEGER NOT NULL DEFAULT 0")
            await conn.execute("UPDATE outbox SET mobile_delivered = 1")

        # 8b. Mobile Device Tokens & Notification Sync
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS mobile_tokens (
                token_id     INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id    TEXT UNIQUE NOT NULL,
                device_name  TEXT NOT NULL,
                token_hash   TEXT UNIQUE NOT NULL,
                created_at   TEXT NOT NULL,
                last_seen_at TEXT,
                revoked_at   TEXT
            )
        ''')
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS mobile_notifications (
                notif_id         INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id        TEXT NOT NULL,
                package_name     TEXT NOT NULL,
                app_label        TEXT NOT NULL,
                title            TEXT NOT NULL,
                body             TEXT NOT NULL,
                posted_at_ms     INTEGER NOT NULL,
                post_hash        TEXT UNIQUE NOT NULL,
                priority         TEXT NOT NULL DEFAULT 'normal',
                is_important     INTEGER NOT NULL DEFAULT 0,
                summary          TEXT,
                category         TEXT,
                triaged_at       TEXT,
                surfaced_to_user INTEGER NOT NULL DEFAULT 0,
                created_at       TEXT NOT NULL
            )
        ''')
        await conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_mobile_notif_imp
            ON mobile_notifications(is_important, surfaced_to_user, posted_at_ms DESC)
        ''')

        # 8c. Proactive AI Check-in Rules (Toggleable built-ins & custom LLM rules)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS proactive_rules (
                rule_id                INTEGER PRIMARY KEY AUTOINCREMENT,
                global_owner_id        TEXT NOT NULL DEFAULT 'owner_default',
                slug                   TEXT UNIQUE,
                name                   TEXT NOT NULL,
                trigger_type           TEXT NOT NULL CHECK (trigger_type IN ('schedule','idle')),
                time_hhmm              TEXT,
                weekdays_json          TEXT NOT NULL DEFAULT '[]',
                idle_hours             REAL,
                context_prompt         TEXT NOT NULL,
                include_briefing_card  INTEGER NOT NULL DEFAULT 0,
                enabled                INTEGER NOT NULL DEFAULT 1,
                is_builtin             INTEGER NOT NULL DEFAULT 0,
                last_fired_at          TEXT,
                created_at             TEXT NOT NULL,
                popup_title            TEXT NOT NULL DEFAULT ''
            )
        ''')
        async with conn.execute("PRAGMA table_info(proactive_rules)") as p_cur:
            pro_cols = {row[1] for row in await p_cur.fetchall()}
        if "popup_title" not in pro_cols:
            await conn.execute(
                "ALTER TABLE proactive_rules ADD COLUMN popup_title TEXT NOT NULL DEFAULT ''"
            )
        builtin_rules = [
            (
                "builtin_morning_briefing",
                "Briefing Pagi (07:00)",
                "schedule",
                "07:00",
                "[]",
                None,
                "Saat ini jam 7 pagi. Sapa Owner singkat 1-2 kalimat sesuai kepribadian dan gaya bicaramu, ingatkan sarapan, serta beri pengantar ringkas sebelum daftar agenda.",
                1,
                1,
                1,
                now,
            ),
            (
                "builtin_night_sleep",
                "Pengingat Tidur (23:00)",
                "schedule",
                "23:00",
                "[]",
                None,
                "Saat ini jam 11 malam. Ingatkan Owner untuk segera beristirahat dan tidur sesuai kepribadianmu. Singkat, 1-2 kalimat.",
                0,
                1,
                1,
                now,
            ),
            (
                "builtin_idle_checkin",
                "Sapaan Saat Lama Tak Chat (6 Jam)",
                "idle",
                None,
                "[]",
                6.0,
                "Owner sudah lama tidak memberi kabar atau chat selama {hours} jam. Sapa dan cari tahu kabarnya secara alami sesuai kepribadianmu (1-2 kalimat).",
                0,
                1,
                1,
                now,
            ),
        ]
        async with conn.execute(
            "SELECT value FROM bot_state WHERE key='proactive_builtin_seeded'"
        ) as seed_cur:
            seed_row = await seed_cur.fetchone()
        async with conn.execute("SELECT COUNT(*) AS cnt FROM proactive_rules WHERE global_owner_id=?", (GLOBAL_OWNER_ID,)) as cnt_cur:
            cnt_row = await cnt_cur.fetchone()
            existing_rule_cnt = int(cnt_row["cnt"]) if cnt_row else 0

        if not seed_row and existing_rule_cnt == 0:
            await conn.executemany('''
                INSERT OR IGNORE INTO proactive_rules (
                    global_owner_id, slug, name, trigger_type, time_hhmm, weekdays_json,
                    idle_hours, context_prompt, include_briefing_card, enabled, is_builtin, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', [(GLOBAL_OWNER_ID, *r) for r in builtin_rules])
        await conn.execute(
            "INSERT OR IGNORE INTO bot_state (key, value) VALUES ('proactive_builtin_seeded', '1')"
        )

        # 9. Audit Log (Append-Only Hash Chain -> SI-8)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS audit_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                ts           TEXT NOT NULL,
                actor        TEXT NOT NULL,
                event        TEXT NOT NULL,
                ref_id       TEXT,
                details_json TEXT NOT NULL,
                prev_hash    TEXT NOT NULL,
                entry_hash   TEXT NOT NULL
            )
        ''')

        # 10. Tool Configs (Enable/Disable per tool -> FR-T3)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS tool_configs (
                tool_name  TEXT PRIMARY KEY,
                enabled    INTEGER DEFAULT 1,
                updated_at TEXT NOT NULL
            )
        ''')

        # 11. Agent Tasks (FR-A5)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS tasks (
                task_id         TEXT PRIMARY KEY,
                global_owner_id TEXT NOT NULL,
                status          TEXT NOT NULL CHECK(status IN ('pending', 'awaiting_approval', 'running', 'done', 'failed', 'cancelled')),
                goal            TEXT NOT NULL,
                platform        TEXT DEFAULT 'discord',
                target_id       TEXT,
                created_at      TEXT NOT NULL,
                finished_at     TEXT
            )
        ''')

        # 12. Tool Calls (FR-A2, SI-8)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS tool_calls (
                call_id      TEXT PRIMARY KEY,
                task_id      TEXT NOT NULL,
                tool_name    TEXT NOT NULL,
                risk_level   TEXT NOT NULL,
                args_json    TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                status       TEXT NOT NULL CHECK(status IN ('proposed', 'awaiting_approval', 'executed', 'rejected', 'failed')),
                result_text  TEXT,
                created_at   TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(task_id)
            )
        ''')

        # 13. Approvals (Hash-Bound, Single-Use, 10m TTL -> FR-P1..P7)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS approvals (
                approval_id      TEXT PRIMARY KEY,
                call_id          TEXT NOT NULL,
                task_id          TEXT NOT NULL,
                tool_name        TEXT NOT NULL,
                risk_level       TEXT NOT NULL,
                payload_hash     TEXT NOT NULL,
                code_summary     TEXT NOT NULL,
                status           TEXT NOT NULL CHECK(status IN ('pending', 'approved', 'rejected', 'expired', 'consumed')),
                requested_via    TEXT NOT NULL,
                decided_via      TEXT,
                decided_at       TEXT,
                expires_at       TEXT NOT NULL,
                second_factor_ok INTEGER DEFAULT 0,
                FOREIGN KEY(call_id) REFERENCES tool_calls(call_id)
            )
        ''')

        # 14. External Integrations (Encrypted OAuth Tokens -> FR-G1, FR-G8)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS integrations (
                integration_id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider       TEXT NOT NULL UNIQUE,
                scopes         TEXT NOT NULL,
                token_enc      TEXT NOT NULL,
                status         TEXT NOT NULL DEFAULT 'active',
                connected_at   TEXT NOT NULL
            )
        ''')

        # 15. Dynamic MQTT Broker Configuration (All defaults = 0)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS mqtt_config (
                id               INTEGER PRIMARY KEY CHECK(id = 1),
                broker_host      TEXT NOT NULL DEFAULT '0',
                broker_port      INTEGER NOT NULL DEFAULT 0,
                username         TEXT DEFAULT '0',
                password_enc     TEXT DEFAULT '',
                client_id        TEXT NOT NULL DEFAULT '0',
                keepalive        INTEGER NOT NULL DEFAULT 0,
                use_tls          INTEGER NOT NULL DEFAULT 0,
                enabled          INTEGER NOT NULL DEFAULT 0,
                updated_at       TEXT NOT NULL DEFAULT '0'
            )
        ''')

        # 16. Dynamic MQTT Topics & Device Rules (All defaults = 0)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS mqtt_topics (
                topic_id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name              TEXT NOT NULL DEFAULT '0',
                topic_path        TEXT NOT NULL UNIQUE,
                direction         TEXT NOT NULL CHECK(direction IN ('subscribe_sensor', 'publish_actuator')),
                risk_level        TEXT NOT NULL DEFAULT 'R0' CHECK(risk_level IN ('R0', 'R1', 'R2', 'R3')),
                qos               INTEGER NOT NULL DEFAULT 0 CHECK(qos IN (0, 1, 2)),
                unit              TEXT DEFAULT '0',
                allowed_commands  TEXT DEFAULT '0',
                min_val           REAL DEFAULT 0,
                max_val           REAL DEFAULT 0,
                failsafe_timeout  INTEGER DEFAULT 0,
                failsafe_payload  TEXT DEFAULT '0',
                enabled           INTEGER NOT NULL DEFAULT 0,
                last_payload      TEXT DEFAULT '0',
                last_seen         TEXT DEFAULT '0',
                msg_count         INTEGER NOT NULL DEFAULT 0,
                created_at        TEXT NOT NULL DEFAULT '0'
            )
        ''')

        # 17. Lightweight IoT Telemetry Time-Series (FR-H5)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS iot_telemetry (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                topic_id    INTEGER NOT NULL,
                topic_path  TEXT NOT NULL,
                payload     TEXT NOT NULL,
                ts          TEXT NOT NULL,
                FOREIGN KEY(topic_id) REFERENCES mqtt_topics(topic_id) ON DELETE CASCADE
            )
        ''')

        # 18. Lightweight Todo & Project Tracker
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS todos (
                todo_id         INTEGER PRIMARY KEY AUTOINCREMENT,
                global_owner_id TEXT NOT NULL,
                title           TEXT NOT NULL,
                project         TEXT DEFAULT 'General',
                priority        TEXT NOT NULL DEFAULT 'MEDIUM' CHECK(priority IN ('LOW', 'MEDIUM', 'HIGH')),
                done            INTEGER NOT NULL DEFAULT 0,
                created_at      TEXT NOT NULL,
                completed_at    TEXT
            )
        ''')

        # 19. Service Authentication Nonces (SI-16: Replay Attack Protection)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS service_nonces (
                nonce      TEXT PRIMARY KEY,
                timestamp  REAL NOT NULL
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_service_nonces_timestamp
            ON service_nonces(timestamp)
        """)


        # ==========================================
        # PHASE 7a: REMINDERS V2 MIGRATION & OCCURRENCES (FR-S1, FR-S2)
        # ==========================================
        async with conn.execute("PRAGMA table_info(reminders)") as cur:
            rem_cols = {row["name"] for row in await cur.fetchall()}

        v2_Alter_Cols = [
            ("kind", "TEXT NOT NULL DEFAULT 'reminder'"),
            ("rule_json", "TEXT"),
            ("tz", "TEXT NOT NULL DEFAULT 'Asia/Jakarta'"),
            ("next_fire_at", "TEXT"),
            ("status", "TEXT NOT NULL DEFAULT 'active'"),
            ("lead_minutes", "INTEGER"),
            ("series_id", "TEXT"),
            ("nag_interval_min", "INTEGER NOT NULL DEFAULT 10"),
            ("nag_max", "INTEGER NOT NULL DEFAULT 6")
        ]
        for col_name, col_def in v2_Alter_Cols:
            if col_name not in rem_cols:
                await conn.execute(f"ALTER TABLE reminders ADD COLUMN {col_name} {col_def}")

        # Migrate legacy rows (done=0 -> status=active, freq=once, next_fire_at=remind_at)
        await conn.execute("""
            UPDATE reminders
            SET next_fire_at = remind_at,
                status = CASE WHEN done = 1 THEN 'completed' ELSE 'active' END,
                rule_json = json_object(
                    'kind', 'reminder',
                    'title', message,
                    'freq', 'once',
                    'interval', 1,
                    'start_time', substr(remind_at, 12, 5),
                    'tz', 'Asia/Jakarta',
                    'nag_interval_min', 10,
                    'nag_max', 6
                )
            WHERE rule_json IS NULL
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_reminders_next_fire
            ON reminders(next_fire_at, status)
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS reminder_occurrences (
                occurrence_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                reminder_id     INTEGER NOT NULL,
                scheduled_at    TEXT NOT NULL,
                fired_at        TEXT,
                status          TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'fired', 'acked', 'snoozed', 'missed', 'skipped')),
                snooze_until    TEXT,
                nag_count       INTEGER NOT NULL DEFAULT 0,
                last_nag_at     TEXT,
                UNIQUE(reminder_id, scheduled_at),
                FOREIGN KEY(reminder_id) REFERENCES reminders(id) ON DELETE CASCADE
            )
        """)


        # Seed Owner Profile, Optional Discord Principal & Default 0 MQTT Config
        await conn.execute('''
            INSERT OR IGNORE INTO owner_profile (global_owner_id, created_at)
            VALUES (?, ?)
        ''', (GLOBAL_OWNER_ID, now))

        if DISCORD_OWNER_ID:
            await conn.execute('''
                INSERT OR IGNORE INTO principals (platform, external_id, global_owner_id, trust_level, verified_at)
                VALUES ('discord', ?, ?, 'owner', ?)
            ''', (str(DISCORD_OWNER_ID), GLOBAL_OWNER_ID, now))

        if TELEGRAM_OWNER_ID:
            await conn.execute('''
                INSERT OR IGNORE INTO principals (platform, external_id, global_owner_id, trust_level, verified_at)
                VALUES ('telegram', ?, ?, 'owner', ?)
            ''', (str(TELEGRAM_OWNER_ID), GLOBAL_OWNER_ID, now))

        # Finance Append-Only Ledger, Budgets, Recurring & Goals
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fin_accounts (
                account_id           INTEGER PRIMARY KEY AUTOINCREMENT,
                name                 TEXT NOT NULL COLLATE NOCASE UNIQUE,
                type                 TEXT NOT NULL DEFAULT 'cash' CHECK(type IN ('cash', 'bank', 'ewallet', 'other')),
                opening_balance_idr  INTEGER NOT NULL DEFAULT 0,
                is_default           INTEGER NOT NULL DEFAULT 0,
                low_balance_warn_idr INTEGER,
                created_at           TEXT NOT NULL,
                archived_at          TEXT
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fin_categories (
                category_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL COLLATE NOCASE UNIQUE,
                kind        TEXT NOT NULL DEFAULT 'expense' CHECK(kind IN ('income', 'expense', 'both')),
                sort_order  INTEGER NOT NULL DEFAULT 0,
                created_at  TEXT NOT NULL,
                archived_at TEXT
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fin_transactions (
                txn_id          INTEGER PRIMARY KEY AUTOINCREMENT,
                ts              TEXT NOT NULL,
                kind            TEXT NOT NULL CHECK(kind IN ('income', 'expense', 'transfer', 'reversal', 'adjustment')),
                amount_idr      INTEGER NOT NULL CHECK(amount_idr > 0),
                account_id      INTEGER NOT NULL,
                to_account_id   INTEGER,
                category_id     INTEGER,
                note            TEXT DEFAULT '',
                source          TEXT NOT NULL CHECK(source IN ('command', 'web', 'recurring', 'bill')),
                source_ref      TEXT NOT NULL,
                reverses_txn_id INTEGER UNIQUE,
                UNIQUE(source, source_ref),
                FOREIGN KEY(account_id) REFERENCES fin_accounts(account_id),
                FOREIGN KEY(to_account_id) REFERENCES fin_accounts(account_id),
                FOREIGN KEY(category_id) REFERENCES fin_categories(category_id),
                FOREIGN KEY(reverses_txn_id) REFERENCES fin_transactions(txn_id)
            )
        """)

        await conn.execute("CREATE INDEX IF NOT EXISTS idx_fin_txn_ts ON fin_transactions(ts)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_fin_txn_acc_ts ON fin_transactions(account_id, ts)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_fin_txn_cat_ts ON fin_transactions(category_id, ts)")

        await conn.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_fin_txn_no_update
            BEFORE UPDATE ON fin_transactions
            BEGIN
                SELECT RAISE(ABORT, 'SI-13 Violation: fin_transactions ledger is strictly append-only (UPDATE forbidden)');
            END;
        """)

        await conn.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_fin_txn_no_delete
            BEFORE DELETE ON fin_transactions
            BEGIN
                SELECT RAISE(ABORT, 'SI-13 Violation: fin_transactions ledger is strictly append-only (DELETE forbidden)');
            END;
        """)

        now_fin = utc_now_str()
        async with conn.execute("SELECT COUNT(*) as c FROM fin_accounts") as cur:
            if (await cur.fetchone())["c"] == 0:
                await conn.execute(
                    "INSERT INTO fin_accounts (name, type, opening_balance_idr, is_default, created_at) VALUES ('Tunai', 'cash', 0, 1, ?)",
                    (now_fin,)
                )

        seed_fin_categories = [
            ("Gaji", "income", 1),
            ("Uang Saku", "income", 2),
            ("Lainnya", "both", 99),
            ("Makan", "expense", 10),
            ("Transport", "expense", 20),
            ("Tagihan", "expense", 30),
            ("Belanja", "expense", 40),
            ("Hiburan", "expense", 50),
        ]
        for c_name, c_kind, c_ord in seed_fin_categories:
            await conn.execute(
                "INSERT OR IGNORE INTO fin_categories (name, kind, sort_order, created_at) VALUES (?, ?, ?, ?)",
                (c_name, c_kind, c_ord, now_fin)
            )

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fin_budgets (
                budget_id         INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id       INTEGER NOT NULL UNIQUE,
                monthly_limit_idr INTEGER NOT NULL CHECK(monthly_limit_idr > 0),
                warn_pct          INTEGER NOT NULL DEFAULT 80,
                created_at        TEXT NOT NULL,
                updated_at        TEXT NOT NULL,
                FOREIGN KEY(category_id) REFERENCES fin_categories(category_id)
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fin_recurring (
                rec_id         INTEGER PRIMARY KEY AUTOINCREMENT,
                title          TEXT NOT NULL,
                kind           TEXT NOT NULL DEFAULT 'expense' CHECK(kind IN ('income', 'expense', 'transfer')),
                amount_idr     INTEGER NOT NULL CHECK(amount_idr > 0),
                account_id     INTEGER NOT NULL,
                to_account_id  INTEGER,
                category_id    INTEGER,
                day_of_month   INTEGER NOT NULL DEFAULT 1 CHECK(day_of_month >= 1 AND day_of_month <= 31),
                last_run_ym    TEXT DEFAULT '',
                auto_post      INTEGER NOT NULL DEFAULT 1,
                enabled        INTEGER NOT NULL DEFAULT 1,
                note           TEXT DEFAULT '',
                created_at     TEXT NOT NULL,
                FOREIGN KEY(account_id) REFERENCES fin_accounts(account_id),
                FOREIGN KEY(to_account_id) REFERENCES fin_accounts(account_id),
                FOREIGN KEY(category_id) REFERENCES fin_categories(category_id)
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS fin_goals (
                goal_id      INTEGER PRIMARY KEY AUTOINCREMENT,
                name         TEXT NOT NULL UNIQUE COLLATE NOCASE,
                target_idr   INTEGER NOT NULL CHECK(target_idr > 0),
                current_idr  INTEGER NOT NULL DEFAULT 0 CHECK(current_idr >= 0),
                account_id   INTEGER,
                deadline     TEXT DEFAULT '',
                status       TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'completed')),
                created_at   TEXT NOT NULL,
                FOREIGN KEY(account_id) REFERENCES fin_accounts(account_id)
            )
        """)

        await conn.execute('''
            INSERT OR IGNORE INTO mqtt_config (id, broker_host, broker_port, username, password_enc, client_id, keepalive, use_tls, enabled, updated_at)
            VALUES (1, '0', 0, '0', '', '0', 0, 0, 0, '0')
        ''')

        # ==========================================
        # MULTI-PERSONA REGISTRY (Shared FTS5 Memory, Isolated Chat History)
        # ==========================================
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS personas (
                slug                 TEXT PRIMARY KEY,
                display_name         TEXT NOT NULL,
                avatar_emoji         TEXT NOT NULL DEFAULT '',
                description          TEXT NOT NULL DEFAULT '',
                owner_prompt         TEXT NOT NULL,
                stranger_canned_json TEXT NOT NULL DEFAULT '[]',
                busy_canned_json     TEXT NOT NULL DEFAULT '[]',
                reminder_canned_json TEXT NOT NULL DEFAULT '[]',
                idle_canned_json     TEXT NOT NULL DEFAULT '[]',
                fallback_reply       TEXT NOT NULL DEFAULT 'Aku di sini.',
                is_builtin           INTEGER NOT NULL DEFAULT 0,
                is_active            INTEGER NOT NULL DEFAULT 0,
                created_at           TEXT NOT NULL,
                updated_at           TEXT NOT NULL
            )
        ''')

        from core.persona import BUILTIN_PERSONAS
        for p_slug, p_data in BUILTIN_PERSONAS.items():
            rem_json = json.dumps(p_data.get("reminder_canned", []), ensure_ascii=False)
            idle_json = json.dumps(p_data.get("idle_canned", []), ensure_ascii=False)
            await conn.execute('''
                INSERT OR IGNORE INTO personas
                    (slug, display_name, avatar_emoji, description, owner_prompt,
                     stranger_canned_json, busy_canned_json,
                     reminder_canned_json, idle_canned_json, fallback_reply,
                     is_builtin, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                p_slug,
                p_data["display_name"],
                p_data["avatar_emoji"],
                p_data["description"],
                p_data["owner_prompt"],
                json.dumps(p_data["stranger_canned"], ensure_ascii=False),
                json.dumps(p_data["busy_canned"], ensure_ascii=False),
                rem_json,
                idle_json,
                p_data["fallback_reply"],
                1 if p_data.get("is_builtin") else 0,
                1 if p_slug == "assistant" else 0,
                now,
                now,
            ))

        async with conn.execute("SELECT COUNT(*) AS c FROM personas WHERE is_active=1") as cur_act:
            if (await cur_act.fetchone())["c"] == 0:
                await conn.execute("UPDATE personas SET is_active=1 WHERE slug='assistant'")

        # Universal Clipboard Sync
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS clipboard_items (
                item_id         INTEGER PRIMARY KEY AUTOINCREMENT,
                global_owner_id TEXT NOT NULL DEFAULT 'owner',
                content         TEXT NOT NULL,
                content_hash    TEXT NOT NULL,
                source_device   TEXT NOT NULL,
                content_kind    TEXT NOT NULL DEFAULT 'text',
                created_at      TEXT NOT NULL
            )
        ''')
        await conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_clipboard_owner_id
            ON clipboard_items(global_owner_id, item_id DESC)
        ''')

        # Event-Driven Automation Rules
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS automation_rules (
                rule_id               INTEGER PRIMARY KEY AUTOINCREMENT,
                global_owner_id       TEXT NOT NULL DEFAULT 'owner',
                name                  TEXT NOT NULL,
                event_type            TEXT NOT NULL CHECK(event_type IN ('phone_notif','email_important','desktop_battery')),
                condition_json        TEXT NOT NULL DEFAULT '{}',
                action_mode           TEXT NOT NULL DEFAULT 'notify' CHECK(action_mode IN ('notify','ai_summarize')),
                delivery_targets_json TEXT NOT NULL DEFAULT '["desktop","mobile"]',
                cooldown_min          INTEGER NOT NULL DEFAULT 15,
                enabled               INTEGER NOT NULL DEFAULT 1,
                last_triggered_at     TEXT,
                created_at            TEXT NOT NULL
            )
        ''')
        async with conn.execute(
            "SELECT COUNT(*) FROM automation_rules WHERE global_owner_id=?",
            (GLOBAL_OWNER_ID,),
        ) as cur_auto:
            auto_cnt = await cur_auto.fetchone()
        if not auto_cnt or int(auto_cnt[0]) == 0:
            await conn.executemany('''
                INSERT INTO automation_rules (
                    global_owner_id, name, event_type, condition_json, action_mode,
                    delivery_targets_json, cooldown_min, enabled, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', [
                (
                    GLOBAL_OWNER_ID,
                    "Notifikasi HP Prioritas (Keyword)",
                    "phone_notif",
                    json.dumps({"keywords": "urgent,deadline,transfer,tagihan,revisi,penting", "apps": ""}, ensure_ascii=False),
                    "ai_summarize",
                    json.dumps(["desktop", "telegram"]),
                    5,
                    1,
                    now,
                ),
                (
                    GLOBAL_OWNER_ID,
                    "Baterai Perangkat Rendah (< 20%)",
                    "desktop_battery",
                    json.dumps({"max_pct": 20, "discharging_only": True}, ensure_ascii=False),
                    "notify",
                    json.dumps(["desktop"]),
                    20,
                    1,
                    now,
                ),
                (
                    GLOBAL_OWNER_ID,
                    "Email Penting Masuk (Keyword)",
                    "email_important",
                    json.dumps({"keywords": "urgent,invoice,deadline,tagihan,interview,hr", "senders": ""}, ensure_ascii=False),
                    "notify",
                    json.dumps(["desktop", "mobile"]),
                    15,
                    1,
                    now,
                ),
            ])

        # Interactive UI Widgets Sidecar (<ui-widget>)
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS ui_widgets (
                widget_id       TEXT PRIMARY KEY,
                message_id      INTEGER,
                global_owner_id TEXT NOT NULL DEFAULT 'owner',
                persona_slug    TEXT NOT NULL DEFAULT 'assistant',
                title           TEXT NOT NULL,
                height          INTEGER NOT NULL DEFAULT 360,
                html_content    TEXT NOT NULL,
                content_bytes   INTEGER NOT NULL,
                created_at      TEXT NOT NULL,
                FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE
            )
        ''')
        await conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_ui_widgets_msg
            ON ui_widgets(message_id)
        ''')

        await conn.commit()
    finally:
        await conn.close()

async def check_and_record_nonce(nonce: str, ts_val: float) -> bool:
    """
    SI-16: Prevent replay attacks using one-time service nonces.

    Returns:
        True  : Nonce successfully recorded (new request).
        False : Nonce already exists (replayed request).
    """
    if not nonce or not nonce.strip():
        return False

    conn = await get_db()

    try:
        now_ts = datetime.datetime.now(
            datetime.timezone.utc
        ).timestamp()

        # Remove nonces whose signed timestamp has expired.
        # A request remains valid for up to 300 seconds
        # after its timestamp.
        await conn.execute(
            "DELETE FROM service_nonces WHERE timestamp < ?",
            (now_ts - 300,)
        )

        # Atomic insertion: PRIMARY KEY prevents duplicate nonces.
        cursor = await conn.execute(
            """
            INSERT OR IGNORE INTO service_nonces (nonce, timestamp)
            VALUES (?, ?)
            """,
            (nonce, ts_val)
        )

        inserted = cursor.rowcount == 1

        await conn.commit()

        return inserted

    except Exception:
        await conn.rollback()
        raise

    finally:
        await conn.close()

# ==========================================
# IDENTITY, PAIRING & KILL SWITCH (FR-I1..I5)
# ==========================================
async def resolve_principal(
    platform: str,
    external_id: str,
    existing_conn: Optional[aiosqlite.Connection] = None
) -> Dict[str, Any]:
    platform = platform.lower().strip()
    external_id = str(external_id).strip()
    conn = existing_conn or await get_db()
    owns_conn = existing_conn is None
    try:
        async with conn.execute(
            "SELECT * FROM principals WHERE platform=? AND external_id=?",
            (platform, external_id)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                data = dict(row)
                if data["revoked_at"] is not None:
                    data["trust_level"] = "stranger"
                    data["global_owner_id"] = None
                return data

        await conn.execute('''
            INSERT OR IGNORE INTO principals (platform, external_id, global_owner_id, trust_level)
            VALUES (?, ?, NULL, 'stranger')
        ''', (platform, external_id))
        if owns_conn:
            await conn.commit()

        async with conn.execute(
            "SELECT * FROM principals WHERE platform=? AND external_id=?",
            (platform, external_id)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row)
    finally:
        if owns_conn:
            await conn.close()

async def create_pairing_code(global_owner_id: str = GLOBAL_OWNER_ID, ttl_minutes: int = 5) -> Tuple[str, str]:
    raw_code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    code_hash = hashlib.sha256(raw_code.encode("utf-8")).hexdigest()
    expires_dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=ttl_minutes)
    expires_str = expires_dt.strftime("%Y-%m-%d %H:%M:%S")

    conn = await get_db()
    try:
        await conn.execute('''
            INSERT INTO pairing_codes (code_hash, global_owner_id, expires_at, used_at)
            VALUES (?, ?, ?, NULL)
        ''', (code_hash, global_owner_id, expires_str))
        await conn.commit()
    finally:
        await conn.close()

    await write_audit_log("owner", "pairing_code_created", code_hash[:12], {"expires_at": expires_str})
    return raw_code, expires_str

async def redeem_pairing_code(raw_code: str, platform: str, external_id: str) -> Tuple[bool, str]:
    clean_code = raw_code.strip().upper()
    code_hash = hashlib.sha256(clean_code.encode("utf-8")).hexdigest()
    platform = platform.lower().strip()
    external_id = str(external_id).strip()

    conn = await get_db()
    try:
        await conn.execute("BEGIN IMMEDIATE")
        now_str = utc_now_str()

        async with conn.execute(
            "SELECT * FROM pairing_codes WHERE code_hash=?", (code_hash,)
        ) as cursor:
            row = await cursor.fetchone()

        if not row:
            await conn.rollback()
            return False, "Kode pairing tidak valid."
        if row["used_at"] is not None:
            await conn.rollback()
            return False, "Kode pairing sudah pernah digunakan."
        if row["expires_at"] < now_str:
            await conn.rollback()
            return False, "Kode pairing sudah kedaluwarsa (melewati batas 5 menit)."

        global_owner_id = row["global_owner_id"]

        cursor = await conn.execute(
            "UPDATE pairing_codes SET used_at=? WHERE code_hash=? AND used_at IS NULL",
            (now_str, code_hash)
        )
        if cursor.rowcount != 1:
            await conn.rollback()
            return False, "Kode pairing sudah pernah digunakan."

        await conn.execute('''
            INSERT INTO principals (platform, external_id, global_owner_id, trust_level, verified_at, revoked_at)
            VALUES (?, ?, ?, 'owner', ?, NULL)
            ON CONFLICT(platform, external_id) DO UPDATE SET
                global_owner_id=excluded.global_owner_id,
                trust_level='owner',
                verified_at=excluded.verified_at,
                revoked_at=NULL
        ''', (platform, external_id, global_owner_id, now_str))

        await conn.commit()
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()

    if platform == "discord":
        await set_state("last_active_platform", platform)
        await set_state("last_active_external_id", external_id)
    await write_audit_log(
        actor=f"{platform}:{external_id}",
        event="principal_paired",
        ref_id=code_hash[:12],
        details={"platform": platform, "external_id": external_id, "global_owner_id": global_owner_id}
    )
    return True, f"Identitas `{platform}:{external_id}` berhasil ditautkan sebagai Owner."

async def list_owner_principals(global_owner_id: str = GLOBAL_OWNER_ID) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute('''
            SELECT principal_id, platform, external_id, trust_level, verified_at, revoked_at
            FROM principals WHERE global_owner_id=? OR trust_level='owner'
            ORDER BY principal_id ASC
        ''', (global_owner_id,)) as cursor:
            return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

async def revoke_principal(principal_id: int) -> bool:
    now_str = utc_now_str()
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            UPDATE principals
            SET trust_level='stranger', global_owner_id=NULL, revoked_at=?
            WHERE principal_id=?
        ''', (now_str, principal_id))
        affected = cursor.rowcount
        await conn.commit()
    finally:
        await conn.close()

    if affected > 0:
        await write_audit_log("owner", "principal_revoked", str(principal_id), {"revoked_at": now_str})
    return affected > 0

async def is_kill_switch_active(global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT kill_switch FROM owner_profile WHERE global_owner_id=?", (global_owner_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return bool(row["kill_switch"]) if row else False
    finally:
        await conn.close()

async def set_kill_switch(active: bool, actor: str = "owner", global_owner_id: str = GLOBAL_OWNER_ID):
    val = 1 if active else 0
    conn = await get_db()
    try:
        await conn.execute(
            "UPDATE owner_profile SET kill_switch=? WHERE global_owner_id=?",
            (val, global_owner_id)
        )
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log(actor, "kill_switch_toggled", global_owner_id, {"kill_switch": active})

# ==========================================
# UNIFIED MEMORY & ROLLING SUMMARY (FR-M1, FR-M2)
# ==========================================
async def save_message(
    principal_id: int,
    role: str,
    content: str,
    platform: str = "discord",
    channel_id: str = "dm",
    global_owner_id: Optional[str] = None,
    source_trust: str = "stranger",
    persona_slug: str = "assistant",
) -> int:
    if not content or not str(content).strip():
        return 0
    clean_persona = (persona_slug or "assistant").strip().lower() or "assistant"
    now = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute('''
            INSERT OR IGNORE INTO conversations (principal_id, platform, channel_id, started_at)
            VALUES (?, ?, ?, ?)
        ''', (principal_id, platform, str(channel_id), now))

        async with conn.execute('''
            SELECT conversation_id FROM conversations
            WHERE principal_id=? AND platform=? AND channel_id=?
        ''', (principal_id, platform, str(channel_id))) as cursor:
            conv_row = await cursor.fetchone()
            conv_id = conv_row["conversation_id"] if conv_row else None

        cursor = await conn.execute('''
            INSERT INTO messages (conversation_id, principal_id, global_owner_id, platform, role, content, source_trust, timestamp, persona_slug)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (conv_id, principal_id, global_owner_id, platform, role, content, source_trust, now, clean_persona))
        msg_id = cursor.lastrowid
        await conn.commit()
        return msg_id
    finally:
        await conn.close()

async def save_owner_message_with_extraction_job(
    principal_id: int,
    content: str,
    platform: str = "discord",
    channel_id: str = "dm",
    global_owner_id: str = GLOBAL_OWNER_ID,
    persona_slug: str = "assistant",
) -> int:
    """
    Save an owner message and enqueue its extraction job atomically.
    Only verified, non-revoked owner principals are accepted.
    """
    if not content or not str(content).strip():
        return 0

    clean_persona = (persona_slug or "assistant").strip().lower() or "assistant"
    now = utc_now_str()
    conn = await get_db()

    try:
        await conn.execute("BEGIN IMMEDIATE")

        async with conn.execute(
            """
            SELECT principal_id
            FROM principals
            WHERE principal_id=?
              AND global_owner_id=?
              AND trust_level='owner'
              AND revoked_at IS NULL
            """,
            (principal_id, global_owner_id),
        ) as cursor:
            principal = await cursor.fetchone()

        if principal is None:
            raise ValueError("Principal is not an active owner.")

        await conn.execute(
            """
            INSERT OR IGNORE INTO conversations
                (principal_id, platform, channel_id, started_at)
            VALUES (?, ?, ?, ?)
            """,
            (principal_id, platform, str(channel_id), now),
        )

        async with conn.execute(
            """
            SELECT conversation_id
            FROM conversations
            WHERE principal_id=? AND platform=? AND channel_id=?
            """,
            (principal_id, platform, str(channel_id)),
        ) as cursor:
            conversation = await cursor.fetchone()

        if conversation is None:
            raise RuntimeError("Failed to resolve owner conversation.")

        cursor = await conn.execute(
            """
            INSERT INTO messages
                (conversation_id, principal_id, global_owner_id,
                 platform, role, content, source_trust, timestamp, persona_slug)
            VALUES (?, ?, ?, ?, 'user', ?, 'owner', ?, ?)
            """,
            (
                conversation["conversation_id"],
                principal_id,
                global_owner_id,
                platform,
                content,
                now,
                clean_persona,
            ),
        )
        message_id = cursor.lastrowid

        await conn.execute(
            """
            INSERT INTO memory_extraction_jobs
                (source_message_id, global_owner_id, status,
                 attempts, next_attempt_at, created_at)
            VALUES (?, ?, 'pending', 0, ?, ?)
            """,
            (message_id, global_owner_id, now, now),
        )

        await conn.commit()
        return message_id

    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def claim_memory_extraction_job(
    global_owner_id: str = GLOBAL_OWNER_ID,
    lease_minutes: int = 10,
    max_attempts: int = 4,
) -> Optional[Dict[str, Any]]:
    """
    Atomically claim one due job.
    Stale processing jobs are recovered before selecting a new job.
    """
    lease_minutes = max(1, min(int(lease_minutes), 60))
    max_attempts = max(1, min(int(max_attempts), 10))

    now_dt = datetime.datetime.now(datetime.timezone.utc)
    now = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    stale_before = (
        now_dt - datetime.timedelta(minutes=lease_minutes)
    ).strftime("%Y-%m-%d %H:%M:%S")

    conn = await get_db()
    try:
        await conn.execute("BEGIN IMMEDIATE")

        # Recover jobs abandoned by a crashed worker.
        await conn.execute(
            """
            UPDATE memory_extraction_jobs
            SET status = CASE
                    WHEN attempts >= ? THEN 'failed'
                    ELSE 'pending'
                END,
                locked_at = NULL,
                next_attempt_at = ?,
                processed_at = CASE
                    WHEN attempts >= ? THEN ?
                    ELSE processed_at
                END,
                last_error = CASE
                    WHEN attempts >= ?
                    THEN COALESCE(last_error, 'Worker lease expired; retry limit reached')
                    ELSE 'Worker lease expired; job recovered'
                END
            WHERE global_owner_id=?
              AND status='processing'
              AND locked_at <= ?
            """,
            (
                max_attempts, now,
                max_attempts, now,
                max_attempts,
                global_owner_id, stale_before,
            ),
        )

        async with conn.execute(
            """
            SELECT job_id
            FROM memory_extraction_jobs
            WHERE global_owner_id=?
              AND status='pending'
              AND next_attempt_at <= ?
              AND attempts < ?
            ORDER BY next_attempt_at ASC, job_id ASC
            LIMIT 1
            """,
            (global_owner_id, now, max_attempts),
        ) as cursor:
            row = await cursor.fetchone()

        if row is None:
            await conn.commit()
            return None

        job_id = row["job_id"]

        cursor = await conn.execute(
            """
            UPDATE memory_extraction_jobs
            SET status='processing',
                attempts=attempts + 1,
                locked_at=?,
                last_error=NULL
            WHERE job_id=?
              AND global_owner_id=?
              AND status='pending'
            """,
            (now, job_id, global_owner_id),
        )

        if cursor.rowcount != 1:
            raise RuntimeError("Failed to claim memory extraction job.")

        async with conn.execute(
            """
            SELECT
                j.job_id,
                j.source_message_id,
                j.global_owner_id,
                j.attempts,
                j.locked_at,
                m.content,
                m.timestamp,
                m.platform
            FROM memory_extraction_jobs AS j
            JOIN messages AS m ON m.id=j.source_message_id
            WHERE j.job_id=?
            """,
            (job_id,),
        ) as cursor:
            claimed = await cursor.fetchone()

        if claimed is None:
            raise RuntimeError("Claimed job has no source message.")

        await conn.commit()
        return dict(claimed)

    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def retry_memory_extraction_job(
    job_id: int,
    error: str,
    *,
    expected_attempts: int,
    global_owner_id: str = GLOBAL_OWNER_ID,
    max_attempts: int = 4,
) -> bool:
    """
    Release a claimed job with exponential-style fixed backoff.
    Attempts 1, 2, 3 retry after 1, 5, 15 minutes.
    Attempt 4 becomes terminal failed.
    """
    max_attempts = max(1, min(int(max_attempts), 10))
    backoff_minutes = {1: 1, 2: 5, 3: 15}

    now_dt = datetime.datetime.now(datetime.timezone.utc)
    now = now_dt.strftime("%Y-%m-%d %H:%M:%S")

    safe_error = str(error or "Unknown extraction error")[:1000]

    conn = await get_db()
    try:
        await conn.execute("BEGIN IMMEDIATE")

        async with conn.execute(
            """
            SELECT attempts
            FROM memory_extraction_jobs
            WHERE job_id=?
              AND global_owner_id=?
              AND status='processing'
              AND attempts=?
            """,
            (job_id, global_owner_id, expected_attempts),
        ) as cursor:
            job = await cursor.fetchone()

        if job is None:
            await conn.rollback()
            return False

        attempts = int(job["attempts"])

        if attempts >= max_attempts:
            await conn.execute(
                """
                UPDATE memory_extraction_jobs
                SET status='failed',
                    locked_at=NULL,
                    processed_at=?,
                    last_error=?
                WHERE job_id=?
                  AND global_owner_id=?
                  AND status='processing'
                  AND attempts=?
                """,
                (now, safe_error, job_id, global_owner_id, expected_attempts),
            )
        else:
            delay = backoff_minutes.get(attempts, 15)
            next_attempt = (
                now_dt + datetime.timedelta(minutes=delay)
            ).strftime("%Y-%m-%d %H:%M:%S")

            await conn.execute(
                """
                UPDATE memory_extraction_jobs
                SET status='pending',
                    locked_at=NULL,
                    next_attempt_at=?,
                    last_error=?
                WHERE job_id=?
                  AND global_owner_id=?
                  AND status='processing'
                  AND attempts=?
                """,
                (
                    next_attempt,
                    safe_error,
                    job_id,
                    global_owner_id,
                    expected_attempts,
                ),
            )

        await conn.commit()
        return True

    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def load_owner_history_with_ids(
    global_owner_id: str,
    limit: int = 10,
    persona_slug: Optional[str] = None,
) -> List[Dict[str, Any]]:
    watermark = 0
    if persona_slug:
        clean_slug = persona_slug.strip().lower()
        wms = await get_chat_clear_watermarks()
        watermark = int(wms.get(clean_slug, 0) or 0)
    else:
        clean_slug = None

    where_parts = ["global_owner_id=?"]
    params: List[Any] = [global_owner_id]
    if clean_slug:
        where_parts.append("persona_slug=?")
        params.append(clean_slug)
    if watermark > 0:
        where_parts.append("id > ?")
        params.append(watermark)
    params.append(limit)

    query = f'''
        SELECT id, role, content, timestamp FROM messages
        WHERE {" AND ".join(where_parts)}
        ORDER BY id DESC LIMIT ?
    '''
    conn = await get_db()
    try:
        async with conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [
                {"id": int(r["id"]), "role": r["role"], "content": r["content"], "timestamp": r["timestamp"]}
                for r in reversed(rows)
            ]
    finally:
        await conn.close()


async def load_owner_history_window(
    global_owner_id: str,
    limit: int = 40,
    persona_slug: Optional[str] = None,
    before_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Load windowed chat history with cursor pagination (before_id) and clear watermark."""
    lim = max(1, min(int(limit), 100))
    where_parts = ["global_owner_id=?"]
    params: List[Any] = [global_owner_id]
    if persona_slug:
        clean_slug = persona_slug.strip().lower()
        where_parts.append("persona_slug=?")
        params.append(clean_slug)
        wms = await get_chat_clear_watermarks()
        watermark = int(wms.get(clean_slug, 0) or 0)
        if watermark > 0:
            where_parts.append("id > ?")
            params.append(watermark)
    if before_id is not None and int(before_id) > 0:
        where_parts.append("id < ?")
        params.append(int(before_id))

    query = f'''
        SELECT id, role, content, source_trust, timestamp
        FROM messages
        WHERE {" AND ".join(where_parts)}
        ORDER BY id DESC
        LIMIT ?
    '''
    conn = await get_db()
    try:
        async with conn.execute(query, (*params, lim + 1)) as cursor:
            fetched = await cursor.fetchall()
    finally:
        await conn.close()

    has_older = len(fetched) > lim
    slice_rows = list(reversed(fetched[:lim]))
    items: List[Dict[str, Any]] = [
        {
            "id": int(r["id"]),
            "role": r["role"],
            "content": r["content"],
            "source_trust": r["source_trust"],
            "created_at": r["timestamp"],
            "has_full_payload": False,
            "full_chars": 0,
        }
        for r in slice_rows
    ]
    oldest_id = min((it["id"] for it in items), default=0)
    latest_id = max((it["id"] for it in items), default=0)
    return {
        "messages": items,
        "has_older": has_older,
        "oldest_msg_id": oldest_id,
        "latest_msg_id": latest_id,
    }


async def load_owner_history(
    global_owner_id: str,
    limit: int = 10,
    persona_slug: Optional[str] = None,
) -> List[Tuple[str, str]]:
    from core.ui_sandbox import replace_ui_markers_for_llm_history
    rows = await load_owner_history_with_ids(global_owner_id, limit=limit, persona_slug=persona_slug)
    return [(r["role"], replace_ui_markers_for_llm_history(r["content"])) for r in rows]


async def fetch_unsummarized_owner_messages(
    global_owner_id: str,
    last_summarized_id: int,
    keep_recent: int = 10,
    persona_slug: Optional[str] = None,
) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        if persona_slug:
            clean_slug = persona_slug.strip().lower()
            query = '''
                SELECT id, platform, role, content, timestamp FROM messages
                WHERE global_owner_id=? AND persona_slug=? AND id > ?
                ORDER BY id ASC
            '''
            params = (global_owner_id, clean_slug, last_summarized_id)
        else:
            query = '''
                SELECT id, platform, role, content, timestamp FROM messages
                WHERE global_owner_id=? AND id > ?
                ORDER BY id ASC
            '''
            params = (global_owner_id, last_summarized_id)
        async with conn.execute(query, params) as cursor:
            all_rows = [dict(r) for r in await cursor.fetchall()]
        if len(all_rows) <= keep_recent:
            return []
        return all_rows[:-keep_recent]
    finally:
        await conn.close()

async def load_stranger_history(
    principal_id: int,
    limit: int = 2,
    persona_slug: Optional[str] = None,
) -> List[Tuple[str, str]]:
    """Load strictly isolated recent turns for a single stranger principal (never owner rows)."""
    conn = await get_db()
    try:
        if persona_slug:
            clean_slug = persona_slug.strip().lower()
            query = '''
                SELECT role, content FROM messages
                WHERE principal_id=? AND source_trust='stranger' AND global_owner_id IS NULL AND persona_slug=?
                ORDER BY id DESC LIMIT ?
            '''
            params = (principal_id, clean_slug, limit)
        else:
            query = '''
                SELECT role, content FROM messages
                WHERE principal_id=? AND source_trust='stranger' AND global_owner_id IS NULL
                ORDER BY id DESC LIMIT ?
            '''
            params = (principal_id, limit)

        async with conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [(r["role"], r["content"]) for r in reversed(rows)]
    finally:
        await conn.close()

async def clear_history_by_principal(principal_id: int, is_owner: bool = False, global_owner_id: Optional[str] = None):
    conn = await get_db()
    try:
        if is_owner and global_owner_id:
            await conn.execute("DELETE FROM messages WHERE global_owner_id=?", (global_owner_id,))
            await conn.execute("DELETE FROM bot_state WHERE key IN ('owner_rolling_summary', 'owner_summary_last_msg_id')")
        else:
            await conn.execute("DELETE FROM messages WHERE principal_id=?", (principal_id,))
        await conn.commit()
    finally:
        await conn.close()

async def clear_history_by_external_id(platform: str, external_id: str) -> int:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT principal_id FROM principals WHERE platform=? AND external_id=?",
            (platform, str(external_id))
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return 0
            pid = row["principal_id"]

        cursor = await conn.execute("DELETE FROM messages WHERE principal_id=?", (pid,))
        deleted = cursor.rowcount
        await conn.commit()
        return deleted
    finally:
        await conn.close()

async def clear_all_except_owner(global_owner_id: str) -> int:
    conn = await get_db()
    try:
        cursor = await conn.execute(
            "DELETE FROM messages WHERE global_owner_id IS NOT ?",
            (global_owner_id,)
        )
        deleted = cursor.rowcount
        await conn.commit()
        return deleted
    finally:
        await conn.close()

async def count_total_messages() -> int:
    conn = await get_db()
    try:
        async with conn.execute("SELECT COUNT(*) AS cnt FROM messages") as cursor:
            row = await cursor.fetchone()
            return row["cnt"] if row else 0
    finally:
        await conn.close()

# ==========================================
# REMINDERS
# ==========================================
async def add_reminder(
    user_id: str,
    remind_at_utc_str: str,
    message: str,
    global_owner_id: str = GLOBAL_OWNER_ID,
    delivery_platform: str = "discord"
) -> int:
    created = utc_now_str()
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            INSERT INTO reminders (user_id, global_owner_id, remind_at, message, done, created_at, delivery_platform)
            VALUES (?, ?, ?, ?, 0, ?, ?)
        ''', (str(user_id), global_owner_id, remind_at_utc_str, message, created, delivery_platform))
        rid = cursor.lastrowid
        await conn.commit()
        return rid
    finally:
        await conn.close()

async def get_pending_reminders(global_owner_id: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        if global_owner_id:
            async with conn.execute('''
                SELECT id, user_id, global_owner_id, remind_at, message, delivery_platform
                FROM reminders WHERE done=0 AND (global_owner_id=? OR user_id=?)
                ORDER BY remind_at ASC
            ''', (global_owner_id, str(DISCORD_OWNER_ID))) as cursor:
                return [dict(r) for r in await cursor.fetchall()]
        else:
            async with conn.execute('''
                SELECT id, user_id, global_owner_id, remind_at, message, delivery_platform
                FROM reminders WHERE done=0 ORDER BY remind_at ASC
            ''') as cursor:
                return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

async def mark_reminder_done(rid: int):
    conn = await get_db()
    try:
        await conn.execute("UPDATE reminders SET done=1 WHERE id=?", (rid,))
        await conn.commit()
    finally:
        await conn.close()

async def delete_reminder(rid: int, global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            DELETE FROM reminders WHERE id=? AND (global_owner_id=? OR user_id=?)
        ''', (int(rid), global_owner_id, str(DISCORD_OWNER_ID)))
        affected = cursor.rowcount
        await conn.commit()
        return affected > 0
    finally:
        await conn.close()

# ==========================================
# BOT STATE (Key-Value)
# ==========================================
async def get_state(key: str, default: Optional[str] = None) -> Optional[str]:
    conn = await get_db()
    try:
        async with conn.execute("SELECT value FROM bot_state WHERE key=?", (key,)) as cursor:
            row = await cursor.fetchone()
            return row["value"] if row else default
    finally:
        await conn.close()

async def set_state(key: str, value: Any):
    conn = await get_db()
    try:
        await conn.execute(
            "INSERT OR REPLACE INTO bot_state (key, value) VALUES (?, ?)",
            (key, str(value))
        )
        await conn.commit()
    finally:
        await conn.close()

async def delete_state(key: str):
    conn = await get_db()
    try:
        await conn.execute("DELETE FROM bot_state WHERE key=?", (key,))
        await conn.commit()
    finally:
        await conn.close()

# ==========================================
# OUTBOX (PROACTIVE DELIVERY QUEUE)
# ==========================================
def _parse_outbox_meta(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


async def enqueue_outbox(
    platform: str,
    target_id: str,
    content: str,
    meta: Optional[Dict[str, Any]] = None,
    publish_sse: bool = True,
) -> int:
    meta_dict = dict(meta or {})
    meta_str = json.dumps(meta_dict, ensure_ascii=False)
    conn = await get_db()
    outbox_id = 0
    try:
        cur = await conn.execute('''
            INSERT INTO outbox (platform, target_id, content, meta_json, delivered, desktop_delivered, mobile_delivered, created_at)
            VALUES (?, ?, ?, ?, 0, 0, 0, ?)
        ''', (platform, str(target_id), content, meta_str, utc_now_str()))
        outbox_id = int(cur.lastrowid or 0)
        await conn.commit()
    finally:
        await conn.close()
    if publish_sse:
        try:
            from core.mobile_push import publish_mobile_event
            ev_type = "proactive_popup" if meta_dict.get("popup") and meta_dict.get("kind") != "reminder" else "outbox"
            payload: Dict[str, Any] = {
                "type": ev_type,
                "outbox_id": outbox_id,
                "platform": platform,
                "title": str(meta_dict.get("title") or "MyPrivateBot"),
                "body": (content or "")[:600],
                "popup": bool(meta_dict.get("popup", False)),
            }
            if meta_dict.get("kind"):
                payload["kind"] = str(meta_dict["kind"])
            if meta_dict.get("reminder_id") is not None:
                payload["reminder_id"] = meta_dict["reminder_id"]
            if meta_dict.get("rule_id") is not None:
                payload["rule_id"] = meta_dict["rule_id"]
            publish_mobile_event(payload)
        except Exception:
            pass
    return outbox_id


async def fetch_and_mark_outbox(
    platform: str,
    limit: int = 20
) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 100))

    conn = await get_db()
    try:
        async with conn.execute('''
            SELECT id, target_id, content, created_at
            FROM outbox
            WHERE platform=? AND delivered=0
            ORDER BY id ASC
            LIMIT ?
        ''', (platform, limit)) as cursor:
            rows = [dict(r) for r in await cursor.fetchall()]

        if rows:
            ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in ids)

            await conn.execute(
                f"UPDATE outbox SET delivered=1 WHERE id IN ({placeholders})",
                ids
            )
            await conn.commit()

        return rows
    finally:
        await conn.close()


async def fetch_and_mark_desktop_outbox(limit: int = 10) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 50))
    conn = await get_db()
    try:
        async with conn.execute('''
            SELECT id, platform, target_id, content, meta_json, created_at
            FROM outbox
            WHERE desktop_delivered=0
            ORDER BY id ASC
            LIMIT ?
        ''', (limit,)) as cursor:
            rows = []
            for r in await cursor.fetchall():
                d = dict(r)
                d["meta"] = _parse_outbox_meta(d.get("meta_json"))
                rows.append(d)
        if rows:
            ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in ids)
            await conn.execute(f"UPDATE outbox SET desktop_delivered=1 WHERE id IN ({placeholders})", ids)
            await conn.commit()
        return rows
    finally:
        await conn.close()


async def fetch_and_mark_mobile_outbox(limit: int = 10) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 50))
    conn = await get_db()
    try:
        async with conn.execute(
            """
            SELECT id, platform, target_id, content, meta_json, created_at
            FROM outbox
            WHERE mobile_delivered=0
            ORDER BY id ASC
            LIMIT ?
            """,
            (limit,),
        ) as cur:
            rows = []
            for r in await cur.fetchall():
                d = dict(r)
                d["meta"] = _parse_outbox_meta(d.get("meta_json"))
                rows.append(d)
        if rows:
            ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in ids)
            await conn.execute(f"UPDATE outbox SET mobile_delivered=1 WHERE id IN ({placeholders})", ids)
            await conn.commit()
        return rows
    finally:
        await conn.close()

# ==========================================
# TAMPER-EVIDENT AUDIT LOG (SI-8)
# ==========================================
async def write_audit_log(actor: str, event: str, ref_id: Optional[str], details: Dict[str, Any]):
    now = utc_now_str()
    details_str = json.dumps(details, ensure_ascii=False, sort_keys=True)
    conn = await get_db()
    try:
        await conn.execute("BEGIN IMMEDIATE")

        async with conn.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1") as cursor:
            last = await cursor.fetchone()
            prev_hash = last["entry_hash"] if last else "0" * 64

        payload = f"{now}|{actor}|{event}|{ref_id or ''}|{details_str}|{prev_hash}"
        entry_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

        await conn.execute('''
            INSERT INTO audit_log (ts, actor, event, ref_id, details_json, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (now, actor, event, ref_id, details_str, prev_hash, entry_hash))
        await conn.commit()
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()

async def get_recent_audit_logs(limit: int = 20) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT id, ts, actor, event, ref_id, details_json, prev_hash, entry_hash FROM audit_log ORDER BY id DESC LIMIT ?",
            (limit,)
        ) as cursor:
            return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

# ==========================================
# SEMANTIC / EPISODIC MEMORIES (FR-M3..M6)
# ==========================================
async def list_memories(global_owner_id: str = GLOBAL_OWNER_ID, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        if kind:
            async with conn.execute('''
                SELECT memory_id, kind, content, provenance, created_at
                FROM memories WHERE global_owner_id=? AND kind=? AND deleted_at IS NULL
                ORDER BY memory_id DESC
            ''', (global_owner_id, kind)) as cursor:
                return [dict(r) for r in await cursor.fetchall()]
        else:
            async with conn.execute('''
                SELECT memory_id, kind, content, provenance, created_at
                FROM memories WHERE global_owner_id=? AND deleted_at IS NULL
                ORDER BY memory_id DESC
            ''', (global_owner_id,)) as cursor:
                return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

async def add_memory(
    content: str,
    kind: str = "semantic",
    provenance: str = "owner_verified",
    global_owner_id: str = GLOBAL_OWNER_ID
) -> int:
    if provenance not in ("owner_verified", "approved_action"):
        raise ValueError("Invalid provenance: external provenance is strictly forbidden (FR-M4).")
    now = utc_now_str()
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            INSERT INTO memories (global_owner_id, kind, content, provenance, created_at)
            VALUES (?, ?, ?, ?, ?)
        ''', (global_owner_id, kind, content.strip(), provenance, now))
        mid = cursor.lastrowid
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log("owner", "memory_added", str(mid), {"kind": kind, "provenance": provenance})
    return mid

async def search_relevant_memories(
    query: str,
    global_owner_id: str = GLOBAL_OWNER_ID,
    limit: int = 5,
    include_recent_fallback: bool = True
) -> List[Dict[str, Any]]:
    """
    Retrieves relevant active memories using SQLite FTS5 BM25 ranking,
    falling back to substring LIKE matching and recent semantic/procedural facts.
    """
    lim = max(1, min(int(limit), 20))
    raw_tokens = re.findall(r"[0-9A-Za-z_]{2,}", query or "")
    seen_tok = set()
    tokens: List[str] = []
    for tok in raw_tokens:
        low = tok.lower()
        if low not in seen_tok:
            seen_tok.add(low)
            tokens.append(low)
            if len(tokens) >= 8:
                break

    results: List[Dict[str, Any]] = []
    seen_ids = set()

    conn = await get_db()
    try:
        if tokens:
            fts_expr = " OR ".join(f'"{t}"*' for t in tokens)
            try:
                async with conn.execute('''
                    SELECT m.memory_id, m.kind, m.content, m.provenance, m.created_at
                    FROM memories_fts
                    JOIN memories m ON m.memory_id = memories_fts.rowid
                    WHERE memories_fts MATCH ?
                      AND m.global_owner_id = ?
                      AND m.deleted_at IS NULL
                    ORDER BY bm25(memories_fts), m.memory_id DESC
                    LIMIT ?
                ''', (fts_expr, global_owner_id, lim)) as cursor:
                    for r in await cursor.fetchall():
                        d = dict(r)
                        results.append(d)
                        seen_ids.add(d["memory_id"])
            except Exception:
                # Fallback to safe LIKE matching if FTS5 is unavailable
                like_clauses = " OR ".join("LOWER(content) LIKE ?" for _ in tokens)
                like_params = [f"%{t}%" for t in tokens]
                async with conn.execute(f'''
                    SELECT memory_id, kind, content, provenance, created_at
                    FROM memories
                    WHERE global_owner_id = ?
                      AND deleted_at IS NULL
                      AND ({like_clauses})
                    ORDER BY memory_id DESC
                    LIMIT ?
                ''', (global_owner_id, *like_params, lim)) as cursor:
                    for r in await cursor.fetchall():
                        d = dict(r)
                        results.append(d)
                        seen_ids.add(d["memory_id"])

        target_min = min(3, lim)
        if include_recent_fallback and len(results) < target_min:
            async with conn.execute('''
                SELECT memory_id, kind, content, provenance, created_at
                FROM memories
                WHERE global_owner_id = ?
                  AND deleted_at IS NULL
                  AND kind IN ('semantic', 'procedural')
                ORDER BY memory_id DESC
                LIMIT ?
            ''', (global_owner_id, lim)) as cursor:
                for r in await cursor.fetchall():
                    if len(results) >= target_min:
                        break
                    d = dict(r)
                    if d["memory_id"] not in seen_ids:
                        results.append(d)
                        seen_ids.add(d["memory_id"])
    finally:
        await conn.close()

    return results[:lim]

# ==========================================
# MEMORY CANDIDATES (OWNER APPROVAL WORKFLOW)
# ==========================================
VALID_MEMORY_KINDS = {"episodic", "semantic", "procedural"}


async def _write_audit_log_tx(
    conn: aiosqlite.Connection,
    actor: str,
    event: str,
    ref_id: Optional[str],
    details: Dict[str, Any],
) -> None:
    """Append audit entry using the caller's active transaction."""
    now = utc_now_str()
    details_str = json.dumps(details, ensure_ascii=False, sort_keys=True)

    async with conn.execute(
        "SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1"
    ) as cursor:
        last = await cursor.fetchone()

    prev_hash = last["entry_hash"] if last else "0" * 64
    payload = f"{now}|{actor}|{event}|{ref_id or ''}|{details_str}|{prev_hash}"
    entry_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    await conn.execute(
        """
        INSERT INTO audit_log
            (ts, actor, event, ref_id, details_json, prev_hash, entry_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (now, actor, event, ref_id, details_str, prev_hash, entry_hash),
    )


async def complete_memory_extraction_job(
    job_id: int,
    candidates: List[Dict[str, str]],
    *,
    expected_attempts: int,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> Optional[int]:
    """
    Persist extracted candidates and complete the job atomically.
    Returns None if the claim is stale or invalid.
    Returns an integer count, including zero, on successful completion.
    """
    if not isinstance(candidates, list) or len(candidates) > 3:
        raise ValueError("At most three memory candidates are allowed.")

    validated = []
    for item in candidates:
        if not isinstance(item, dict):
            raise ValueError("Each candidate must be an object.")

        kind = item.get("kind")
        content = item.get("content")

        if kind not in VALID_MEMORY_KINDS:
            raise ValueError("Invalid memory candidate kind.")

        if not isinstance(content, str):
            raise ValueError("Candidate content must be text.")

        content = content.strip()
        if not content or len(content) > 500:
            raise ValueError("Candidate content must contain 1-500 characters.")

        validated.append({"kind": kind, "content": content})

    now = utc_now_str()
    conn = await get_db()

    try:
        await conn.execute("BEGIN IMMEDIATE")

        async with conn.execute(
            """
            SELECT j.source_message_id
            FROM memory_extraction_jobs AS j
            JOIN messages AS m ON m.id=j.source_message_id
            WHERE j.job_id=?
              AND j.global_owner_id=?
              AND j.status='processing'
              AND j.attempts=?
              AND m.global_owner_id=j.global_owner_id
              AND m.source_trust='owner'
              AND m.role='user'
            """,
            (job_id, global_owner_id, expected_attempts),
        ) as cursor:
            job = await cursor.fetchone()

        if job is None:
            await conn.rollback()
            return None

        source_message_id = job["source_message_id"]
        candidate_ids = []

        for item in validated:
            cursor = await conn.execute(
                """
                INSERT INTO memory_candidates
                    (global_owner_id, kind, content, source_message_id,
                     status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (
                    global_owner_id,
                    item["kind"],
                    item["content"],
                    source_message_id,
                    now,
                ),
            )

            candidate_id = cursor.lastrowid
            candidate_ids.append(candidate_id)

            await _write_audit_log_tx(
                conn,
                "system",
                "memory_candidate_created",
                str(candidate_id),
                {"kind": item["kind"], "source_message_id": source_message_id},
            )

        cursor = await conn.execute(
            """
            UPDATE memory_extraction_jobs
            SET status='completed',
                locked_at=NULL,
                processed_at=?,
                last_error=NULL
            WHERE job_id=?
              AND global_owner_id=?
              AND status='processing'
              AND attempts=?
            """,
            (now, job_id, global_owner_id, expected_attempts),
        )

        if cursor.rowcount != 1:
            raise RuntimeError("Failed to complete extraction job.")

        await _write_audit_log_tx(
            conn,
            "system",
            "memory_extraction_completed",
            str(job_id),
            {"candidate_count": len(candidate_ids)},
        )

        await conn.commit()
        return len(candidate_ids)

    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def create_memory_candidate(
    content: str,
    kind: str = "semantic",
    source_message_id: Optional[int] = None,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> int:
    content = content.strip()

    if not content:
        raise ValueError("Memory candidate content cannot be empty.")
    if kind not in VALID_MEMORY_KINDS:
        raise ValueError(f"Invalid memory kind: {kind}")

    now = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute("BEGIN IMMEDIATE")

        if source_message_id is not None:
            async with conn.execute(
                """
                SELECT id FROM messages
                WHERE id=? AND global_owner_id=? AND source_trust='owner'
                  AND role='user'
                """,
                (source_message_id, global_owner_id),
            ) as cursor:
                if await cursor.fetchone() is None:
                    raise ValueError(
                        "Source message must belong to the owner."
                    )

        cursor = await conn.execute(
            """
            INSERT INTO memory_candidates
                (global_owner_id, kind, content, source_message_id,
                 status, created_at)
            VALUES (?, ?, ?, ?, 'pending', ?)
            """,
            (global_owner_id, kind, content, source_message_id, now),
        )
        candidate_id = cursor.lastrowid

        await _write_audit_log_tx(
            conn, "system", "memory_candidate_created",
            str(candidate_id), {"kind": kind},
        )
        await conn.commit()
        return candidate_id
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def list_memory_candidates(
    global_owner_id: str = GLOBAL_OWNER_ID,
    status: Optional[str] = "pending",
    limit: int = 50,
) -> List[Dict[str, Any]]:
    if status not in (None, "pending", "approved", "rejected"):
        raise ValueError("Invalid candidate status.")

    limit = max(1, min(int(limit), 100))
    conn = await get_db()
    try:
        if status is None:
            query = """
                SELECT * FROM memory_candidates
                WHERE global_owner_id=?
                ORDER BY candidate_id DESC LIMIT ?
            """
            params = (global_owner_id, limit)
        else:
            query = """
                SELECT * FROM memory_candidates
                WHERE global_owner_id=? AND status=?
                ORDER BY candidate_id DESC LIMIT ?
            """
            params = (global_owner_id, status, limit)

        async with conn.execute(query, params) as cursor:
            return [dict(row) for row in await cursor.fetchall()]
    finally:
        await conn.close()


async def approve_memory_candidate(
    candidate_id: int,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> Optional[int]:
    """Approve a pending candidate and create its permanent memory atomically."""
    now = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute("BEGIN IMMEDIATE")

        async with conn.execute(
            """
            SELECT kind, content FROM memory_candidates
            WHERE candidate_id=? AND global_owner_id=? AND status='pending'
            """,
            (candidate_id, global_owner_id),
        ) as cursor:
            candidate = await cursor.fetchone()

        if candidate is None:
            await conn.rollback()
            return None

        cursor = await conn.execute(
            """
            INSERT INTO memories
                (global_owner_id, kind, content, provenance, created_at)
            VALUES (?, ?, ?, 'owner_verified', ?)
            """,
            (global_owner_id, candidate["kind"], candidate["content"], now),
        )
        memory_id = cursor.lastrowid

        await conn.execute(
            """
            UPDATE memory_candidates
            SET status='approved', memory_id=?, decided_at=?
            WHERE candidate_id=? AND global_owner_id=? AND status='pending'
            """,
            (memory_id, now, candidate_id, global_owner_id),
        )

        await _write_audit_log_tx(
            conn, "owner", "memory_candidate_approved",
            str(candidate_id), {"memory_id": memory_id},
        )
        await conn.commit()
        return memory_id
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def reject_memory_candidate(
    candidate_id: int,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> bool:
    """Reject a pending candidate without deleting its archive."""
    now = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute("BEGIN IMMEDIATE")

        cursor = await conn.execute(
            """
            UPDATE memory_candidates
            SET status='rejected', decided_at=?
            WHERE candidate_id=? AND global_owner_id=? AND status='pending'
            """,
            (now, candidate_id, global_owner_id),
        )

        if cursor.rowcount == 0:
            await conn.rollback()
            return False

        await _write_audit_log_tx(
            conn, "owner", "memory_candidate_rejected",
            str(candidate_id), {},
        )
        await conn.commit()
        return True
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def update_memory(memory_id: int, content: str, global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            UPDATE memories SET content=?
            WHERE memory_id=? AND global_owner_id=? AND deleted_at IS NULL
        ''', (content.strip(), memory_id, global_owner_id))
        ok = cursor.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    if ok:
        await write_audit_log("owner", "memory_updated", str(memory_id), {})
    return ok

async def delete_memory(memory_id: int, global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    now = utc_now_str()
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            UPDATE memories SET deleted_at=?
            WHERE memory_id=? AND global_owner_id=? AND deleted_at IS NULL
        ''', (now, memory_id, global_owner_id))
        ok = cursor.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    if ok:
        await write_audit_log("owner", "memory_deleted", str(memory_id), {})
    return ok

async def list_recent_messages_for_dashboard(limit: int = 50) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute('''
            SELECT id, platform, role, content, source_trust, timestamp
            FROM messages ORDER BY id DESC LIMIT ?
        ''', (limit,)) as cursor:
            return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

# ==========================================
# AGENT TASKS, TOOL CALLS & APPROVALS (PHASE 4)
# ==========================================
async def is_tool_enabled_in_db(tool_name: str) -> bool:
    conn = await get_db()
    try:
        async with conn.execute("SELECT enabled FROM tool_configs WHERE tool_name=?", (tool_name,)) as cursor:
            row = await cursor.fetchone()
            return bool(row["enabled"]) if row else True
    finally:
        await conn.close()

async def set_tool_enabled_in_db(tool_name: str, enabled: bool):
    now = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute('''
            INSERT INTO tool_configs (tool_name, enabled, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(tool_name) DO UPDATE SET enabled=excluded.enabled, updated_at=excluded.updated_at
        ''', (tool_name, 1 if enabled else 0, now))
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log("owner", "tool_status_changed", tool_name, {"enabled": enabled})

async def create_agent_task(
    goal: str,
    platform: str = "discord",
    target_id: str = str(DISCORD_OWNER_ID),
    status: str = "running",
    global_owner_id: str = GLOBAL_OWNER_ID
) -> str:
    task_id = "tsk_" + secrets.token_hex(6)
    now = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute('''
            INSERT INTO tasks (task_id, global_owner_id, status, goal, platform, target_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (task_id, global_owner_id, status, goal[:300], platform, str(target_id), now))
        await conn.commit()
    finally:
        await conn.close()
    return task_id

async def update_agent_task_status(task_id: str, status: str):
    now = utc_now_str() if status in ("done", "failed", "cancelled") else None
    conn = await get_db()
    try:
        if now:
            await conn.execute("UPDATE tasks SET status=?, finished_at=? WHERE task_id=?", (status, now, task_id))
        else:
            await conn.execute("UPDATE tasks SET status=? WHERE task_id=?", (status, task_id))
        await conn.commit()
    finally:
        await conn.close()

async def create_tool_call_and_approval(
    task_id: str,
    tool_name: str,
    risk_level: str,
    args_dict: Dict[str, Any],
    payload_hash: str,
    code_summary: str,
    requested_via: str,
    requires_approval: bool,
    ttl_minutes: int = 10
) -> Tuple[str, Optional[str]]:
    call_id = "cal_" + secrets.token_hex(6)
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    args_json = json.dumps(args_dict, ensure_ascii=False, sort_keys=True)
    call_status = "awaiting_approval" if requires_approval else "proposed"

    approval_id = None
    conn = await get_db()
    try:
        await conn.execute('''
            INSERT INTO tool_calls (call_id, task_id, tool_name, risk_level, args_json, payload_hash, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (call_id, task_id, tool_name, risk_level, args_json, payload_hash, call_status, now_str))

        if requires_approval:
            approval_id = "apr_" + secrets.token_hex(5)
            exp_str = (now_dt + datetime.timedelta(minutes=ttl_minutes)).strftime("%Y-%m-%d %H:%M:%S")
            await conn.execute('''
                INSERT INTO approvals (
                    approval_id, call_id, task_id, tool_name, risk_level,
                    payload_hash, code_summary, status, requested_via, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            ''', (approval_id, call_id, task_id, tool_name, risk_level, payload_hash, code_summary, requested_via, exp_str))

        await conn.commit()
    finally:
        await conn.close()

    await write_audit_log(
        actor="agent_orchestrator",
        event="tool_call_awaiting_approval" if requires_approval else "tool_call_proposed",
        ref_id=approval_id or call_id,
        details={"tool": tool_name, "risk": risk_level, "payload_hash": payload_hash}
    )
    return call_id, approval_id

async def update_tool_call_result(call_id: str, status: str, result_text: str):
    conn = await get_db()
    try:
        await conn.execute(
            "UPDATE tool_calls SET status=?, result_text=? WHERE call_id=?",
            (status, result_text[:2000], call_id)
        )
        await conn.commit()
    finally:
        await conn.close()

async def get_approval_with_call(approval_id: str) -> Optional[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute('''
            SELECT a.*, tc.args_json, t.platform AS task_platform, t.target_id AS task_target_id
            FROM approvals a
            JOIN tool_calls tc ON a.call_id = tc.call_id
            JOIN tasks t ON a.task_id = t.task_id
            WHERE a.approval_id = ?
        ''', (approval_id.strip(),)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None
    finally:
        await conn.close()

async def list_approvals(status: Optional[str] = "pending", limit: int = 30) -> List[Dict[str, Any]]:
    now_str = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute(
            "UPDATE approvals SET status='expired' WHERE status='pending' AND expires_at < ?",
            (now_str,)
        )
        await conn.commit()

        if status:
            async with conn.execute('''
                SELECT a.*, tc.args_json
                FROM approvals a
                LEFT JOIN tool_calls tc ON a.call_id = tc.call_id
                WHERE a.status=? ORDER BY a.expires_at ASC LIMIT ?
            ''', (status, limit)) as cursor:
                return [dict(r) for r in await cursor.fetchall()]
        else:
            async with conn.execute('''
                SELECT a.*, tc.args_json
                FROM approvals a
                LEFT JOIN tool_calls tc ON a.call_id = tc.call_id
                ORDER BY a.expires_at DESC LIMIT ?
            ''', (limit,)) as cursor:
                return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

async def update_pending_approval_args(
    approval_id: str,
    args_dict: Dict[str, Any],
    payload_hash: str,
    code_summary: str,
) -> bool:
    """Revises pending approval arguments (e.g., Email draft correction) before Owner decision."""
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT call_id FROM approvals WHERE approval_id=? AND status='pending'",
            (approval_id.strip(),)
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return False
        call_id = row["call_id"]
        args_json = json.dumps(args_dict, ensure_ascii=False, sort_keys=True)
        await conn.execute("UPDATE tool_calls SET args_json=? WHERE call_id=?", (args_json, call_id))
        await conn.execute(
            "UPDATE approvals SET payload_hash=?, code_summary=? WHERE approval_id=? AND status='pending'",
            (payload_hash, code_summary, approval_id.strip())
        )
        await conn.commit()
        return True
    finally:
        await conn.close()

async def mark_approval_decision(
    approval_id: str,
    new_status: str,
    decided_via: str,
    second_factor_ok: bool = False
) -> bool:
    now_str = utc_now_str()
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            UPDATE approvals
            SET status=?, decided_via=?, decided_at=?, second_factor_ok=?
            WHERE approval_id=? AND status='pending'
        ''', (new_status, decided_via, now_str, 1 if second_factor_ok else 0, approval_id))
        ok = cursor.rowcount > 0
        await conn.commit()
        return ok
    finally:
        await conn.close()

async def list_tasks(limit: int = 25) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)) as cursor:
            return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

# ==========================================
# EXTERNAL INTEGRATIONS (GOOGLE OAUTH -> PHASE 5)
# ==========================================
async def save_integration_token(provider: str, scopes_list: List[str], token_dict: Dict[str, Any]):
    from core.security import encrypt_secret_blob
    now = utc_now_str()
    scopes_str = " ".join(scopes_list)
    plaintext_json = json.dumps(token_dict, ensure_ascii=False)
    token_enc = encrypt_secret_blob(plaintext_json)

    conn = await get_db()
    try:
        await conn.execute('''
            INSERT INTO integrations (provider, scopes, token_enc, status, connected_at)
            VALUES (?, ?, ?, 'active', ?)
            ON CONFLICT(provider) DO UPDATE SET
                scopes=excluded.scopes,
                token_enc=excluded.token_enc,
                status='active',
                connected_at=excluded.connected_at
        ''', (provider, scopes_str, token_enc, now))
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log("owner", "integration_connected", provider, {"scopes": scopes_list})

async def get_integration_token(provider: str = "google") -> Optional[Dict[str, Any]]:
    from core.security import decrypt_secret_blob
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT scopes, token_enc, status, connected_at FROM integrations WHERE provider=? AND status='active'",
            (provider,)
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return None
            decrypted_json = decrypt_secret_blob(row["token_enc"])
            return {
                "scopes": row["scopes"].split(),
                "token_data": json.loads(decrypted_json),
                "connected_at": row["connected_at"]
            }
    finally:
        await conn.close()

async def delete_integration_token(provider: str = "google") -> bool:
    conn = await get_db()
    try:
        cursor = await conn.execute("DELETE FROM integrations WHERE provider=?", (provider,))
        ok = cursor.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    if ok:
        await write_audit_log("owner", "integration_revoked", provider, {})
    return ok

# ==========================================
# DYNAMIC MQTT BROKER & TOPICS CRUD (PHASE 6)
# ==========================================
async def get_mqtt_config(include_decrypted_password: bool = False) -> Dict[str, Any]:
    from core.security import decrypt_secret_blob
    conn = await get_db()
    try:
        async with conn.execute("SELECT * FROM mqtt_config WHERE id=1") as cursor:
            row = await cursor.fetchone()
            if not row:
                return {}
            data = dict(row)
            has_pass = bool(data.get("password_enc"))
            if include_decrypted_password and has_pass:
                try:
                    data["password"] = decrypt_secret_blob(data["password_enc"])
                except Exception:
                    data["password"] = ""
            else:
                data["password"] = ""
            data["has_password"] = has_pass
            data.pop("password_enc", None)
            return data
    finally:
        await conn.close()

async def update_mqtt_config(
    broker_host: str = "0",
    broker_port: int = 0,
    username: str = "0",
    password: Optional[str] = None,
    client_id: str = "0",
    keepalive: int = 0,
    use_tls: bool = False,
    enabled: bool = False
):
    from core.security import encrypt_secret_blob
    now = utc_now_str()
    conn = await get_db()
    try:
        if password is not None and password != "":
            pass_enc = encrypt_secret_blob(password)
            await conn.execute('''
                UPDATE mqtt_config
                SET broker_host=?, broker_port=?, username=?, password_enc=?,
                    client_id=?, keepalive=?, use_tls=?, enabled=?, updated_at=?
                WHERE id=1
            ''', (broker_host.strip(), int(broker_port), username.strip(), pass_enc,
                  client_id.strip(), int(keepalive), 1 if use_tls else 0, 1 if enabled else 0, now))
        else:
            await conn.execute('''
                UPDATE mqtt_config
                SET broker_host=?, broker_port=?, username=?,
                    client_id=?, keepalive=?, use_tls=?, enabled=?, updated_at=?
                WHERE id=1
            ''', (broker_host.strip(), int(broker_port), username.strip(),
                  client_id.strip(), int(keepalive), 1 if use_tls else 0, 1 if enabled else 0, now))
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log("owner", "mqtt_config_updated", broker_host, {"port": broker_port, "enabled": enabled})

async def list_mqtt_topics(enabled_only: bool = False) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        q = "SELECT * FROM mqtt_topics WHERE enabled=1 ORDER BY topic_id ASC" if enabled_only else "SELECT * FROM mqtt_topics ORDER BY topic_id ASC"
        async with conn.execute(q) as cursor:
            return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

async def get_mqtt_topic_by_id_or_path(identifier: str) -> Optional[Dict[str, Any]]:
    conn = await get_db()
    try:
        if str(identifier).isdigit():
            async with conn.execute("SELECT * FROM mqtt_topics WHERE topic_id=?", (int(identifier),)) as cur:
                row = await cur.fetchone()
                if row:
                    return dict(row)
        async with conn.execute("SELECT * FROM mqtt_topics WHERE topic_path=? OR LOWER(name)=LOWER(?)", (identifier.strip(), identifier.strip())) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None
    finally:
        await conn.close()

async def create_mqtt_topic(data: Dict[str, Any]) -> int:
    now = utc_now_str()
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            INSERT INTO mqtt_topics (
                name, topic_path, direction, risk_level, qos, unit,
                allowed_commands, min_val, max_val, failsafe_timeout, failsafe_payload, enabled, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data.get("name", "0").strip(), data["topic_path"].strip(), data["direction"],
            data.get("risk_level", "R0"), int(data.get("qos", 0)), data.get("unit", "0").strip(),
            data.get("allowed_commands", "0").strip(),
            float(data.get("min_val") or 0), float(data.get("max_val") or 0),
            int(data.get("failsafe_timeout", 0)), data.get("failsafe_payload", "0").strip(),
            1 if data.get("enabled", False) else 0, now
        ))
        tid = cursor.lastrowid
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log("owner", "mqtt_topic_created", str(tid), {"topic": data["topic_path"], "risk": data.get("risk_level", "R0")})
    return tid

async def update_mqtt_topic(topic_id: int, data: Dict[str, Any]) -> bool:
    conn = await get_db()
    try:
        cursor = await conn.execute('''
            UPDATE mqtt_topics
            SET name=?, topic_path=?, direction=?, risk_level=?, qos=?, unit=?,
                allowed_commands=?, min_val=?, max_val=?, failsafe_timeout=?, failsafe_payload=?, enabled=?
            WHERE topic_id=?
        ''', (
            data.get("name", "0").strip(), data["topic_path"].strip(), data["direction"],
            data.get("risk_level", "R0"), int(data.get("qos", 0)), data.get("unit", "0").strip(),
            data.get("allowed_commands", "0").strip(),
            float(data.get("min_val") or 0), float(data.get("max_val") or 0),
            int(data.get("failsafe_timeout", 0)), data.get("failsafe_payload", "0").strip(),
            1 if data.get("enabled", False) else 0, int(topic_id)
        ))
        ok = cursor.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    if ok:
        await write_audit_log("owner", "mqtt_topic_updated", str(topic_id), {"topic": data["topic_path"], "risk": data.get("risk_level", "R0")})
    return ok

async def delete_mqtt_topic(topic_id: int) -> bool:
    conn = await get_db()
    try:
        cursor = await conn.execute("DELETE FROM mqtt_topics WHERE topic_id=?", (int(topic_id),))
        ok = cursor.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    if ok:
        await write_audit_log("owner", "mqtt_topic_deleted", str(topic_id), {})
    return ok

async def record_iot_telemetry(topic_path: str, sanitized_payload: str):
    now = utc_now_str()
    conn = await get_db()
    try:
        async with conn.execute("SELECT topic_id FROM mqtt_topics WHERE topic_path=?", (topic_path,)) as cur:
            row = await cur.fetchone()
            if not row:
                return
            tid = row["topic_id"]

        await conn.execute('''
            UPDATE mqtt_topics
            SET last_payload=?, last_seen=?, msg_count=msg_count + 1
            WHERE topic_id=?
        ''', (sanitized_payload[:500], now, tid))

        await conn.execute('''
            INSERT INTO iot_telemetry (topic_id, topic_path, payload, ts)
            VALUES (?, ?, ?, ?)
        ''', (tid, topic_path, sanitized_payload[:500], now))

        await conn.execute('''
            DELETE FROM iot_telemetry WHERE id NOT IN (
                SELECT id FROM iot_telemetry ORDER BY id DESC LIMIT 500
            )
        ''')
        await conn.commit()
    finally:
        await conn.close()

async def list_recent_telemetry(limit: int = 25) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute('''
            SELECT t.id, t.topic_id, m.name AS topic_name, t.topic_path, m.unit, t.payload, t.ts
            FROM iot_telemetry t
            LEFT JOIN mqtt_topics m ON t.topic_id = m.topic_id
            ORDER BY t.id DESC LIMIT ?
        ''', (limit,)) as cursor:
            return [dict(r) for r in await cursor.fetchall()]
    finally:
        await conn.close()

# ==========================================
# TODO & PROJECT TRACKER CRUD
# ==========================================
async def list_todos(include_done: bool = False, global_owner_id: str = GLOBAL_OWNER_ID) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        if include_done:
            q = '''
                SELECT * FROM todos WHERE global_owner_id=?
                ORDER BY done ASC,
                CASE priority WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END ASC,
                todo_id DESC LIMIT 50
            '''
        else:
            q = '''
                SELECT * FROM todos WHERE global_owner_id=? AND done=0
                ORDER BY CASE priority WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END ASC,
                todo_id DESC
            '''
        async with conn.execute(q, (global_owner_id,)) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

async def add_todo(title: str, project: str = "General", priority: str = "MEDIUM", global_owner_id: str = GLOBAL_OWNER_ID) -> int:
    prio = priority.strip().upper()
    if prio not in ("LOW", "MEDIUM", "HIGH"):
        prio = "MEDIUM"
    now = utc_now_str()
    conn = await get_db()
    try:
        cur = await conn.execute('''
            INSERT INTO todos (global_owner_id, title, project, priority, done, created_at)
            VALUES (?, ?, ?, ?, 0, ?)
        ''', (global_owner_id, title.strip(), (project or "General").strip(), prio, now))
        tid = cur.lastrowid
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log("owner", "todo_added", str(tid), {"title": title[:80], "priority": prio})
    return tid

async def set_todo_done(todo_id: int, done: bool = True, global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    now = utc_now_str() if done else None
    conn = await get_db()
    try:
        cur = await conn.execute('''
            UPDATE todos SET done=?, completed_at=?
            WHERE todo_id=? AND global_owner_id=?
        ''', (1 if done else 0, now, int(todo_id), global_owner_id))
        ok = cur.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    return ok

async def delete_todo(todo_id: int, global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    conn = await get_db()
    try:
        cur = await conn.execute("DELETE FROM todos WHERE todo_id=? AND global_owner_id=?", (int(todo_id), global_owner_id))
        ok = cur.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    return ok

# ==========================================
# GOOGLE OAUTH CLIENT CONFIG IN DB (ENCRYPTED)
# ==========================================
async def save_google_client_credentials(client_id: str, client_secret: str, redirect_uri: str):
    from core.security import encrypt_secret_blob
    await set_state("google_oauth_client_id", client_id.strip())
    if client_secret.strip():
        await set_state("google_oauth_client_secret_enc", encrypt_secret_blob(client_secret.strip()))
    if redirect_uri.strip():
        await set_state("google_oauth_redirect_uri", redirect_uri.strip())
    await write_audit_log("owner", "google_client_config_saved", client_id[:16], {})

async def get_google_client_credentials() -> Dict[str, str]:
    from core.security import decrypt_secret_blob
    from core.config import GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REDIRECT_URI
    cid = await get_state("google_oauth_client_id") or GOOGLE_CLIENT_ID
    r_uri = await get_state("google_oauth_redirect_uri") or "http://localhost:8000/v1/dashboard/integrations/google/callback"
    sec_enc = await get_state("google_oauth_client_secret_enc")
    csec = ""
    if sec_enc:
        try:
            csec = decrypt_secret_blob(sec_enc)
        except Exception:
            csec = ""
    if not csec:
        csec = GOOGLE_CLIENT_SECRET
    return {
        "client_id": cid,
        "client_secret": csec,
        "redirect_uri": r_uri,
        "has_secret": bool(csec)
    }

# ==========================================
# PHASE 7a: SCHEDULE & OCCURRENCES CRUD
# ==========================================
async def create_schedule_v2(
    user_id: str,
    rule_dict: Dict[str, Any],
    next_fire_utc_str: Optional[str],
    delivery_platform: str = "discord",
    global_owner_id: str = GLOBAL_OWNER_ID
) -> int:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT COUNT(*) as c FROM reminders WHERE global_owner_id=? AND status='active'",
            (global_owner_id,)
        ) as cur:
            cnt = (await cur.fetchone())["c"]
        if cnt >= 200:
            raise ValueError("Batas maksimum 200 jadwal aktif telah tercapai (FR-S14).")

        series_id = secrets.token_hex(6)
        remind_at_val = next_fire_utc_str or utc_now_str()
        cur = await conn.execute("""
            INSERT INTO reminders (
                user_id, remind_at, message, done, global_owner_id, delivery_platform,
                kind, rule_json, tz, next_fire_at, status, lead_minutes, series_id,
                nag_interval_min, nag_max
            ) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)
        """, (
            str(user_id),
            remind_at_val,
            rule_dict["title"],
            global_owner_id,
            delivery_platform,
            rule_dict.get("kind", "reminder"),
            json.dumps(rule_dict, ensure_ascii=False),
            rule_dict.get("tz", "Asia/Jakarta"),
            next_fire_utc_str,
            rule_dict.get("lead_minutes"),
            series_id,
            int(rule_dict.get("nag_interval_min", 10)),
            int(rule_dict.get("nag_max", 6))
        ))
        rid = cur.lastrowid
        await conn.commit()
    finally:
        await conn.close()

    await write_audit_log("owner", "schedule_created", str(rid), {
        "kind": rule_dict.get("kind"), "freq": rule_dict.get("freq"), "next_fire_at": next_fire_utc_str
    })
    return rid

async def list_schedules_v2(include_all: bool = False, global_owner_id: str = GLOBAL_OWNER_ID) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        if include_all:
            q = "SELECT * FROM reminders WHERE global_owner_id=? ORDER BY id DESC LIMIT 100"
            params = (global_owner_id,)
        else:
            q = "SELECT * FROM reminders WHERE global_owner_id=? AND status IN ('active', 'paused') AND done=0 ORDER BY COALESCE(next_fire_at, remind_at) ASC"
            params = (global_owner_id,)
        async with conn.execute(q, params) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

async def get_schedule_by_id(rid: int, global_owner_id: str = GLOBAL_OWNER_ID) -> Optional[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute("SELECT * FROM reminders WHERE id=? AND global_owner_id=?", (int(rid), global_owner_id)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None
    finally:
        await conn.close()

async def set_schedule_status(rid: int, status: str, next_fire_at: Optional[str] = None, global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    done_flag = 1 if status in ("completed", "deleted") else 0
    conn = await get_db()
    try:
        if next_fire_at is not None:
            cur = await conn.execute(
                "UPDATE reminders SET status=?, done=?, next_fire_at=?, remind_at=? WHERE id=? AND global_owner_id=?",
                (status, done_flag, next_fire_at, next_fire_at, int(rid), global_owner_id)
            )
        else:
            cur = await conn.execute(
                "UPDATE reminders SET status=?, done=? WHERE id=? AND global_owner_id=?",
                (status, done_flag, int(rid), global_owner_id)
            )
        ok = cur.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    if ok:
        await write_audit_log("owner", f"schedule_{status}", str(rid), {})
    return ok


async def update_schedule_v2(
    rid: int,
    rule_dict: Dict[str, Any],
    next_fire_utc_str: str,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> bool:
    """Updates an existing schedule/reminder definition and recalculates its next fire timestamp."""
    conn = await get_db()
    try:
        cur = await conn.execute(
            """
            UPDATE reminders
            SET message=?, kind=?, rule_json=?, tz=?, remind_at=?, next_fire_at=?,
                lead_minutes=?, nag_interval_min=?, nag_max=?
            WHERE id=? AND global_owner_id=?
            """,
            (
                rule_dict["title"],
                rule_dict.get("kind", "reminder"),
                json.dumps(rule_dict, ensure_ascii=False),
                rule_dict.get("tz", "Asia/Jakarta"),
                next_fire_utc_str,
                next_fire_utc_str,
                rule_dict.get("lead_minutes"),
                int(rule_dict.get("nag_interval_min", 10)),
                int(rule_dict.get("nag_max", 6)),
                int(rid),
                global_owner_id,
            ),
        )
        ok = cur.rowcount > 0
        await conn.commit()
    finally:
        await conn.close()
    if ok:
        await write_audit_log("owner", "schedule_updated", str(rid), {
            "kind": rule_dict.get("kind"),
            "freq": rule_dict.get("freq"),
            "next_fire_at": next_fire_utc_str,
        })
    return ok

async def upsert_occurrence(
    reminder_id: int,
    scheduled_at: str,
    status: str = "fired",
    fired_at: Optional[str] = None
) -> Tuple[int, bool]:
    """Idempotently records an occurrence (FR-S2). Returns (occurrence_id, was_newly_inserted)."""
    now_s = fired_at or utc_now_str()
    conn = await get_db()
    try:
        cur = await conn.execute("""
            INSERT OR IGNORE INTO reminder_occurrences (reminder_id, scheduled_at, fired_at, status, nag_count, last_nag_at)
            VALUES (?, ?, ?, ?, 0, ?)
        """, (int(reminder_id), scheduled_at, now_s, status, now_s))
        inserted = cur.rowcount > 0
        await conn.commit()
        async with conn.execute(
            "SELECT occurrence_id FROM reminder_occurrences WHERE reminder_id=? AND scheduled_at=?",
            (int(reminder_id), scheduled_at)
        ) as c2:
            row = await c2.fetchone()
            occ_id = row["occurrence_id"] if row else 0
        return occ_id, inserted
    finally:
        await conn.close()

async def get_active_occurrences_for_snooze_or_done(reminder_id: Optional[int] = None) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        if reminder_id is not None:
            q = """
                SELECT o.*, r.message, r.kind, r.nag_interval_min, r.nag_max, r.delivery_platform, r.user_id
                FROM reminder_occurrences o
                JOIN reminders r ON r.id = o.reminder_id
                WHERE o.reminder_id=? AND o.status IN ('fired', 'snoozed')
                ORDER BY o.occurrence_id DESC LIMIT 1
            """
            params = (int(reminder_id),)
        else:
            q = """
                SELECT o.*, r.message, r.kind, r.nag_interval_min, r.nag_max, r.delivery_platform, r.user_id
                FROM reminder_occurrences o
                JOIN reminders r ON r.id = o.reminder_id
                WHERE o.status IN ('fired', 'snoozed')
                ORDER BY o.occurrence_id DESC LIMIT 5
            """
            params = ()
        async with conn.execute(q, params) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()

async def ack_occurrence_done(occurrence_id: int) -> bool:
    conn = await get_db()
    try:
        cur = await conn.execute(
            "UPDATE reminder_occurrences SET status='acked', snooze_until=NULL WHERE occurrence_id=?",
            (int(occurrence_id),)
        )
        ok = cur.rowcount > 0
        await conn.commit()
        return ok
    finally:
        await conn.close()

async def snooze_occurrence(occurrence_id: int, snooze_until_utc_str: str) -> bool:
    conn = await get_db()
    try:
        cur = await conn.execute(
            "UPDATE reminder_occurrences SET status='snoozed', snooze_until=? WHERE occurrence_id=?",
            (snooze_until_utc_str, int(occurrence_id))
        )
        ok = cur.rowcount > 0
        await conn.commit()
        return ok
    finally:
        await conn.close()

async def increment_occurrence_nag(occurrence_id: int, now_utc_str: str, max_reached: bool = False):
    conn = await get_db()
    try:
        if max_reached:
            await conn.execute(
                "UPDATE reminder_occurrences SET nag_count = nag_count + 1, last_nag_at=?, status='acked' WHERE occurrence_id=?",
                (now_utc_str, int(occurrence_id))
            )
        else:
            await conn.execute(
                "UPDATE reminder_occurrences SET nag_count = nag_count + 1, last_nag_at=? WHERE occurrence_id=?",
                (now_utc_str, int(occurrence_id))
            )
        await conn.commit()
    finally:
        await conn.close()

async def list_occurrences_for_reminder(reminder_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT * FROM reminder_occurrences WHERE reminder_id=? ORDER BY scheduled_at DESC LIMIT ?",
            (int(reminder_id), int(limit))
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()


# ==========================================
# MULTI-PERSONA CRUD & ACTIVE SWITCHING
# ==========================================
_PERSONA_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def _validate_persona_slug(slug: str) -> str:
    clean = (slug or "").strip().lower()
    if not _PERSONA_SLUG_RE.match(clean):
        raise ValueError(
            "Slug karakter harus huruf kecil, angka, '-' atau '_' (1-32 karakter)."
        )
    return clean


def _normalize_canned_lines(lines: Optional[List[str]]) -> List[str]:
    if not lines:
        return []
    out: List[str] = []
    for item in lines:
        s = str(item or "").strip()
        if s:
            out.append(s[:500])
        if len(out) >= 30:
            break
    return out


def _parse_json_str_list(raw: Any) -> List[str]:
    try:
        parsed = json.loads(raw or "[]")
        if isinstance(parsed, list):
            return [str(x) for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


def _deserialize_persona_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["stranger_canned"] = _parse_json_str_list(d.pop("stranger_canned_json", "[]"))
    d["busy_canned"] = _parse_json_str_list(d.pop("busy_canned_json", "[]"))
    d["reminder_canned"] = _parse_json_str_list(d.pop("reminder_canned_json", "[]"))
    d["idle_canned"] = _parse_json_str_list(d.pop("idle_canned_json", "[]"))
    d["is_builtin"] = bool(d.get("is_builtin"))
    d["is_active"] = bool(d.get("is_active"))
    return d


async def list_personas() -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute(
            """
            SELECT * FROM personas
            ORDER BY is_active DESC, is_builtin DESC, display_name COLLATE NOCASE ASC
            """
        ) as cur:
            return [_deserialize_persona_row(r) for r in await cur.fetchall()]
    finally:
        await conn.close()


async def get_persona(slug: str) -> Optional[Dict[str, Any]]:
    clean = (slug or "").strip().lower()
    if not clean:
        return None
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT * FROM personas WHERE slug=?", (clean,)
        ) as cur:
            row = await cur.fetchone()
            return _deserialize_persona_row(row) if row else None
    finally:
        await conn.close()


async def get_active_persona() -> Dict[str, Any]:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT * FROM personas WHERE is_active=1 LIMIT 1"
        ) as cur:
            row = await cur.fetchone()
            if row:
                return _deserialize_persona_row(row)
        async with conn.execute(
            "SELECT * FROM personas WHERE slug='assistant' LIMIT 1"
        ) as cur2:
            row2 = await cur2.fetchone()
            if row2:
                return _deserialize_persona_row(row2)
    except Exception:
        pass
    finally:
        await conn.close()

    from core.persona import BUILTIN_PERSONAS
    fallback = dict(BUILTIN_PERSONAS["assistant"])
    fallback["is_active"] = True
    return fallback


async def create_persona(
    *,
    slug: str,
    display_name: str,
    owner_prompt: str,
    avatar_emoji: str = "",
    description: str = "",
    stranger_canned: Optional[List[str]] = None,
    busy_canned: Optional[List[str]] = None,
    reminder_canned: Optional[List[str]] = None,
    idle_canned: Optional[List[str]] = None,
    fallback_reply: str = "Aku di sini.",
    actor: str = "web_dashboard",
) -> Dict[str, Any]:
    clean_slug = _validate_persona_slug(slug)
    clean_name = (display_name or "").strip()
    if not clean_name or len(clean_name) > 60:
        raise ValueError("Nama karakter wajib diisi (maksimal 60 karakter).")
    clean_prompt = (owner_prompt or "").strip()
    if not clean_prompt or len(clean_prompt) > 16000:
        raise ValueError("Owner prompt wajib diisi (maksimal 16.000 karakter).")

    clean_emoji = (avatar_emoji or "").strip()[:8]
    clean_desc = (description or "").strip()[:240]
    clean_fallback = (fallback_reply or "Aku di sini.").strip()[:300]
    sc_list = _normalize_canned_lines(stranger_canned)
    bc_list = _normalize_canned_lines(busy_canned)
    rc_list = _normalize_canned_lines(reminder_canned)
    ic_list = _normalize_canned_lines(idle_canned)
    now = utc_now_str()

    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT slug FROM personas WHERE slug=?", (clean_slug,)
        ) as cur:
            if await cur.fetchone() is not None:
                raise ValueError(f"Slug karakter `{clean_slug}` sudah digunakan.")

        await conn.execute(
            """
            INSERT INTO personas
                (slug, display_name, avatar_emoji, description, owner_prompt,
                 stranger_canned_json, busy_canned_json,
                 reminder_canned_json, idle_canned_json, fallback_reply,
                 is_builtin, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
            """,
            (
                clean_slug,
                clean_name,
                clean_emoji,
                clean_desc,
                clean_prompt,
                json.dumps(sc_list, ensure_ascii=False),
                json.dumps(bc_list, ensure_ascii=False),
                json.dumps(rc_list, ensure_ascii=False),
                json.dumps(ic_list, ensure_ascii=False),
                clean_fallback,
                now,
                now,
            ),
        )
        await conn.commit()
    finally:
        await conn.close()

    await write_audit_log(
        actor=actor,
        event="persona_created",
        ref_id=clean_slug,
        details={"display_name": clean_name},
    )
    created = await get_persona(clean_slug)
    assert created is not None
    return created


async def update_persona(
    slug: str,
    *,
    display_name: str,
    owner_prompt: str,
    avatar_emoji: str = "",
    description: str = "",
    stranger_canned: Optional[List[str]] = None,
    busy_canned: Optional[List[str]] = None,
    reminder_canned: Optional[List[str]] = None,
    idle_canned: Optional[List[str]] = None,
    fallback_reply: str = "Aku di sini.",
    actor: str = "web_dashboard",
) -> Optional[Dict[str, Any]]:
    clean_slug = (slug or "").strip().lower()
    clean_name = (display_name or "").strip()
    if not clean_name or len(clean_name) > 60:
        raise ValueError("Nama karakter wajib diisi (maksimal 60 karakter).")
    clean_prompt = (owner_prompt or "").strip()
    if not clean_prompt or len(clean_prompt) > 16000:
        raise ValueError("Owner prompt wajib diisi (maksimal 16.000 karakter).")

    clean_emoji = (avatar_emoji or "").strip()[:8]
    clean_desc = (description or "").strip()[:240]
    clean_fallback = (fallback_reply or "Aku di sini.").strip()[:300]
    sc_list = _normalize_canned_lines(stranger_canned)
    bc_list = _normalize_canned_lines(busy_canned)
    rc_list = _normalize_canned_lines(reminder_canned)
    ic_list = _normalize_canned_lines(idle_canned)
    now = utc_now_str()

    existing = await get_persona(clean_slug)
    if existing is None:
        return None

    conn = await get_db()
    try:
        cur = await conn.execute(
            """
            UPDATE personas
            SET display_name=?,
                avatar_emoji=?,
                description=?,
                owner_prompt=?,
                stranger_canned_json=?,
                busy_canned_json=?,
                reminder_canned_json=?,
                idle_canned_json=?,
                fallback_reply=?,
                updated_at=?
            WHERE slug=?
            """,
            (
                clean_name,
                clean_emoji,
                clean_desc,
                clean_prompt,
                json.dumps(sc_list, ensure_ascii=False),
                json.dumps(bc_list, ensure_ascii=False),
                json.dumps(rc_list, ensure_ascii=False),
                json.dumps(ic_list, ensure_ascii=False),
                clean_fallback,
                now,
                clean_slug,
            ),
        )
        if cur.rowcount == 0:
            await conn.rollback()
            return None
        await conn.commit()
    finally:
        await conn.close()

    await write_audit_log(
        actor=actor,
        event="persona_updated",
        ref_id=clean_slug,
        details={"display_name": clean_name},
    )
    return await get_persona(clean_slug)


async def set_active_persona(
    slug: str, actor: str = "owner"
) -> Optional[Dict[str, Any]]:
    clean_slug = (slug or "").strip().lower()
    if not clean_slug:
        return None
    now = utc_now_str()
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT slug FROM personas WHERE slug=?", (clean_slug,)
        ) as cur:
            if await cur.fetchone() is None:
                return None
        await conn.execute("BEGIN IMMEDIATE")
        await conn.execute("UPDATE personas SET is_active=0")
        await conn.execute(
            "UPDATE personas SET is_active=1, updated_at=? WHERE slug=?",
            (now, clean_slug),
        )
        await conn.commit()
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()

    await write_audit_log(
        actor=actor,
        event="persona_activated",
        ref_id=clean_slug,
        details={"slug": clean_slug},
    )
    return await get_persona(clean_slug)


async def delete_persona(
    slug: str, actor: str = "web_dashboard"
) -> Tuple[bool, str]:
    clean_slug = (slug or "").strip().lower()
    if clean_slug == "assistant":
        raise ValueError("Karakter default `assistant` tidak dapat dihapus (bisa diedit/reset).")

    conn = await get_db()
    was_active = False
    try:
        async with conn.execute(
            "SELECT is_active FROM personas WHERE slug=?", (clean_slug,)
        ) as cur:
            row = await cur.fetchone()
            if row is None:
                return False, f"Karakter `{clean_slug}` tidak ditemukan."
            was_active = bool(row["is_active"])

        await conn.execute("BEGIN IMMEDIATE")
        await conn.execute("DELETE FROM personas WHERE slug=?", (clean_slug,))
        if was_active:
            await conn.execute("UPDATE personas SET is_active=1 WHERE slug='assistant'")
        await conn.commit()
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()

    await write_audit_log(
        actor=actor,
        event="persona_deleted",
        ref_id=clean_slug,
        details={"reverted_to_default": was_active},
    )
    return True, f"Karakter `{clean_slug}` berhasil dihapus."


async def reset_builtin_persona(
    slug: str, actor: str = "web_dashboard"
) -> Optional[Dict[str, Any]]:
    from core.persona import BUILTIN_PERSONAS

    clean_slug = (slug or "").strip().lower()
    preset = BUILTIN_PERSONAS.get(clean_slug)
    if not preset:
        return None
    now = utc_now_str()
    conn = await get_db()
    try:
        cur = await conn.execute(
            """
            UPDATE personas
            SET display_name=?,
                avatar_emoji=?,
                description=?,
                owner_prompt=?,
                stranger_canned_json=?,
                busy_canned_json=?,
                reminder_canned_json=?,
                idle_canned_json=?,
                fallback_reply=?,
                updated_at=?
            WHERE slug=?
            """,
            (
                preset["display_name"],
                preset["avatar_emoji"],
                preset["description"],
                preset["owner_prompt"],
                json.dumps(preset["stranger_canned"], ensure_ascii=False),
                json.dumps(preset["busy_canned"], ensure_ascii=False),
                json.dumps(preset.get("reminder_canned", []), ensure_ascii=False),
                json.dumps(preset.get("idle_canned", []), ensure_ascii=False),
                preset["fallback_reply"],
                now,
                clean_slug,
            ),
        )
        if cur.rowcount == 0:
            await conn.rollback()
            return None
        await conn.commit()
    finally:
        await conn.close()

    await write_audit_log(
        actor=actor,
        event="persona_reset",
        ref_id=clean_slug,
        details={"slug": clean_slug},
    )
    return await get_persona(clean_slug)


# ==========================================
# MOBILE DEVICE TOKENS & NOTIFICATION TRIAGE
# ==========================================
async def issue_mobile_device_token(
    device_id: str,
    device_name: str,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> str:
    clean_dev = (device_id or "").strip()[:80] or f"android_{secrets.token_hex(4)}"
    clean_name = (device_name or "").strip()[:80] or "Android Device"
    raw_token = f"mpb_mob_{secrets.token_urlsafe(36)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = utc_now_str()

    conn = await get_db()
    try:
        await conn.execute(
            """
            INSERT INTO mobile_tokens (device_id, device_name, token_hash, created_at, last_seen_at, revoked_at)
            VALUES (?, ?, ?, ?, ?, NULL)
            ON CONFLICT(device_id) DO UPDATE SET
                device_name=excluded.device_name,
                token_hash=excluded.token_hash,
                created_at=excluded.created_at,
                last_seen_at=excluded.last_seen_at,
                revoked_at=NULL
            """,
            (clean_dev, clean_name, token_hash, now, now),
        )
        await conn.execute(
            """
            INSERT INTO principals (platform, external_id, global_owner_id, trust_level, verified_at)
            VALUES ('mobile', ?, ?, 'owner', ?)
            ON CONFLICT(platform, external_id) DO UPDATE SET
                global_owner_id=excluded.global_owner_id,
                trust_level='owner',
                verified_at=excluded.verified_at
            """,
            (clean_dev, global_owner_id, now),
        )
        await conn.commit()
    finally:
        await conn.close()
    await write_audit_log("system", "mobile_token_issued", clean_dev, {"device_name": clean_name})
    return raw_token


async def verify_mobile_bearer_token(raw_token: str) -> Optional[Dict[str, Any]]:
    clean = (raw_token or "").strip()
    if not clean:
        return None
    token_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    now = utc_now_str()
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT token_id, device_id, device_name, created_at FROM mobile_tokens WHERE token_hash=? AND revoked_at IS NULL",
            (token_hash,),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        await conn.execute("UPDATE mobile_tokens SET last_seen_at=? WHERE token_id=?", (now, row["token_id"]))
        await conn.commit()
        return dict(row)
    finally:
        await conn.close()


async def list_mobile_devices() -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT token_id, device_id, device_name, created_at, last_seen_at, revoked_at FROM mobile_tokens ORDER BY token_id DESC"
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()


async def revoke_mobile_device_token(device_id: str) -> bool:
    now = utc_now_str()
    conn = await get_db()
    try:
        cur = await conn.execute(
            "UPDATE mobile_tokens SET revoked_at=? WHERE device_id=? AND revoked_at IS NULL",
            (now, device_id),
        )
        await conn.commit()
        return cur.rowcount > 0
    finally:
        await conn.close()


async def store_mobile_notifications(device_id: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    now = utc_now_str()
    inserted: List[Dict[str, Any]] = []
    conn = await get_db()
    try:
        for item in items:
            pkg = str(item.get("package_name") or "").strip()[:120]
            app_lbl = str(item.get("app_label") or pkg or "Unknown").strip()[:80]
            title = str(item.get("title") or "").strip()[:200]
            body = str(item.get("body") or "").strip()[:1200]
            posted_ms = int(item.get("posted_at_ms") or int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000))
            if not pkg or (not title and not body):
                continue
            bucket = posted_ms // 180000
            raw_sig = f"{pkg}|{title}|{body}|{bucket}".encode("utf-8")
            post_hash = hashlib.sha256(raw_sig).hexdigest()
            cur = await conn.execute(
                """
                INSERT OR IGNORE INTO mobile_notifications
                (device_id, package_name, app_label, title, body, posted_at_ms, post_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (device_id, pkg, app_lbl, title, body, posted_ms, post_hash, now),
            )
            if cur.rowcount > 0:
                inserted.append(
                    {
                        "notif_id": cur.lastrowid,
                        "device_id": device_id,
                        "package_name": pkg,
                        "app_label": app_lbl,
                        "title": title,
                        "body": body,
                        "posted_at_ms": posted_ms,
                    }
                )
        await conn.commit()
    finally:
        await conn.close()
    return inserted


async def update_mobile_notification_triage(
    notif_id: int,
    priority: str,
    is_important: bool,
    summary: str,
    category: str = "general",
) -> None:
    now = utc_now_str()
    conn = await get_db()
    try:
        await conn.execute(
            """
            UPDATE mobile_notifications
            SET priority=?, is_important=?, summary=?, category=?, triaged_at=?
            WHERE notif_id=?
            """,
            (
                (priority or "normal")[:24],
                1 if is_important else 0,
                (summary or "")[:500],
                (category or "general")[:40],
                now,
                int(notif_id),
            ),
        )
        await conn.commit()
    finally:
        await conn.close()


async def list_mobile_notifications(
    only_important: bool = False,
    unsurfaced_only: bool = False,
    limit: int = 30,
) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 100))
    where = []
    if only_important:
        where.append("is_important=1")
    if unsurfaced_only:
        where.append("surfaced_to_user=0")
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    conn = await get_db()
    try:
        async with conn.execute(
            f"""
            SELECT notif_id, device_id, package_name, app_label, title, body, posted_at_ms,
                   priority, is_important, summary, category, triaged_at, surfaced_to_user, created_at
            FROM mobile_notifications
            {clause}
            ORDER BY posted_at_ms DESC, notif_id DESC
            LIMIT ?
            """,
            (limit,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()


async def mark_mobile_notifications_surfaced(notif_ids: List[int]) -> int:
    clean_ids = [int(i) for i in notif_ids if int(i) > 0]
    if not clean_ids:
        return 0
    placeholders = ",".join("?" for _ in clean_ids)
    conn = await get_db()
    try:
        cur = await conn.execute(
            f"UPDATE mobile_notifications SET surfaced_to_user=1 WHERE notif_id IN ({placeholders})",
            clean_ids,
        )
        await conn.commit()
        return cur.rowcount
    finally:
        await conn.close()


# ==========================================
# PROACTIVE AI CHECK-IN RULES CRUD
# ==========================================
def _deserialize_proactive_rule(row: Any) -> Dict[str, Any]:
    d = dict(row)
    try:
        w = json.loads(d.get("weekdays_json") or "[]")
        d["weekdays"] = sorted({int(x) for x in w if isinstance(x, int) or (str(x).isdigit() and 0 <= int(x) <= 6)})
    except Exception:
        d["weekdays"] = []
    d["include_briefing_card"] = bool(d.get("include_briefing_card"))
    d["enabled"] = bool(d.get("enabled"))
    d["is_builtin"] = bool(d.get("is_builtin"))
    d["popup_title"] = str(d.get("popup_title") or "").strip()
    return d


def _validate_proactive_rule_fields(
    trigger_type: str,
    time_hhmm: Optional[str],
    weekdays: Optional[List[int]],
    idle_hours: Optional[float],
    context_prompt: str,
) -> Dict[str, Any]:
    ttype = (trigger_type or "").strip().lower()
    if ttype not in ("schedule", "idle"):
        raise ValueError("trigger_type harus 'schedule' atau 'idle'.")
    ctx = (context_prompt or "").strip()
    if not ctx:
        raise ValueError("Konteks prompt LLM tidak boleh kosong.")

    clean_hhmm: Optional[str] = None
    clean_weekdays: List[int] = []
    clean_idle: Optional[float] = None

    if ttype == "schedule":
        raw_t = (time_hhmm or "").strip()
        if not raw_t or ":" not in raw_t:
            raise ValueError("Format jam harus HH:MM (contoh: 08:30).")
        parts = raw_t.split(":")
        if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
            raise ValueError("Format jam harus HH:MM.")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("Jam harus antara 00:00 sampai 23:59.")
        clean_hhmm = f"{hh:02d}:{mm:02d}"
        if weekdays:
            clean_weekdays = sorted({int(x) for x in weekdays if 0 <= int(x) <= 6})
    else:
        if idle_hours is None or float(idle_hours) <= 0:
            raise ValueError("idle_hours harus lebih dari 0.")
        clean_idle = round(float(idle_hours), 2)

    return {
        "trigger_type": ttype,
        "time_hhmm": clean_hhmm,
        "weekdays": clean_weekdays,
        "idle_hours": clean_idle,
        "context_prompt": ctx,
    }


async def list_proactive_rules() -> List[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute(
            """
            SELECT * FROM proactive_rules
            WHERE global_owner_id=?
            ORDER BY is_builtin DESC, rule_id ASC
            """,
            (GLOBAL_OWNER_ID,),
        ) as cur:
            return [_deserialize_proactive_rule(r) for r in await cur.fetchall()]
    finally:
        await conn.close()


async def get_proactive_rule(rule_id: int) -> Optional[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT * FROM proactive_rules WHERE rule_id=? AND global_owner_id=?",
            (int(rule_id), GLOBAL_OWNER_ID),
        ) as cur:
            row = await cur.fetchone()
            return _deserialize_proactive_rule(row) if row else None
    finally:
        await conn.close()


async def create_proactive_rule(
    name: str,
    trigger_type: str,
    context_prompt: str,
    time_hhmm: Optional[str] = None,
    weekdays: Optional[List[int]] = None,
    idle_hours: Optional[float] = None,
    include_briefing_card: bool = False,
    enabled: bool = True,
    popup_title: str = "",
) -> Dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Nama aturan check-in tidak boleh kosong.")
    clean_popup_title = (popup_title or "").strip()[:80]
    validated = _validate_proactive_rule_fields(
        trigger_type, time_hhmm, weekdays, idle_hours, context_prompt
    )
    now = utc_now_str()
    conn = await get_db()
    try:
        cur = await conn.execute(
            """
            INSERT INTO proactive_rules (
                global_owner_id, slug, name, trigger_type, time_hhmm, weekdays_json,
                idle_hours, context_prompt, include_briefing_card, enabled, is_builtin, created_at, popup_title
            )
            VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                GLOBAL_OWNER_ID,
                clean_name[:120],
                validated["trigger_type"],
                validated["time_hhmm"],
                json.dumps(validated["weekdays"]),
                validated["idle_hours"],
                validated["context_prompt"],
                1 if include_briefing_card else 0,
                1 if enabled else 0,
                now,
                clean_popup_title,
            ),
        )
        await conn.commit()
        rid = cur.lastrowid
    finally:
        await conn.close()
    res = await get_proactive_rule(int(rid))
    assert res is not None
    return res


async def toggle_proactive_rule(rule_id: int, enabled: Optional[bool] = None) -> Optional[Dict[str, Any]]:
    existing = await get_proactive_rule(rule_id)
    if not existing:
        return None
    new_val = (not existing["enabled"]) if enabled is None else bool(enabled)
    conn = await get_db()
    try:
        await conn.execute(
            "UPDATE proactive_rules SET enabled=? WHERE rule_id=? AND global_owner_id=?",
            (1 if new_val else 0, int(rule_id), GLOBAL_OWNER_ID),
        )
        await conn.commit()
    finally:
        await conn.close()
    return await get_proactive_rule(rule_id)


async def update_proactive_rule(
    rule_id: int,
    name: Optional[str] = None,
    trigger_type: Optional[str] = None,
    context_prompt: Optional[str] = None,
    time_hhmm: Optional[str] = None,
    weekdays: Optional[List[int]] = None,
    idle_hours: Optional[float] = None,
    include_briefing_card: Optional[bool] = None,
    enabled: Optional[bool] = None,
    popup_title: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    existing = await get_proactive_rule(rule_id)
    if not existing:
        return None
    new_name = (name if name is not None else existing["name"]).strip()[:120]
    if not new_name:
        raise ValueError("Nama aturan check-in tidak boleh kosong.")
    validated = _validate_proactive_rule_fields(
        trigger_type if trigger_type is not None else existing["trigger_type"],
        time_hhmm if time_hhmm is not None else existing.get("time_hhmm"),
        weekdays if weekdays is not None else existing.get("weekdays"),
        idle_hours if idle_hours is not None else existing.get("idle_hours"),
        context_prompt if context_prompt is not None else existing["context_prompt"],
    )
    new_brief = existing["include_briefing_card"] if include_briefing_card is None else bool(include_briefing_card)
    new_en = existing["enabled"] if enabled is None else bool(enabled)
    new_popup_title = (
        str(existing.get("popup_title") or "").strip()[:80]
        if popup_title is None
        else str(popup_title).strip()[:80]
    )
    conn = await get_db()
    try:
        await conn.execute(
            """
            UPDATE proactive_rules
            SET name=?, trigger_type=?, time_hhmm=?, weekdays_json=?, idle_hours=?,
                context_prompt=?, include_briefing_card=?, enabled=?, popup_title=?
            WHERE rule_id=? AND global_owner_id=?
            """,
            (
                new_name,
                validated["trigger_type"],
                validated["time_hhmm"],
                json.dumps(validated["weekdays"]),
                validated["idle_hours"],
                validated["context_prompt"],
                1 if new_brief else 0,
                1 if new_en else 0,
                new_popup_title,
                int(rule_id),
                GLOBAL_OWNER_ID,
            ),
        )
        await conn.commit()
    finally:
        await conn.close()
    return await get_proactive_rule(rule_id)


async def delete_proactive_rule(rule_id: int) -> bool:
    existing = await get_proactive_rule(rule_id)
    if not existing:
        return False
    conn = await get_db()
    try:
        cur = await conn.execute(
            "DELETE FROM proactive_rules WHERE rule_id=? AND global_owner_id=?",
            (int(rule_id), GLOBAL_OWNER_ID),
        )
        await conn.commit()
        return cur.rowcount > 0
    finally:
        await conn.close()


async def mark_proactive_rule_fired(rule_id: int, fired_at_utc: Optional[str] = None) -> None:
    ts = fired_at_utc or utc_now_str()
    conn = await get_db()
    try:
        await conn.execute(
            "UPDATE proactive_rules SET last_fired_at=? WHERE rule_id=? AND global_owner_id=?",
            (ts, int(rule_id), GLOBAL_OWNER_ID),
        )
        await conn.commit()
    finally:
        await conn.close()


DEFAULT_PROACTIVE_SETTINGS: Dict[str, Any] = {
    "quiet_enabled": False,
    "quiet_start": "23:00",
    "quiet_end": "06:00",
    "respect_sleep_mode": True,
}


def _valid_hhmm(val: Any, fallback: str) -> str:
    txt = str(val or "").strip()
    if len(txt) == 5 and txt[2] == ":":
        try:
            hh, mm = int(txt[:2]), int(txt[3:])
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                return f"{hh:02d}:{mm:02d}"
        except ValueError:
            pass
    return fallback


async def get_proactive_settings() -> Dict[str, Any]:
    raw = await get_state("proactive_settings", "")
    data = dict(DEFAULT_PROACTIVE_SETTINGS)
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data["quiet_enabled"] = bool(parsed.get("quiet_enabled", data["quiet_enabled"]))
                data["quiet_start"] = _valid_hhmm(parsed.get("quiet_start"), data["quiet_start"])
                data["quiet_end"] = _valid_hhmm(parsed.get("quiet_end"), data["quiet_end"])
                data["respect_sleep_mode"] = bool(parsed.get("respect_sleep_mode", data["respect_sleep_mode"]))
        except Exception:
            pass
    return data


async def update_proactive_settings(
    *,
    quiet_enabled: Optional[bool] = None,
    quiet_start: Optional[str] = None,
    quiet_end: Optional[str] = None,
    respect_sleep_mode: Optional[bool] = None,
) -> Dict[str, Any]:
    cur = await get_proactive_settings()
    if quiet_enabled is not None:
        cur["quiet_enabled"] = bool(quiet_enabled)
    if quiet_start is not None:
        validated = _valid_hhmm(quiet_start.strip(), "")
        if not validated:
            raise ValueError("Format jam mulai Quiet Hours harus HH:MM (contoh 23:00).")
        cur["quiet_start"] = validated
    if quiet_end is not None:
        validated = _valid_hhmm(quiet_end.strip(), "")
        if not validated:
            raise ValueError("Format jam selesai Quiet Hours harus HH:MM (contoh 06:00).")
        cur["quiet_end"] = validated
    if respect_sleep_mode is not None:
        cur["respect_sleep_mode"] = bool(respect_sleep_mode)
    await set_state("proactive_settings", json.dumps(cur, ensure_ascii=False))
    return cur


async def get_chat_clear_watermarks() -> Dict[str, int]:
    raw = await get_state("chat_clear_watermarks", "")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}
        out: Dict[str, int] = {}
        for k, v in parsed.items():
            try:
                iv = int(v)
                if iv > 0:
                    out[str(k).strip().lower() or "assistant"] = iv
            except Exception:
                pass
        return out
    except Exception:
        return {}


async def set_chat_clear_watermark(persona_slug: str, clear_before_id: int) -> Dict[str, int]:
    slug = (persona_slug or "assistant").strip().lower() or "assistant"
    cur = await get_chat_clear_watermarks()
    val = max(0, int(clear_before_id or 0))
    if val <= 0:
        cur.pop(slug, None)
    else:
        cur[slug] = val
    await set_state("chat_clear_watermarks", json.dumps(cur, ensure_ascii=False))
    return cur


# ==========================================
# FEATURE SETTINGS (bot_state backed)
# ==========================================
FEATURE_SETTINGS_DEFAULTS: Dict[str, Any] = {
    "clipboard_sync_enabled": True,
    "clipboard_history_limit": 50,
    "automations_enabled": True,
    "ui_sandbox_enabled": True,
    "ui_sandbox_default_theme": "auto",
    "ui_sandbox_allow_send": True,
}
_VALID_UI_THEMES = ("auto", "dark", "light")


def _parse_bool_state(raw: Optional[str], default: bool) -> bool:
    if raw is None or str(raw).strip() == "":
        return default
    val = str(raw).strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


def _clamp_clipboard_limit(val: Any, default: int = 50) -> int:
    try:
        n = int(val)
    except Exception:
        n = default
    return max(10, min(n, 100))


async def get_feature_settings() -> Dict[str, Any]:
    clip_en = await get_state("clipboard_sync_enabled", "1")
    clip_lim = await get_state("clipboard_history_limit", "50")
    auto_en = await get_state("automations_enabled", "1")
    ui_en = await get_state("ui_sandbox_enabled", "1")
    ui_theme = (await get_state("ui_sandbox_default_theme", "auto") or "auto").strip().lower()
    if ui_theme not in _VALID_UI_THEMES:
        ui_theme = "auto"
    ui_send = await get_state("ui_sandbox_allow_send", "1")
    return {
        "clipboard_sync_enabled": _parse_bool_state(clip_en, True),
        "clipboard_history_limit": _clamp_clipboard_limit(clip_lim, 50),
        "automations_enabled": _parse_bool_state(auto_en, True),
        "ui_sandbox_enabled": _parse_bool_state(ui_en, True),
        "ui_sandbox_default_theme": ui_theme,
        "ui_sandbox_allow_send": _parse_bool_state(ui_send, True),
    }


async def update_feature_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(patch, dict):
        raise ValueError("Patch feature settings harus berupa dict.")
    for bool_key in (
        "clipboard_sync_enabled",
        "automations_enabled",
        "ui_sandbox_enabled",
        "ui_sandbox_allow_send",
    ):
        if bool_key in patch and patch[bool_key] is not None:
            await set_state(bool_key, "1" if bool(patch[bool_key]) else "0")

    if "clipboard_history_limit" in patch and patch["clipboard_history_limit"] is not None:
        clamped = _clamp_clipboard_limit(patch["clipboard_history_limit"], 50)
        await set_state("clipboard_history_limit", str(clamped))

    if "ui_sandbox_default_theme" in patch and patch["ui_sandbox_default_theme"] is not None:
        theme = str(patch["ui_sandbox_default_theme"]).strip().lower()
        if theme not in _VALID_UI_THEMES:
            raise ValueError("ui_sandbox_default_theme harus 'auto', 'dark', atau 'light'.")
        await set_state("ui_sandbox_default_theme", theme)

    return await get_feature_settings()


# ==========================================
# UNIVERSAL CLIPBOARD SYNC
# ==========================================
def is_sensitive_clipboard_text(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return True
    if "-----BEGIN" in s and "PRIVATE KEY-----" in s:
        return True
    if re.fullmatch(r"\d{4,8}", s):
        return True
    if re.search(r"\b(otp|pin|cvv|password|passcode|token|secret)\b.{0,20}[:=]\s*\S+", s, re.I):
        return True
    if re.search(r"\b\d{13,19}\b", s) and re.search(r"\b(visa|mastercard|cvv|exp)\b", s, re.I):
        return True
    return False


async def save_clipboard_item(
    content: str,
    source_device: str = "web",
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> Dict[str, Any]:
    clean = str(content or "").strip()
    if not clean:
        raise ValueError("Clipboard kosong.")
    if len(clean) > 12000:
        clean = clean[:12000]
    if is_sensitive_clipboard_text(clean):
        raise ValueError("Konten clipboard terdeteksi sensitif (OTP/PIN/key/password) dan dilewati.")

    feats = await get_feature_settings()
    max_keep = _clamp_clipboard_limit(feats.get("clipboard_history_limit", 50), 50)

    c_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    src = (source_device or "unknown").strip()[:60] or "unknown"
    kind = (
        "url"
        if re.match(r"^https?://\S+$", clean)
        else (
            "code"
            if ("\n" in clean and any(k in clean for k in ("{", "def ", "import ", "SELECT ")))
            else "text"
        )
    )
    now = utc_now_str()

    conn = await get_db()
    try:
        async with conn.execute(
            "SELECT * FROM clipboard_items WHERE global_owner_id=? ORDER BY item_id DESC LIMIT 1",
            (global_owner_id,),
        ) as cur:
            latest = await cur.fetchone()
        if latest and latest["content_hash"] == c_hash:
            d = dict(latest)
            d["deduplicated"] = True
            return d

        cur = await conn.execute(
            '''
            INSERT INTO clipboard_items (global_owner_id, content, content_hash, source_device, content_kind, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ''',
            (global_owner_id, clean, c_hash, src, kind, now),
        )
        iid = int(cur.lastrowid)
        await conn.execute(
            '''
            DELETE FROM clipboard_items
            WHERE global_owner_id=? AND item_id NOT IN (
                SELECT item_id FROM clipboard_items WHERE global_owner_id=? ORDER BY item_id DESC LIMIT ?
            )
            ''',
            (global_owner_id, global_owner_id, max_keep),
        )
        await conn.commit()
        async with conn.execute("SELECT * FROM clipboard_items WHERE item_id=?", (iid,)) as rcur:
            res = dict(await rcur.fetchone())
    finally:
        await conn.close()
    res["deduplicated"] = False
    return res


async def list_clipboard_items(limit: int = 20, global_owner_id: str = GLOBAL_OWNER_ID) -> List[Dict[str, Any]]:
    feats = await get_feature_settings()
    max_keep = _clamp_clipboard_limit(feats.get("clipboard_history_limit", 50), 50)
    lim = max(1, min(int(limit), max_keep))
    conn = await get_db()
    try:
        async with conn.execute(
            '''
            SELECT item_id, content, content_hash, source_device, content_kind, created_at
            FROM clipboard_items WHERE global_owner_id=?
            ORDER BY item_id DESC LIMIT ?
            ''',
            (global_owner_id, lim),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()


async def clear_clipboard_items(global_owner_id: str = GLOBAL_OWNER_ID) -> int:
    conn = await get_db()
    try:
        cur = await conn.execute(
            "DELETE FROM clipboard_items WHERE global_owner_id=?",
            (global_owner_id,),
        )
        await conn.commit()
        return int(cur.rowcount or 0)
    finally:
        await conn.close()


# ==========================================
# EVENT-DRIVEN AUTOMATION RULES
# ==========================================
def _hydrate_automation_rule(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    try:
        out["condition"] = json.loads(out.get("condition_json") or "{}")
    except Exception:
        out["condition"] = {}
    try:
        out["delivery_targets"] = json.loads(out.get("delivery_targets_json") or "[]")
    except Exception:
        out["delivery_targets"] = ["desktop", "mobile"]
    out["enabled"] = bool(out.get("enabled"))
    return out


async def list_automation_rules(
    event_type: Optional[str] = None,
    enabled_only: bool = False,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> List[Dict[str, Any]]:
    clauses = ["global_owner_id=?"]
    params: List[Any] = [global_owner_id]
    if event_type:
        clauses.append("event_type=?")
        params.append(event_type)
    if enabled_only:
        clauses.append("enabled=1")
    where_sql = " AND ".join(clauses)
    conn = await get_db()
    try:
        async with conn.execute(
            f"SELECT * FROM automation_rules WHERE {where_sql} ORDER BY rule_id ASC",
            params,
        ) as cur:
            return [_hydrate_automation_rule(dict(r)) for r in await cur.fetchall()]
    finally:
        await conn.close()


async def create_automation_rule(
    *,
    name: str,
    event_type: str,
    condition: Dict[str, Any],
    action_mode: str = "notify",
    delivery_targets: Optional[List[str]] = None,
    cooldown_min: int = 15,
    enabled: bool = True,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> Dict[str, Any]:
    if event_type not in ("phone_notif", "email_important", "desktop_battery"):
        raise ValueError("event_type harus phone_notif, email_important, atau desktop_battery.")
    amode = action_mode if action_mode in ("notify", "ai_summarize") else "notify"
    targets = [t for t in (delivery_targets or ["desktop", "mobile"]) if t in ("desktop", "mobile", "telegram", "discord")] or ["desktop"]
    cd = max(1, min(int(cooldown_min), 1440))
    clean_name = (name or "").strip()[:120]
    if not clean_name:
        raise ValueError("Nama aturan automasi wajib diisi.")
    now = utc_now_str()
    conn = await get_db()
    try:
        cur = await conn.execute(
            '''
            INSERT INTO automation_rules (
                global_owner_id, name, event_type, condition_json, action_mode,
                delivery_targets_json, cooldown_min, enabled, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                global_owner_id, clean_name, event_type,
                json.dumps(condition or {}, ensure_ascii=False),
                amode, json.dumps(targets), cd, 1 if enabled else 0, now,
            ),
        )
        rid = int(cur.lastrowid)
        await conn.commit()
        async with conn.execute("SELECT * FROM automation_rules WHERE rule_id=?", (rid,)) as rcur:
            return _hydrate_automation_rule(dict(await rcur.fetchone()))
    finally:
        await conn.close()


async def toggle_automation_rule(rule_id: int, enabled: bool, global_owner_id: str = GLOBAL_OWNER_ID) -> Optional[Dict[str, Any]]:
    conn = await get_db()
    try:
        await conn.execute(
            "UPDATE automation_rules SET enabled=? WHERE rule_id=? AND global_owner_id=?",
            (1 if enabled else 0, int(rule_id), global_owner_id),
        )
        await conn.commit()
        async with conn.execute(
            "SELECT * FROM automation_rules WHERE rule_id=? AND global_owner_id=?",
            (int(rule_id), global_owner_id),
        ) as cur:
            row = await cur.fetchone()
            return _hydrate_automation_rule(dict(row)) if row else None
    finally:
        await conn.close()


async def delete_automation_rule(rule_id: int, global_owner_id: str = GLOBAL_OWNER_ID) -> bool:
    conn = await get_db()
    try:
        cur = await conn.execute(
            "DELETE FROM automation_rules WHERE rule_id=? AND global_owner_id=?",
            (int(rule_id), global_owner_id),
        )
        await conn.commit()
        return cur.rowcount > 0
    finally:
        await conn.close()


async def mark_automation_triggered(rule_id: int, global_owner_id: str = GLOBAL_OWNER_ID):
    conn = await get_db()
    try:
        await conn.execute(
            "UPDATE automation_rules SET last_triggered_at=? WHERE rule_id=? AND global_owner_id=?",
            (utc_now_str(), int(rule_id), global_owner_id),
        )
        await conn.commit()
    finally:
        await conn.close()


# ==========================================
# INTERACTIVE UI WIDGETS (<ui-widget>)
# ==========================================
async def save_ui_widgets_for_message(
    message_id: Optional[int],
    widgets: List[Dict[str, Any]],
    persona_slug: str = "assistant",
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> List[Dict[str, Any]]:
    if not widgets:
        return []
    now = utc_now_str()
    clean_persona = (persona_slug or "assistant").strip().lower() or "assistant"
    conn = await get_db()
    try:
        for w in widgets:
            await conn.execute(
                """
                INSERT OR REPLACE INTO ui_widgets (
                    widget_id, message_id, global_owner_id, persona_slug,
                    title, height, html_content, content_bytes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    w["widget_id"],
                    int(message_id) if message_id else None,
                    global_owner_id,
                    clean_persona,
                    w["title"],
                    int(w["height"]),
                    w["html"],
                    int(w["content_bytes"]),
                    now,
                ),
            )
        await conn.commit()
    finally:
        await conn.close()
    return widgets


async def get_ui_widget(
    widget_id: str,
    global_owner_id: str = GLOBAL_OWNER_ID,
) -> Optional[Dict[str, Any]]:
    conn = await get_db()
    try:
        async with conn.execute(
            """
            SELECT widget_id, message_id, persona_slug, title, height, html_content, content_bytes, created_at
            FROM ui_widgets
            WHERE widget_id=? AND global_owner_id=?
            """,
            (widget_id.strip(), global_owner_id),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None
    finally:
        await conn.close()
