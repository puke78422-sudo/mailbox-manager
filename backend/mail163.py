# -*- coding: utf-8 -*-
"""163/126/yeah.net 邮箱：IMAP 密码（授权码）收信 + SMTP 发信"""
import email
import imaplib
import smtplib
from email.header import Header, decode_header, make_header
from email.mime.text import MIMEText
from email.utils import parseaddr

HOSTS = {
    "163.com": "imap.163.com",
    "126.com": "imap.126.com",
    "yeah.net": "imap.yeah.net",
}
SMTP_HOSTS = {
    "163.com": "smtp.163.com",
    "126.com": "smtp.126.com",
    "yeah.net": "smtp.yeah.net",
}


def smtp_send_163(addr: str, password: str, to: str, subject: str, body: str) -> dict:
    """SMTP SSL 465 发信（密码/授权码）"""
    domain = addr.rsplit("@", 1)[-1].lower()
    host = SMTP_HOSTS.get(domain, "smtp.163.com")
    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = Header(subject, "utf-8")
        msg["From"] = addr
        msg["To"] = to
        s = smtplib.SMTP_SSL(host, 465, timeout=30)
        s.login(addr, password)
        s.sendmail(addr, [to], msg.as_string())
        s.quit()
        return {"ok": True}
    except smtplib.SMTPAuthenticationError:
        return {
            "ok": False,
            "error": "SMTP登录失败：需使用授权码（邮箱设置→POP3/SMTP/IMAP→开启并生成授权码）",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _decode(s: str) -> str:
    try:
        return str(make_header(decode_header(s or "")))
    except Exception:
        return s or ""


def _body_preview(msg, limit: int = 300) -> str:
    try:
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True) or b""
                    cs = part.get_content_charset() or "utf-8"
                    return payload.decode(cs, "replace")[:limit]
            return ""
        payload = msg.get_payload(decode=True) or b""
        return payload.decode(msg.get_content_charset() or "utf-8", "replace")[:limit]
    except Exception:
        try:
            return str(msg.get_payload())[:limit]
        except Exception:
            return ""


def fetch_inbox_163(addr: str, password: str, top: int = 10) -> dict:
    """密码/授权码 IMAP 登录，拉取最新邮件。163 需在邮箱设置开启 IMAP 并使用授权码。"""
    domain = addr.rsplit("@", 1)[-1].lower()
    host = HOSTS.get(domain, "imap.163.com")
    M = None
    try:
        M = imaplib.IMAP4_SSL(host, 993)
        M.login(addr, password)
        M.select("INBOX", readonly=True)
        typ, data = M.search(None, "ALL")
        ids = (data[0] if data and data[0] else b"").split()[-top:][::-1]
        mails = []
        for mid in ids:
            typ, mdata = M.fetch(mid, "(RFC822)")
            if not mdata or not mdata[0]:
                continue
            msg = email.message_from_bytes(mdata[0][1])
            mails.append(
                {
                    "subject": _decode(msg.get("Subject")),
                    "sender": parseaddr(msg.get("From"))[1],
                    "received_at": msg.get("Date", ""),
                    "preview": _body_preview(msg),
                }
            )
        return {"ok": True, "mails": mails}
    except imaplib.IMAP4.error as e:
        msg = str(e)
        if "LOGIN" in msg.upper() or "auth" in msg.lower() or "password" in msg.lower():
            return {
                "ok": False,
                "error": "登录失败：163/126 需在邮箱设置→POP3/SMTP/IMAP 开启服务并使用「授权码」登录（不是网页登录密码）",
            }
        return {"ok": False, "error": f"IMAP错误: {msg}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        if M is not None:
            try:
                M.logout()
            except Exception:
                pass
