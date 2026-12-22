"""Local SQLite queue. A read of a missing database creates no files."""

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from insung import InsungError

STATUSES = ("proposed", "approved", "rejected", "posted", "failed", "skipped")
SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    source_key TEXT UNIQUE NOT NULL,
    target_url TEXT NOT NULL DEFAULT '',
    target_title TEXT NOT NULL DEFAULT '',
    target_text TEXT NOT NULL DEFAULT '',
    draft TEXT NOT NULL,
    persona TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'proposed',
    dry_run INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    posted_at TEXT,
    result TEXT NOT NULL DEFAULT ''
)
"""


def resolve_state(explicit):
    if explicit:
        return Path(explicit).expanduser()
    env = (os.environ.get("INSUNG_STATE_DIR") or "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".insung"


def clock(now=None):
    if now is None:
        moment = datetime.now(timezone.utc)
    elif isinstance(now, datetime):
        moment = now
    elif isinstance(now, str):
        text = now.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            raise InsungError("시각 값이 잘못되었습니다.")
    else:
        raise InsungError("시각 값이 잘못되었습니다.")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0)


def iso(moment):
    return clock(moment).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize(text):
    return " ".join((text or "").split())


def source_key(kind, url, text):
    raw = "%s|%s|%s" % (kind, (url or "").strip(), normalize(text))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return "%s:%s" % (kind, digest)


def _chmod(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


class Queue:
    def __init__(self, state):
        self.directory = Path(state)
        self.path = self.directory / "queue.sqlite3"

    def exists(self):
        return self.path.is_file()

    def _connect(self):
        conn = sqlite3.connect(str(self.path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        return conn

    def ensure(self):
        directory = self.directory
        if directory.exists() and not directory.is_dir():
            raise InsungError("상태 경로가 디렉터리가 아닙니다: %s" % directory)
        if not directory.exists():
            directory.mkdir(parents=True, exist_ok=True)
            _chmod(directory, 0o700)
        conn = self._connect()
        try:
            conn.execute(SCHEMA)
        finally:
            conn.close()
        _chmod(self.path, 0o600)

    def _read(self):
        if not self.exists():
            return None
        return self._connect()

    def add_many(self, rows):
        if not rows:
            return []
        self.ensure()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                saved = [self._insert(conn, row) for row in rows]
            except Exception:
                conn.rollback()
                raise
            conn.commit()
            return saved
        finally:
            conn.close()

    def _insert(self, conn, row):
        found = conn.execute(
            "SELECT id FROM items WHERE source_key = ?",
            (row["source_key"],),
        ).fetchone()
        if found is not None:
            return {"id": found["id"], "created": False}
        try:
            cur = conn.execute(
                """
                INSERT INTO items (
                    kind, source_key, target_url, target_title, target_text,
                    draft, persona, status, dry_run, created_at, result
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'proposed', ?, ?, '')
                """,
                (
                    row["kind"],
                    row["source_key"],
                    row["target_url"],
                    row["target_title"],
                    row["target_text"],
                    row["draft"],
                    row["persona"],
                    1 if row["dry_run"] else 0,
                    row["created_at"],
                ),
            )
        except sqlite3.IntegrityError:
            found = conn.execute(
                "SELECT id FROM items WHERE source_key = ?",
                (row["source_key"],),
            ).fetchone()
            if found is None:
                raise
            return {"id": found["id"], "created": False}
        return {"id": cur.lastrowid, "created": True}

    def list_items(self, status):
        if status == "all":
            query, args = "SELECT * FROM items ORDER BY id ASC", ()
        elif status == "open":
            query = (
                "SELECT * FROM items WHERE status IN ('proposed', 'approved') "
                "ORDER BY id ASC"
            )
            args = ()
        elif status in STATUSES:
            query, args = "SELECT * FROM items WHERE status = ? ORDER BY id ASC", (status,)
        else:
            raise InsungError("알 수 없는 상태입니다: %s" % status)
        conn = self._read()
        if conn is None:
            return []
        try:
            return [dict(row) for row in conn.execute(query, args)]
        finally:
            conn.close()

    def counts(self):
        data = {name: 0 for name in STATUSES}
        conn = self._read()
        if conn is None:
            data["queued"] = 0
            return data
        try:
            for name, count in conn.execute(
                "SELECT status, COUNT(*) FROM items GROUP BY status"
            ):
                if name in data:
                    data[name] = count
        finally:
            conn.close()
        data["queued"] = data["proposed"] + data["approved"]
        return data

    def decide(self, ids, new_status, now):
        if new_status not in ("approved", "rejected"):
            raise InsungError("알 수 없는 결정입니다.")
        seen = []
        for item_id in ids:
            if item_id not in seen:
                seen.append(item_id)
        if not seen:
            raise InsungError("항목 번호가 없습니다.")
        if not self.exists():
            raise InsungError("없는 항목입니다: %s" % seen[0])
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                updated, skipped = self._decide_locked(conn, seen, new_status, now)
            except Exception:
                conn.rollback()
                raise
            conn.commit()
            return {"updated": updated, "skipped": skipped}
        finally:
            conn.close()

    def _decide_locked(self, conn, seen, new_status, now):
        found = {}
        for item_id in seen:
            row = conn.execute(
                "SELECT status FROM items WHERE id = ?",
                (item_id,),
            ).fetchone()
            if row is None:
                raise InsungError("없는 항목입니다: %s" % item_id)
            found[item_id] = row["status"]
        updated = []
        skipped = []
        for item_id in seen:
            status = found[item_id]
            if new_status == "approved" and status == "approved":
                skipped.append(item_id)
                continue
            if status != "proposed":
                raise InsungError("바꿀 수 없는 항목입니다: #%s (%s)" % (item_id, status))
            updated.append(item_id)
        stamp = iso(now)
        for item_id in updated:
            conn.execute(
                """
                UPDATE items SET status = ?, decided_at = ?
                WHERE id = ? AND status = 'proposed'
                """,
                (new_status, stamp, item_id),
            )
            changed = conn.execute("SELECT changes()").fetchone()[0]
            if changed != 1:
                raise InsungError("항목 상태를 바꾸지 못했습니다: #%s" % item_id)
        return updated, skipped

    def approved_items(self):
        conn = self._read()
        if conn is None:
            return []
        try:
            rows = conn.execute(
                """
                SELECT * FROM items
                WHERE status = 'approved'
                ORDER BY decided_at ASC, id ASC
                """
            )
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def count_posted_since(self, since_iso):
        conn = self._read()
        if conn is None:
            return 0
        try:
            row = conn.execute(
                """
                SELECT COUNT(*) FROM items
                WHERE status = 'posted' AND posted_at >= ?
                """,
                (since_iso,),
            ).fetchone()
            return int(row[0])
        finally:
            conn.close()

    def mark(self, item_id, status, now_iso, result):
        if not self.exists():
            raise InsungError("없는 항목입니다: %s" % item_id)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if status == "posted":
                    conn.execute(
                        """
                        UPDATE items
                        SET status = 'posted', posted_at = ?, result = ?
                        WHERE id = ? AND status = 'approved'
                        """,
                        (now_iso, result, item_id),
                    )
                elif status == "failed":
                    conn.execute(
                        """
                        UPDATE items SET status = 'failed', result = ?
                        WHERE id = ? AND status = 'approved'
                        """,
                        (result, item_id),
                    )
                else:
                    raise InsungError("알 수 없는 상태입니다: %s" % status)
                changed = conn.execute("SELECT changes()").fetchone()[0]
                if changed != 1:
                    raise InsungError("항목 상태를 바꾸지 못했습니다: #%s" % item_id)
            except Exception:
                conn.rollback()
                raise
            conn.commit()
        finally:
            conn.close()


def append_ledger(state, record):
    path = Path(state) / "ledger.jsonl"
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    fd = os.open(str(path), os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    _chmod(path, 0o600)
