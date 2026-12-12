"""Persistent state for deduplication of tickets and notifications."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import List, Optional


class StateStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)) or ".", exist_ok=True)
        self._init()

    def _init(self):
        with self._conn() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS secrets (
                    uid TEXT PRIMARY KEY,
                    ticket_id TEXT,
                    ticket_raised_at TEXT,
                    notified_thresholds TEXT NOT NULL DEFAULT '[]',
                    rotation_done INTEGER NOT NULL DEFAULT 0,
                    new_secret_id TEXT,
                    rotated_at TEXT
                )
            """)
            c.commit()
            # migrate older dbs
            cols = [r[1] for r in c.execute("PRAGMA table_info(secrets)").fetchall()]
            for col, ddl in (("rotation_done", "INTEGER NOT NULL DEFAULT 0"),
                             ("new_secret_id", "TEXT"),
                             ("rotated_at", "TEXT")):
                if col not in cols:
                    c.execute(f"ALTER TABLE secrets ADD COLUMN {col} {ddl}")
            c.commit()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def get_notified(self, uid: str) -> List[int]:
        with self._conn() as c:
            row = c.execute(
                "SELECT notified_thresholds FROM secrets WHERE uid=?", (uid,)
            ).fetchone()
            if not row:
                return []
            try:
                return json.loads(row[0] or "[]")
            except json.JSONDecodeError:
                return []

    def record_notification(self, uid: str, thresholds: List[int]):
        cur = self.get_notified(uid)
        merged = sorted(set(cur) | set(thresholds))
        with self._conn() as c:
            c.execute(
                """INSERT INTO secrets (uid, notified_thresholds)
                   VALUES (?, ?)
                   ON CONFLICT(uid) DO UPDATE SET notified_thresholds=excluded.notified_thresholds""",
                (uid, json.dumps(merged)),
            )
            c.commit()

    def ticket_raised(self, uid: str) -> bool:
        with self._conn() as c:
            row = c.execute(
                "SELECT ticket_id FROM secrets WHERE uid=?", (uid,)
            ).fetchone()
            return bool(row and row[0])

    def get_ticket_id(self, uid: str) -> Optional[str]:
        with self._conn() as c:
            row = c.execute(
                "SELECT ticket_id FROM secrets WHERE uid=?", (uid,)
            ).fetchone()
            return row[0] if row else None

    def record_ticket(self, uid: str, ticket_id: str):
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as c:
            c.execute(
                """INSERT INTO secrets (uid, ticket_id, ticket_raised_at, notified_thresholds)
                   VALUES (?, ?, ?, '[]')
                   ON CONFLICT(uid) DO UPDATE SET
                       ticket_id=COALESCE(secrets.ticket_id, excluded.ticket_id),
                       ticket_raised_at=COALESCE(secrets.ticket_raised_at, excluded.ticket_raised_at)""",
                (uid, ticket_id, now),
            )
            c.commit()

    def all_uids(self) -> List[str]:
        with self._conn() as c:
            return [r[0] for r in c.execute("SELECT uid FROM secrets").fetchall()]

    def rotation_done(self, uid: str) -> bool:
        with self._conn() as c:
            row = c.execute("SELECT rotation_done FROM secrets WHERE uid=?", (uid,)).fetchone()
            return bool(row and row[0])

    def record_rotation(self, uid: str, new_secret_id: str):
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as c:
            c.execute(
                """INSERT INTO secrets (uid, rotation_done, new_secret_id, rotated_at, notified_thresholds)
                   VALUES (?, 1, ?, ?, '[]')
                   ON CONFLICT(uid) DO UPDATE SET
                       rotation_done=1,
                       new_secret_id=excluded.new_secret_id,
                       rotated_at=excluded.rotated_at""",
                (uid, new_secret_id, now),
            )
            c.commit()


class AzureTableStateStore:
    """State store backed by Azure Table Storage (for Azure Functions / serverless)."""

    def __init__(self, connection_string: str, table_name: str = "SecretExpiryState"):
        from azure.data.tables import TableServiceClient
        self.table_name = table_name
        svc = TableServiceClient.from_connection_string(connection_string)
        try:
            svc.create_table(table_name)
        except Exception:
            pass
        self.client = svc.get_table_client(table_name)

    def _get(self, uid: str):
        try:
            return self.client.get_entity(partition_key="secret", row_key=uid)
        except Exception:
            return None

    def get_notified(self, uid: str) -> List[int]:
        e = self._get(uid)
        if not e:
            return []
        try:
            return json.loads(e.get("notified", "[]"))
        except Exception:
            return []

    def record_notification(self, uid: str, thresholds: List[int]):
        e = self._get(uid) or {"PartitionKey": "secret", "RowKey": uid, "notified": "[]"}
        cur = json.loads(e.get("notified", "[]"))
        merged = sorted(set(cur) | set(thresholds))
        e["notified"] = json.dumps(merged)
        self.client.upsert_entity(e)

    def ticket_raised(self, uid: str) -> bool:
        e = self._get(uid)
        return bool(e and e.get("ticket_id"))

    def get_ticket_id(self, uid: str) -> Optional[str]:
        e = self._get(uid)
        return e.get("ticket_id") if e else None

    def record_ticket(self, uid: str, ticket_id: str):
        e = self._get(uid) or {"PartitionKey": "secret", "RowKey": uid, "notified": "[]"}
        if not e.get("ticket_id"):
            e["ticket_id"] = ticket_id
            from datetime import datetime, timezone
            e["ticket_raised_at"] = datetime.now(timezone.utc).isoformat()
        self.client.upsert_entity(e)

    def all_uids(self) -> List[str]:
        return [e["RowKey"] for e in self.client.list_entities()]

    def rotation_done(self, uid: str) -> bool:
        e = self._get(uid)
        return bool(e and e.get("rotation_done"))

    def record_rotation(self, uid: str, new_secret_id: str):
        e = self._get(uid) or {"PartitionKey": "secret", "RowKey": uid, "notified": "[]"}
        e["rotation_done"] = True
        e["new_secret_id"] = new_secret_id
        from datetime import datetime, timezone
        e["rotated_at"] = datetime.now(timezone.utc).isoformat()
        self.client.upsert_entity(e)


def build_state_store(cfg: dict):
    st = cfg.get("state", {}) or {}
    backend = (st.get("backend") or "sqlite").lower()
    if backend == "azure_table":
        conn = st.get("connection_string") or os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
        if not conn:
            raise RuntimeError("Azure Table state requires AZURE_STORAGE_CONNECTION_STRING")
        return AzureTableStateStore(conn, st.get("table_name", "SecretExpiryState"))
    return StateStore(st.get("db_path", "./data/state.db"))