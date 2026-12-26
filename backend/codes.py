# -*- coding: utf-8 -*-
"""从邮件主题/正文提取验证码"""
import re

# 关键词邻近匹配（优先）
KEY_PAT = re.compile(
    r"(?:验证码|校验码|动态码|认证码|verification code|security code|code is|code:|passcode)\D{0,24}?(\d{4,8})",
    re.I,
)
# 兜底：独立 6 位数字
FALLBACK = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def extract_code(*texts) -> str:
    text = " ".join(t for t in texts if t)
    if not text:
        return ""
    m = KEY_PAT.search(text)
    if m:
        return m.group(1)
    m = FALLBACK.search(text)
    return m.group(1) if m else ""
