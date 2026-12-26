# -*- coding: utf-8 -*-
"""本地 SQLite 存储，敏感字段 Fernet 加密。数据目录：~/.mailbox-manager/"""
import os
import sqlite3
import threading
import time

from cryptography.fernet import Fernet

from backend.codes import extract_code

APP_DIR = os.environ.get("MAILBOX_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".mailbox-manager")
os.makedirs(APP_DIR, exist_ok=True)
DB_PATH = os.path.join(APP_DIR, "mailbox.db")
KEY_PATH = os.path.join(APP_DIR, "key.bin")


def _load_key() -> bytes:
    if os.path.exists(KEY_PATH):
        with open(KEY_PATH, "rb") as f:
            return f.read()
    key = Fernet.generate_key()
    with open(KEY_PATH, "wb") as f:
        f.write(key)
    try:
        os.chmod(KEY_PATH, 0o600)
    except OSError:
        pass
    return key


class Database:
    def __init__(self):
        self.fernet = Fernet(_load_key())
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    # ---------- 基础 ----------
    def enc(self, s: str) -> str:
        return self.fernet.encrypt(s.encode()).decode() if s else ""

    def dec(self, s: str) -> str:
        if not s:
            return ""
        try:
            return self.fernet.decrypt(s.encode()).decode()
        except Exception:
            return ""

    def _init_schema(self):
        with self.lock:
            c = self.conn
            c.execute(
                """CREATE TABLE IF NOT EXISTS accounts(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE NOT NULL,
                    type TEXT NOT NULL,
                    password_enc TEXT DEFAULT '',
                    ck_enc TEXT DEFAULT '',
                    refresh_token_enc TEXT DEFAULT '',
                    access_token_enc TEXT DEFAULT '',
                    token_expiry INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'new',
                    status_msg TEXT DEFAULT '',
                    last_code TEXT DEFAULT '',
                    last_code_time TEXT DEFAULT '',
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                )"""
            )
            # 旧库迁移：补 client_id 列（每账号可带自己的应用 client_id）
            cols = [r["name"] for r in c.execute("PRAGMA table_info(accounts)").fetchall()]
            if "client_id" not in cols:
                c.execute("ALTER TABLE accounts ADD COLUMN client_id TEXT DEFAULT ''")
            c.execute(
                """CREATE TABLE IF NOT EXISTS mails(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL,
                    subject TEXT, sender TEXT,
                    received_at TEXT, preview TEXT,
                    code TEXT DEFAULT '',
                    fetched_at TEXT DEFAULT (datetime('now','localtime'))
                )"""
            )
            c.commit()

    # ---------- 账号 ----------
    def add_account(self, email: str, mtype: str, password: str, ck: str,
                    refresh_token: str, client_id: str = "") -> bool:
        try:
            with self.lock:
                self.conn.execute(
                    "INSERT INTO accounts(email,type,password_enc,ck_enc,refresh_token_enc,client_id) "
                    "VALUES(?,?,?,?,?,?)",
                    (email, mtype, self.enc(password), self.enc(ck), self.enc(refresh_token), client_id),
                )
                self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def _row_to_dict(self, row, full: bool) -> dict:
        d = dict(row)
        if full:
            d["password"] = self.dec(d.pop("password_enc", ""))
            d["ck"] = self.dec(d.pop("ck_enc", ""))
            d["refresh_token"] = self.dec(d.pop("refresh_token_enc", ""))
            d["access_token"] = self.dec(d.pop("access_token_enc", ""))
        else:
            d.pop("password_enc", None)
            d.pop("ck_enc", None)
            d.pop("refresh_token_enc", None)
            d.pop("access_token_enc", None)
        return d

    def list_accounts(self) -> list:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM accounts ORDER BY id DESC").fetchall()
        return [self._row_to_dict(r, full=False) for r in rows]

    def get_accounts(self, ids=None) -> list:
        """ids=None 取全部；ids=[] 显式取空；ids=[...] 按 id 过滤"""
        with self.lock:
            if ids is None:
                rows = self.conn.execute("SELECT * FROM accounts").fetchall()
            elif not ids:
                rows = []
            else:
                q = ",".join("?" * len(ids))
                rows = self.conn.execute(f"SELECT * FROM accounts WHERE id IN ({q})", ids).fetchall()
        return [self._row_to_dict(r, full=True) for r in rows]

    def get_by_email(self, email: str):
        with self.lock:
            row = self.conn.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
        return self._row_to_dict(row, full=True) if row else None

    def delete_accounts(self, ids: list):
        with self.lock:
            q = ",".join("?" * len(ids))
            self.conn.execute(f"DELETE FROM accounts WHERE id IN ({q})", ids)
            self.conn.execute(f"DELETE FROM mails WHERE account_id IN ({q})", ids)
            self.conn.commit()

    def set_status(self, account_id: int, status: str, msg: str = ""):
        with self.lock:
            self.conn.execute(
                "UPDATE accounts SET status=?, status_msg=? WHERE id=?", (status, msg[:200], account_id)
            )
            self.conn.commit()

    def update_tokens(self, account_id: int, access_token: str, refresh_token: str, expires_in: int):
        with self.lock:
            self.conn.execute(
                "UPDATE accounts SET access_token_enc=?, refresh_token_enc=?, token_expiry=? WHERE id=?",
                (self.enc(access_token), self.enc(refresh_token), int(time.time() + expires_in), account_id),
            )
            self.conn.commit()

    def set_last_code(self, account_id: int, code: str):
        with self.lock:
            self.conn.execute(
                "UPDATE accounts SET last_code=?, last_code_time=datetime('now','localtime') WHERE id=?",
                (code, account_id),
            )
            self.conn.commit()

    # ---------- 邮件 ----------
    def save_mails(self, account_id: int, mails: list):
        with self.lock:
            self.conn.execute("DELETE FROM mails WHERE account_id=?", (account_id,))
            for m in mails:
                code = extract_code(m.get("subject", ""), m.get("preview", ""))
                self.conn.execute(
                    "INSERT INTO mails(account_id,subject,sender,received_at,preview,code) VALUES(?,?,?,?,?,?)",
                    (account_id, m.get("subject", ""), m.get("sender", ""), m.get("received_at", ""),
                     m.get("preview", ""), code),
                )
            self.conn.commit()

    def list_mails(self, account_id: int = None, limit: int = 100) -> list:
        with self.lock:
            if account_id:
                rows = self.conn.execute(
                    "SELECT m.*, a.email FROM mails m JOIN accounts a ON a.id=m.account_id "
                    "WHERE m.account_id=? ORDER BY m.id DESC LIMIT ?",
                    (account_id, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT m.*, a.email FROM mails m JOIN accounts a ON a.id=m.account_id "
                    "ORDER BY m.id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]
