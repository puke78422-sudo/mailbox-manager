#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""邮箱管家 — pywebview 桌面应用（Windows Edge WebView2 / macOS WKWebView 双端）
功能：账号管理（Outlook refresh_token / 163 密码授权码）、批量刷新 token、批量收信、验证码提取、CK 兜底登录
"""
import csv
import io
import json
import os
import sys
import threading
import time
import re as _re

import webview

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.ck_login import run_ck_login  # noqa: E402
from backend.codes import extract_code  # noqa: E402
from backend.db import Database  # noqa: E402
from backend.mail163 import fetch_inbox_163, smtp_send_163  # noqa: E402
from backend.ms_mail import (  # noqa: E402
    graph_fetch_inbox, graph_send_mail, outlook_rest_fetch_inbox,
    outlook_rest_send_mail, refresh_access_token,
)

OUTLOOK_SUFFIXES = ("outlook.com", "hotmail.com", "live.com", "msn.com", "live.cn", "outlook.com.tw")
CN163_SUFFIXES = ("163.com", "126.com", "yeah.net")


def detect_type(email: str) -> str:
    d = email.rsplit("@", 1)[-1].lower()
    if d.endswith(OUTLOOK_SUFFIXES):
        return "outlook"
    if d.endswith(CN163_SUFFIXES):
        return "163"
    return "other"


def parse_account_line(line: str):
    """兼容两种主流格式，自动识别字段：
    1) 逗号格式（卖家常见）: 邮箱----密码,client_id(UUID),refresh_token(M.C/M.R开头)
    2) 竖线格式: 邮箱----密码|CK|refresh_token  或  邮箱----密码/授权码
    返回 (email, password, ck, refresh_token, client_id) 或 None
    """
    if "----" not in line:
        return None
    email_part, rest = line.split("----", 1)
    email_part = email_part.strip()
    if "@" not in email_part:
        return None

    sep = "," if "," in rest else "|"
    fields = [f.strip() for f in rest.split(sep) if f.strip()]
    if not fields:
        return None

    uuid_re = _re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
    password, ck, refresh_token, client_id = "", "", "", ""
    # 先按特征识别：UUID → client_id，长串/M.C 开头 → refresh_token
    for f in fields:
        if uuid_re.match(f):
            client_id = f
        elif f.startswith(("M.C", "M.R", "M.Q", "M.T")) or len(f) > 100:
            refresh_token = f
    # 剩余字段按位置落位：第1个=密码/授权码，第2个=CK，若仍无 token 则第3个=refresh_token
    rest_fields = [f for f in fields if f != client_id and f != refresh_token]
    if rest_fields:
        password = rest_fields[0]
        if len(rest_fields) > 1:
            ck = rest_fields[1]
        if not refresh_token and len(rest_fields) > 2:
            refresh_token = rest_fields[2]
    # 竖线旧格式兜底：CK 字段本身可能是长 token
    if not refresh_token and ck and len(ck) > 100:
        refresh_token, ck = ck, ""
    return email_part, password, ck, refresh_token, client_id


class Api:
    def __init__(self):
        self.db = Database()
        self.window = None
        self.busy = False
        self.busy_lock = threading.Lock()

    # ---------- 事件推送 ----------
    def _emit(self, event: str, payload: dict):
        if self.window:
            try:
                self.window.evaluate_js(
                    f"window.__event && window.__event({json.dumps({'event': event, 'data': payload}, ensure_ascii=False)})"
                )
            except Exception:
                pass

    # ---------- 账号管理 ----------
    def list_accounts(self):
        return {"accounts": self.db.list_accounts()}

    def add_accounts(self, text: str, mtype: str = "auto"):
        added, skipped, errors = 0, 0, []
        for line in (text or "").splitlines():
            line = line.strip()
            if not line:
                continue
            parsed = parse_account_line(line)
            if not parsed:
                errors.append(f"格式错误: {line[:60]}")
                continue
            email, password, ck, refresh_token, client_id = parsed
            t = mtype if mtype != "auto" else detect_type(email)
            if t == "other" and not (refresh_token or password):
                errors.append(f"无法识别类型: {email}")
                continue
            if self.db.add_account(email, t, password, ck, refresh_token, client_id):
                added += 1
            else:
                skipped += 1
        return {"added": added, "skipped": skipped, "errors": errors}

    def delete_accounts(self, ids):
        ids = [int(i) for i in (ids or [])]
        if ids:
            self.db.delete_accounts(ids)
        return {"ok": True, "deleted": len(ids)}

    def list_mails(self, account_id=None, limit=100):
        aid = int(account_id) if account_id else None
        return {"mails": self.db.list_mails(aid, limit)}

    def export_csv(self):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["email", "type", "status", "status_msg", "last_code", "last_code_time"])
        for a in self.db.list_accounts():
            w.writerow([a["email"], a["type"], a["status"], a["status_msg"], a["last_code"], a["last_code_time"]])
        return {"csv": buf.getvalue()}

    # ---------- 单账号操作 ----------
    def _refresh_one(self, acc) -> dict:
        if acc["type"] != "outlook":
            return {"ok": False, "msg": "非Outlook账号无需刷新token"}
        rt = acc.get("refresh_token", "")
        if not rt:
            self.db.set_status(acc["id"], "error", "缺少refresh_token")
            return {"ok": False, "msg": "缺少refresh_token"}
        cid = acc.get("client_id") or CLIENT_ID
        res = refresh_access_token(rt, cid)
        if res["ok"]:
            self.db.update_tokens(acc["id"], res["access_token"], res["refresh_token"], res["expires_in"])
            self.db.set_status(acc["id"], "ok", "token有效")
            return {"ok": True, "msg": "token已刷新"}
        self.db.set_status(acc["id"], "error", res["error"][:160])
        return {"ok": False, "msg": res["error"][:160]}

    def _fetch_one(self, acc) -> dict:
        if acc["type"] == "outlook":
            token = acc.get("access_token", "")
            expiry = acc.get("token_expiry", 0)
            if not token or (expiry and expiry < time.time() + 60):
                r = self._refresh_one(acc)
                if not r["ok"]:
                    return r
                acc = self.db.get_by_email(acc["email"])
                token = acc.get("access_token", "") if acc else ""
            if not token:
                return {"ok": False, "msg": "无access_token"}
            # 双通道：Graph（CK 登录的 token）失败时回退 Outlook REST（卖家 token 的授权域）
            res = graph_fetch_inbox(token)
            if not res.get("ok"):
                res = outlook_rest_fetch_inbox(token)
        else:
            pwd = acc.get("password", "") or acc.get("ck", "")
            if not pwd:
                self.db.set_status(acc["id"], "error", "缺少密码/授权码")
                return {"ok": False, "msg": "缺少密码/授权码"}
            res = fetch_inbox_163(acc["email"], pwd)

        if res.get("ok"):
            mails = res["mails"]
            self.db.save_mails(acc["id"], mails)
            code = ""
            for m in mails:
                code = extract_code(m["subject"], m["preview"])
                if code:
                    break
            self.db.set_status(acc["id"], "ok", f"{len(mails)}封邮件")
            if code:
                self.db.set_last_code(acc["id"], code)
            return {"ok": True, "msg": f"{len(mails)}封", "code": code}
        self.db.set_status(acc["id"], "error", res["error"][:160])
        return {"ok": False, "msg": res["error"][:160]}

    def operate(self, op: str, account_id: int):
        """单账号操作：refresh / fetch"""
        accs = self.db.get_accounts([int(account_id)])
        if not accs:
            return {"ok": False, "msg": "账号不存在"}
        res = self._refresh_one(accs[0]) if op == "refresh" else self._fetch_one(accs[0])
        return res

    # ---------- 批量 ----------
    def batch_operation(self, op: str, ids=None):
        if not self.busy_lock.acquire(blocking=False):
            return {"ok": False, "error": "已有批量任务进行中"}
        id_list = [int(i) for i in (ids or [])] or None
        accs = self.db.get_accounts(id_list)
        if not accs:
            return {"ok": False, "error": "没有可操作的账号"}
        # busy_lock 已持有，交给 worker 释放
        threading.Thread(target=self._batch_worker, args=(op, accs), daemon=True).start()
        return {"ok": True, "total": len(accs)}

    def _batch_worker(self, op: str, accs: list):
        total = len(accs)
        done = 0
        for acc in accs:
            try:
                res = self._refresh_one(acc) if op == "refresh" else self._fetch_one(acc)
            except Exception as e:
                res = {"ok": False, "msg": str(e)[:160]}
            done += 1
            self._emit("batch_progress", {"done": done, "total": total, "email": acc["email"], **res})
            time.sleep(0.3)  # 限速，防风控
        self.busy_lock.release()
        self._emit("batch_done", {"op": op, "total": total})

    # ---------- 发信 ----------
    def _ensure_outlook_token(self, acc) -> str:
        token = acc.get("access_token", "")
        expiry = acc.get("token_expiry", 0)
        if not token or (expiry and expiry < time.time() + 60):
            r = self._refresh_one(acc)
            if not r["ok"]:
                return ""
            acc = self.db.get_by_email(acc["email"])
            token = acc.get("access_token", "") if acc else ""
        return token

    def send_mail(self, account_id: int, to: str, subject: str, body: str):
        accs = self.db.get_accounts([int(account_id)])
        if not accs:
            return {"ok": False, "msg": "账号不存在"}
        return self._send_one(accs[0], to.strip(), subject, body)

    def _send_one(self, acc, to: str, subject: str, body: str) -> dict:
        if not to or "@" not in to:
            return {"ok": False, "msg": "收件人地址无效"}
        if acc["type"] == "outlook":
            token = self._ensure_outlook_token(acc)
            if not token:
                return {"ok": False, "msg": "无可用token（先刷新Token或CK登录）"}
            res = graph_send_mail(token, to, subject, body)
            if not res.get("ok"):
                res = outlook_rest_send_mail(token, to, subject, body)
        else:
            pwd = acc.get("password", "") or acc.get("ck", "")
            if not pwd:
                self.db.set_status(acc["id"], "error", "缺少密码/授权码")
                return {"ok": False, "msg": "缺少密码/授权码"}
            res = smtp_send_163(acc["email"], pwd, to, subject, body)
        if res.get("ok"):
            return {"ok": True, "msg": f"{acc['email']} → {to} 已发送"}
        return {"ok": False, "msg": res.get("error", "发送失败")[:160]}

    def batch_send_mail(self, ids, to: str, subject: str, body: str):
        """从多个选中账号发送相同内容（批量发信）"""
        if not self.busy_lock.acquire(blocking=False):
            return {"ok": False, "error": "已有批量任务进行中"}
        id_list = [int(i) for i in (ids or [])]
        accs = [a for a in self.db.get_accounts(id_list)]
        if not accs:
            return {"ok": False, "error": "没有可用的发送账号"}
        threading.Thread(target=self._send_worker, args=(accs, to.strip(), subject, body), daemon=True).start()
        return {"ok": True, "total": len(accs)}

    def _send_worker(self, accs: list, to: str, subject: str, body: str):
        total = len(accs)
        done = 0
        sent = 0
        for acc in accs:
            try:
                res = self._send_one(acc, to, subject, body)
            except Exception as e:
                res = {"ok": False, "msg": str(e)[:160]}
            done += 1
            if res.get("ok"):
                sent += 1
            self._emit("batch_progress", {"done": done, "total": total, "email": acc["email"], **res})
            time.sleep(0.5)  # 发信限速更保守
        self.busy_lock.release()
        self._emit("batch_done", {"op": "send", "total": total, "sent": sent})

    # ---------- 剪贴板（右键粘贴兜底） ----------
    def get_clipboard(self):
        try:
            import pyperclip
            return {"text": pyperclip.paste() or ""}
        except Exception:
            return {"text": ""}

    # ---------- CK 兜底登录 ----------
    def start_ck_login(self, email: str):
        threading.Thread(target=self._ck_login_worker, args=(email,), daemon=True).start()
        return {"started": True}

    def _ck_login_worker(self, email: str):
        self._emit("ck_login_started", {"email": email})
        res = run_ck_login(email)
        if res.get("ok"):
            acc = self.db.get_by_email(email)
            if acc:
                self.db.update_tokens(acc["id"], res["access_token"], res["refresh_token"], res.get("expires_in", 3600))
                self.db.set_status(acc["id"], "ok", "CK登录成功")
        self._emit("ck_login_done", {"email": email, "ok": res.get("ok", False), "error": res.get("error", "")})


def pick_gui_backend():
    """macOS 用系统 WKWebView；Windows 优先 Chromium 内核（QtWebEngine），兜底 WebView2。"""
    if sys.platform == "darwin":
        return None
    try:
        import PySide6  # noqa: F401
        return "qt"  # QtWebEngine = Chromium
    except ImportError:
        return "edgechromium"  # WebView2（也是 Chromium 内核）


def main():
    api = Api()
    ui_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "index.html")
    win = webview.create_window(
        "邮箱管家",
        ui_path,
        js_api=api,
        width=1180,
        height=760,
        min_size=(960, 640),
    )
    api.window = win
    webview.start(debug=False, gui=pick_gui_backend())


if __name__ == "__main__":
    main()
