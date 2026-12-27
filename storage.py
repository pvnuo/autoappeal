"""Single-instance durable queue, independent cases and screenshot expiry."""

import hashlib
import json
import secrets
import sqlite3
import time
from pathlib import Path

from appeal import KINDS, Problem, now


class DB:
    def __init__(self, path):
        root = Path(path)
        root.mkdir(exist_ok=True, parents=True)
        self.db = sqlite3.connect(root / "desk.sqlite3")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          PRAGMA journal_mode=WAL;
          PRAGMA foreign_keys=ON;
          PRAGMA secure_delete=ON;
          PRAGMA busy_timeout=4000;
          CREATE TABLE IF NOT EXISTS cases (
             id TEXT PRIMARY KEY, owner INTEGER, name TEXT, body TEXT, UNIQUE(owner,name));
          CREATE TABLE IF NOT EXISTS state (owner INTEGER PRIMARY KEY, cid TEXT, prompt TEXT);
          CREATE TABLE IF NOT EXISTS evidence (
             id INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT REFERENCES cases(id) ON DELETE CASCADE,
             kind TEXT, added INTEGER, digest TEXT, data BLOB, UNIQUE(cid,digest));
          CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
          CREATE TABLE IF NOT EXISTS outbox (
             id INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT REFERENCES cases(id) ON DELETE CASCADE,
             message TEXT);
        """)

    def kv(self, k, value=None):
        if value is not None:
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO kv VALUES (?,?)", (k, str(value))
                )
        x = self.db.execute("SELECT value FROM kv WHERE key=?", (k,)).fetchone()
        return x[0] if x else ""

    def all(self, owner=None):
        return [
            json.loads(i[0])
            for i in self.db.execute(
                "SELECT body FROM cases WHERE ? IS NULL OR owner=? ORDER BY rowid DESC",
                (owner, owner),
            )
        ]

    def current(self, owner):
        x = self.db.execute(
            "SELECT cid,prompt FROM state WHERE owner=?", (owner,)
        ).fetchone()
        return (x[0], x[1]) if x else (None, None)

    def get(self, owner, cid=None):
        cid = cid or self.current(owner)[0]
        x = self.db.execute(
            "SELECT body FROM cases WHERE id=? AND owner=?", (cid, owner)
        ).fetchone()
        if not x:
            raise Problem("Select a case first. Send @username or tap /cases.")
        return json.loads(x[0])

    def select(self, c, prompt=None):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO state VALUES (?,?,?)",
                (c["owner"], c["id"], prompt),
            )

    def open(self, owner, user):
        x = self.db.execute(
            "SELECT body FROM cases WHERE owner=? AND name=?", (owner, user)
        ).fetchone()
        if x:
            c = json.loads(x[0])
        else:
            c = dict(
                id=secrets.token_hex(5),
                owner=owner,
                user=user,
                created=now().isoformat(),
                stage="draft",
                revision=0,
            )
            self.save(c)
        self.select(c)
        return c

    def _save(self, c):
        if c.get("ticket"):
            if any(
                k["id"] != c["id"] and k.get("ticket") == c["ticket"]
                for k in self.all(c["owner"])
            ):
                raise Problem(
                    "That Meta ticket already belongs to a different case. Verify the account first."
                )
        self.db.execute(
            "INSERT INTO cases VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
            (c["id"], c["owner"], c["user"], json.dumps(c, ensure_ascii=False)),
        )

    def save(self, c, notification=None):
        with self.db:
            self._save(c)
            if notification:
                self.db.execute(
                    "INSERT INTO outbox(cid,message) VALUES(?,?)",
                    (c["id"], notification),
                )

    def remove(self, c):
        with self.db:
            self.db.execute(
                "DELETE FROM state WHERE owner=? AND cid=?", (c["owner"], c["id"])
            )
            self.db.execute(
                "DELETE FROM cases WHERE id=? AND owner=?", (c["id"], c["owner"])
            )

    def pics(self, c, full=False):
        cols = "id,kind,added" + (",data" if full else "")
        return [
            dict(x)
            for x in self.db.execute(
                f"SELECT {cols} FROM evidence WHERE cid=? ORDER BY id", (c["id"],)
            )
        ]

    def attach(self, c, encoded, ocr, force=None):
        kind, values, seen = ocr
        if kind == "gac":
            raise Problem(
                "This looks like a GAC receipt. Use /filed with the actual filing time to start monitoring."
            )
        if seen and seen != {c["user"]}:
            raise Problem(
                "This screenshot appears to name another profile. Check the username and use a clearer screenshot."
            )
        if values.get("ticket") and c.get("ticket") and values["ticket"] != c["ticket"]:
            raise Problem(
                "This ticket differs from the saved one. Check the original. No image was saved."
            )
        kind = force or kind
        if kind not in KINDS:
            raise Problem(
                "I couldn't classify this screenshot. Resend it with caption receipt, complaint, reply or notice."
            )
        sha = hashlib.sha256(encoded).hexdigest()
        if self.db.execute(
            "SELECT id FROM evidence WHERE cid=? AND digest=?", (c["id"], sha)
        ).fetchone():
            return "Already saved"
        if len(self.pics(c)) >= 14:
            raise Problem(
                "14 screenshots already saved. Remove repeated pages with /images."
            )
        updated = c.copy()
        conflicts = []
        for k, v in values.items():
            if not updated.get(k) or (
                k == "policy" and updated[k] == "Community Standards"
            ):
                updated[k] = v
            elif updated[k] != v and v != "Community Standards":
                conflicts.append(k)
        if updated.get("response") == "none" and kind == "reply":
            updated.pop("response")
            conflicts.append("response")
        if (
            updated.get("reply")
            and updated.get("complaint")
            and updated["reply"] < updated["complaint"]
        ):
            for k in ("complaint", "reply"):
                if k not in c:
                    updated.pop(k, None)
            conflicts.append("dates")
        updated["revision"] += 1
        with self.db:
            self.db.execute(
                "INSERT INTO evidence(cid,kind,added,digest,data) VALUES(?,?,?,?,?)",
                (c["id"], kind, int(time.time()), sha, encoded),
            )
            self._save(updated)
        c.update(updated)
        return kind.title() + (" • check " + ", ".join(conflicts) if conflicts else "")

    def change_pic(self, c, num, kind):
        if kind not in KINDS + ("delete",):
            raise Problem("Choose receipt, complaint, reply, notice or delete.")
        with self.db:
            if kind == "delete":
                cur = self.db.execute(
                    "DELETE FROM evidence WHERE cid=? AND id=?", (c["id"], num)
                )
            else:
                cur = self.db.execute(
                    "UPDATE evidence SET kind=? WHERE cid=? AND id=?",
                    (kind, c["id"], num),
                )
            if not cur.rowcount:
                raise Problem("Image not found in this case.")
            c["revision"] += 1
            self._save(c)

    def expire(self, days):
        with self.db:
            cutoff = int(time.time()) - days * 86400
            expired = self.db.execute(
                "SELECT DISTINCT cid FROM evidence WHERE added<?", (cutoff,)
            ).fetchall()
            for row in expired:
                c = json.loads(
                    self.db.execute(
                        "SELECT body FROM cases WHERE id=?", (row[0],)
                    ).fetchone()[0]
                )
                c["revision"] += 1
                self._save(c)
            self.db.execute("DELETE FROM evidence WHERE added<?", (cutoff,))
        self.db.execute("PRAGMA wal_checkpoint(PASSIVE)")
