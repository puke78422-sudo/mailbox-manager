# -*- coding: utf-8 -*-
"""微软 OAuth2：refresh_token 换 access token + Graph API 收信"""
import requests

CLIENT_ID = "9e5f94bc-e8a4-4e73-b8be-63364c29d753"  # 微软第一方 Outlook 客户端（公共流可用）
AUTHORIZE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize"
TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
GRAPH = "https://graph.microsoft.com/v1.0"


def refresh_access_token(refresh_token: str, client_id: str = CLIENT_ID) -> dict:
    """用 refresh_token 换新 access_token（同时返回滚动的 refresh_token）"""
    try:
        r = requests.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            timeout=30,
        )
        j = r.json()
        if "access_token" in j:
            return {
                "ok": True,
                "access_token": j["access_token"],
                "refresh_token": j.get("refresh_token", refresh_token),
                "expires_in": int(j.get("expires_in", 3600)),
            }
        err = j.get("error_description") or j.get("error") or r.text[:200]
        return {"ok": False, "error": err}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def graph_send_mail(access_token: str, to: str, subject: str, body: str) -> dict:
    """Graph API 用 Outlook 账号发信"""
    url = f"{GRAPH}/me/sendMail"
    payload = {
        "message": {
            "subject": subject,
            "body": {"contentType": "Text", "content": body},
            "toRecipients": [{"emailAddress": {"address": to}}],
        },
        "saveToSentItems": True,
    }
    try:
        r = requests.post(url, headers={"Authorization": f"Bearer {access_token}"}, json=payload, timeout=30)
        if r.status_code in (200, 202):
            return {"ok": True}
        return {"ok": False, "error": f"Graph {r.status_code}: {r.text[:200]}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def graph_fetch_inbox(access_token: str, top: int = 10) -> dict:
    """Graph API 拉取收件箱最新邮件"""
    url = (
        f"{GRAPH}/me/mailFolders/inbox/messages"
        f"?$top={top}&$orderby=receivedDateTime desc"
        f"&$select=subject,from,receivedDateTime,bodyPreview"
    )
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {access_token}"}, timeout=30)
        if r.status_code != 200:
            return {"ok": False, "error": f"Graph {r.status_code}: {r.text[:200]}"}
        mails = []
        for m in r.json().get("value", []):
            mails.append(
                {
                    "subject": m.get("subject") or "",
                    "sender": (m.get("from") or {}).get("emailAddress", {}).get("address", ""),
                    "received_at": (m.get("receivedDateTime") or "")[:19].replace("T", " "),
                    "preview": (m.get("bodyPreview") or "")[:300],
                }
            )
        return {"ok": True, "mails": mails}
    except Exception as e:
        return {"ok": False, "error": str(e)}
