# -*- coding: utf-8 -*-
"""CK 兜底登录：微软 OAuth 授权码流程，弹真浏览器窗口人工登录，本地回调接 code 换 token"""
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests
import webview

from backend.ms_mail import AUTHORIZE_URL, CLIENT_ID, TOKEN_URL

REDIRECT_PORT = 53682
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/"


class _CodeHandler(BaseHTTPRequestHandler):
    code = None

    def do_GET(self):
        if "code=" in self.path:
            _CodeHandler.code = self.path.split("code=")[1].split("&")[0]
            body = "登录成功，请回到邮箱管家。".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(200)
            self.end_headers()

    def log_message(self, *args):
        pass


def run_ck_login(email: str, timeout: int = 600) -> dict:
    try:
        server = HTTPServer(("127.0.0.1", REDIRECT_PORT), _CodeHandler)
    except OSError:
        return {"ok": False, "error": f"本地回调端口 {REDIRECT_PORT} 被占用，请关闭占用该端口的程序后重试"}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _CodeHandler.code = None
    state = uuid.uuid4().hex
    url = (
        f"{AUTHORIZE_URL}?client_id={CLIENT_ID}&response_type=code"
        f"&redirect_uri={REDIRECT_URI}&scope=offline_access%20Mail.Read%20User.Read"
        f"&state={state}&prompt=login&login_hint={email}"
    )
    win = webview.create_window(f"登录 {email}", url, width=480, height=680)
    deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            if _CodeHandler.code:
                break
            time.sleep(0.5)
    finally:
        try:
            win.destroy()
        except Exception:
            pass
        server.shutdown()

    code = _CodeHandler.code
    if not code:
        return {"ok": False, "error": "登录超时或未完成"}
    try:
        r = requests.post(
            TOKEN_URL,
            data={
                "client_id": CLIENT_ID,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
            },
            timeout=30,
        )
        j = r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if "access_token" not in j:
        return {"ok": False, "error": j.get("error_description", "token 兑换失败")}
    return {
        "ok": True,
        "access_token": j["access_token"],
        "refresh_token": j.get("refresh_token", ""),
        "expires_in": int(j.get("expires_in", 3600)),
    }
