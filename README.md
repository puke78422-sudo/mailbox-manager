# 邮箱管家

本地运行的邮箱账号管理桌面应用（Windows / macOS 双端），pywebview 窗口壳 + Web 界面。
数据全部存本地、敏感字段加密，**无任何第三方服务器**。

## 功能

- **账号管理**：批量导入 `邮箱----密码|CK|refresh_token`（Outlook）或 `邮箱----授权码`（163/126）
- **Outlook 收信**：refresh_token → 微软 OAuth2 换 access_token → Microsoft Graph 读收件箱，token 自动滚动更新
- **163 / 126 收信**：IMAP SSL 密码（授权码）登录收信
- **验证码提取**：主题/正文关键词匹配，表格内点击即复制
- **批量操作**：勾选或全选 → 批量刷新 Token / 批量收信，带进度条，内置限速防风控
- **发信**：Outlook 走 Graph API sendMail、163 走 SMTP SSL；支持单账号发信和"多账号发同一封"的批量发信
- **CK 兜底登录**：refresh_token 失效时，弹真浏览器窗口人工登录微软账号，本地回调接 code 自动换 token 回存
- **导出 CSV**：账号状态 + 验证码一键导出（UTF-8 BOM，Excel 直接打开）
- **粘贴兼容**：输入框支持 Cmd/Ctrl+V 与右键「粘贴」（修复 macOS WebView 右键无粘贴项的问题）

## 目录

```
mailbox-manager/
├── main.py              # pywebview 入口 + 后端 API（js_api 桥）
├── backend/
│   ├── db.py            # SQLite + Fernet 字段加密（~/.mailbox-manager/）
│   ├── ms_mail.py       # 微软 OAuth2 + Graph API
│   ├── mail163.py       # 163/126 IMAP
│   ├── ck_login.py      # CK 兜底登录（OAuth 授权码流程）
│   └── codes.py         # 验证码提取
├── ui/                  # index.html / style.css / app.js
└── requirements.txt
```

## 运行（开发模式）

```bash
cd mailbox-manager
python3 -m venv .venv
# macOS:
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

## 打包单文件应用

```bash
.venv/bin/pip install pyinstaller
# macOS（窗口模式）:
.venv/bin/pyinstaller --name 邮箱管家 --windowed --add-data "ui:ui" main.py
# Windows（注意分隔符是分号；如装了 PySide6/QtWebEngine 需加隐藏导入）:
.venv\Scripts\pyinstaller --name 邮箱管家 --windowed --add-data "ui;ui" main.py
# 若 Windows 打包后报 QtWebEngine 相关错误，追加:
#   --hidden-import PySide6.QtWebEngineCore --hidden-import PySide6.QtWebEngineWidgets --collect-all PySide6
```

产物在 `dist/邮箱管家`（macOS .app / Windows .exe）。

**双端说明：**
- macOS：使用系统自带 WKWebView，零额外依赖。
- Windows：优先使用 **Chromium 内核**（QtWebEngine）。要启用它，在 Windows 上额外安装：`pip install PySide6`；未安装时自动回落到 Edge WebView2（同为 Chromium 内核，Win10/11 自带）。

> 163/126 必须使用「授权码」：网易对第三方客户端（IMAP/SMTP）强制要求授权码，账号密码只对网易自家官方 App（邮箱大师、网易邮箱 App 等）开放——它们走网易内部登录协议，带设备验证与风控，第三方工具无法稳定模拟（模拟会被风控/锁定）。卖家出售的 163 账号一般都附带头授权码，直接用即可。

## 数据说明

- 数据库：`~/.mailbox-manager/mailbox.db`（可用环境变量 `MAILBOX_DATA_DIR` 重定向）
- 加密：密码 / CK / refresh_token / access_token 以 Fernet 加密落盘，密钥在 `~/.mailbox-manager/key.bin`（**备份它，否则换机后无法解密旧数据**）

## 注意

- 163/126 必须先在网页邮箱「设置 → POP3/SMTP/IMAP」开启 IMAP 并生成**授权码**（不是网页登录密码）。
- Outlook 的 CK 即 refresh_token，直接支持卖家提供的 `邮箱----密码|CK|{{SECRET_1k38zvu3}}...` 格式整段粘贴导入。
- CK 兜底登录的授权回调监听 `http://localhost:53682`，被占用时改 `backend/ck_login.py` 的 `REDIRECT_PORT`。
