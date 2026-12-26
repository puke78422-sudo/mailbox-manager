/* 邮箱管家 前端逻辑 */
const $ = (s) => document.querySelector(s);
const api = () => window.pywebview.api;

let accounts = [];

function toast(msg, type = "") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

/* ---------- 剪贴板粘贴（修复右键无粘贴） ---------- */
function insertAtCursor(el, text) {
  const start = el.selectionStart ?? el.value.length;
  const end = el.selectionEnd ?? el.value.length;
  el.value = el.value.slice(0, start) + text + el.value.slice(end);
  el.selectionStart = el.selectionEnd = start + text.length;
  el.focus();
}
async function pasteInto(el) {
  try {
    const res = await api().get_clipboard();
    if (res.text) {
      insertAtCursor(el, res.text);
      toast("已粘贴剪贴板内容", "ok");
    } else {
      toast("剪贴板为空", "err");
    }
  } catch {
    toast("读取剪贴板失败", "err");
  }
}

const ctxMenu = $("#ctx-menu");
let ctxTarget = null;
function hideCtx() { ctxMenu.hidden = true; }
document.addEventListener("click", hideCtx);
document.addEventListener("contextmenu", (e) => {
  const t = e.target.closest("#import-text, #send-body");
  if (!t) return;
  e.preventDefault();
  ctxTarget = t;
  ctxMenu.style.left = Math.min(e.clientX, window.innerWidth - 170) + "px";
  ctxMenu.style.top = Math.min(e.clientY, window.innerHeight - 110) + "px";
  ctxMenu.hidden = false;
});
ctxMenu.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-ctx]");
  if (!btn || !ctxTarget) return;
  const act = btn.dataset.ctx;
  if (act === "paste") pasteInto(ctxTarget);
  else if (act === "paste-replace") {
    api().get_clipboard().then((res) => {
      if (res.text) { ctxTarget.value = res.text; toast("已替换为剪贴板内容", "ok"); }
    });
  } else if (act === "selectall") {
    ctxTarget.focus();
    ctxTarget.select();
  }
});
// Cmd/Ctrl+V 在输入框内统一走后端剪贴板，避免 WebView 原生粘贴不可用
document.addEventListener("keydown", (e) => {
  const isMac = navigator.platform.toUpperCase().includes("MAC");
  const mod = isMac ? e.metaKey : e.ctrlKey;
  if (mod && e.key.toLowerCase() === "v") {
    const t = document.activeElement;
    if (t && (t.id === "import-text" || t.id === "send-body")) {
      e.preventDefault();
      pasteInto(t);
    }
  }
});

/* ---------- 发信 ---------- */
function openSendModal(ids) {
  const accs = ids.length ? accounts.filter((a) => ids.includes(String(a.id))) : accounts;
  if (!accs.length) return toast("没有可用账号", "err");
  $("#send-hint").textContent = `将从 ${accs.length} 个账号（${accs[0].email}${accs.length > 1 ? " 等" : ""}）发送相同内容`;
  $("#send-modal").dataset.ids = JSON.stringify(ids.length ? ids : accs.map((a) => String(a.id)));
  $("#send-modal").showModal();
}

function whenReady(cb) {
  if (window.pywebview && window.pywebview.api) cb();
  else setTimeout(() => whenReady(cb), 120);
}

/* ---------- 渲染 ---------- */
function typeBadge(t) {
  const label = { outlook: "Outlook", 163: "163", other: "其他" }[t] || t;
  return `<span class="badge ${t}">${label}</span>`;
}
function statusBadge(a) {
  const cls = { ok: "ok", error: "error" }[a.status] || "new";
  const label = { ok: "正常", error: "异常", new: "未验证" }[a.status] || a.status;
  const title = a.status_msg ? ` title="${a.status_msg.replace(/"/g, "&quot;")}"` : "";
  return `<span class="badge ${cls}"${title}>${label}</span>`;
}

function render() {
  const tbody = $("#tbody");
  tbody.innerHTML = accounts
    .map(
      (a) => `<tr data-id="${a.id}">
        <td><input type="checkbox" class="row-sel" value="${a.id}"></td>
        <td class="email">${a.email}</td>
        <td>${typeBadge(a.type)}</td>
        <td>${statusBadge(a)}</td>
        <td>${a.last_code ? `<span class="code" data-code="${a.last_code}" title="点击复制">${a.last_code}</span>` : '<span class="muted">—</span>'}</td>
        <td class="muted">${a.last_code_time || "—"}</td>
        <td><div class="actions">
          ${a.type === "outlook" ? `<button class="btn small" data-act="refresh">刷新Token</button>` : ""}
          <button class="btn small" data-act="fetch">收信</button>
          <button class="btn small" data-act="send">发信</button>
          ${a.type === "outlook" ? `<button class="btn small" data-act="cklogin">CK登录</button>` : ""}
          <button class="btn small danger" data-act="del">删除</button>
        </div></td>
      </tr>`
    )
    .join("");
  $("#empty").hidden = accounts.length > 0;
  $("#stat-total").textContent = `共 ${accounts.length} 个账号`;
}

function renderLogs(mails) {
  const tbody = $("#logs-tbody");
  tbody.innerHTML = mails
    .map(
      (m) => `<tr>
        <td class="email">${m.email}</td>
        <td>${m.subject || "（无主题）"}</td>
        <td class="muted">${m.sender || "—"}</td>
        <td class="muted">${(m.received_at || "").slice(0, 19)}</td>
        <td>${m.code ? `<span class="code" data-code="${m.code}" title="点击复制">${m.code}</span>` : '<span class="muted">—</span>'}</td>
        <td class="muted">${(m.preview || "").slice(0, 60)}</td>
      </tr>`
    )
    .join("");
  $("#logs-empty").hidden = mails.length > 0;
}

async function reload() {
  const res = await api().list_accounts();
  accounts = res.accounts;
  render();
}

async function reloadLogs() {
  const res = await api().list_mails(null, 100);
  renderLogs(res.mails);
}

/* ---------- 事件推送（批量进度等） ---------- */
window.__event = ({ event, data }) => {
  if (event === "batch_progress") {
    const pct = Math.round((data.done / data.total) * 100);
    $("#progress-fill").style.width = pct + "%";
    $("#progress-text").textContent = `${data.done}/${data.total} ${data.email}：${data.msg || ""}`;
  } else if (event === "batch_done") {
    $("#progress-wrap").hidden = true;
    const sentNote = data.sent !== undefined ? `，成功 ${data.sent}` : "";
    toast(`批量任务完成（${data.total} 个账号${sentNote}）`, "ok");
    reload();
    if (!$("#view-logs").hidden) reloadLogs();
  } else if (event === "ck_login_started") {
    toast(`正在打开登录窗口：${data.email}`);
  } else if (event === "ck_login_done") {
    if (data.ok) toast(`CK登录成功：${data.email}`, "ok");
    else toast(`CK登录失败：${data.email} ${data.error || ""}`, "err");
    reload();
  }
};

/* ---------- 选中辅助 ---------- */
function selectedIds() {
  return [...document.querySelectorAll(".row-sel:checked")].map((el) => el.value);
}
function targetIds() {
  const ids = selectedIds();
  return ids.length ? ids : accounts.map((a) => String(a.id));
}

/* ---------- 批量 ---------- */
async function batch(op) {
  const res = await api().batch_operation(op, targetIds());
  if (res.ok) {
    $("#progress-wrap").hidden = false;
    $("#progress-fill").style.width = "0%";
    $("#progress-text").textContent = `开始处理 ${res.total} 个账号...`;
  } else {
    toast(res.error, "err");
  }
}

/* ---------- 绑定 ---------- */
function bind() {
  // 侧栏切换
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const view = btn.dataset.view;
      $("#view-accounts").hidden = view !== "accounts";
      $("#view-accounts-bar").hidden = view !== "accounts";
      $("#view-logs").hidden = view !== "logs";
      $("#view-logs-bar").hidden = view !== "logs";
      if (view === "logs") reloadLogs();
    });
  });

  // 全选
  $("#sel-all").addEventListener("change", (e) => {
    document.querySelectorAll(".row-sel").forEach((el) => (el.checked = e.target.checked));
  });

  // 表格操作（事件委托）
  $("#tbody").addEventListener("click", async (e) => {
    const codeEl = e.target.closest(".code");
    if (codeEl) {
      navigator.clipboard.writeText(codeEl.dataset.code).then(() => toast(`已复制验证码 ${codeEl.dataset.code}`, "ok"));
      return;
    }
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const id = btn.closest("tr").dataset.id;
    const acc = accounts.find((a) => String(a.id) === String(id));
    const act = btn.dataset.act;
    if (act === "del") {
      await api().delete_accounts([id]);
      toast("已删除", "ok");
      reload();
    } else if (act === "cklogin") {
      api().start_ck_login(acc.email);
    } else if (act === "send") {
      openSendModal([String(id)]);
    } else {
      const res = await api().operate(act, id);
      toast(res.ok ? `${acc.email}：${res.msg}` : `${acc.email}：${res.msg}`, res.ok ? "ok" : "err");
      reload();
    }
  });

  // 工具栏
  $("#btn-refresh-tokens").addEventListener("click", () => batch("refresh"));
  $("#btn-fetch").addEventListener("click", () => batch("fetch"));
  $("#btn-send").addEventListener("click", () => openSendModal(targetIds()));
  $("#btn-logs-reload").addEventListener("click", reloadLogs);
  $("#btn-export").addEventListener("click", async () => {
    const res = await api().export_csv();
    const blob = new Blob(["\uFEFF" + res.csv], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "accounts.csv";
    a.click();
    toast("已导出 CSV", "ok");
  });

  // 发信弹窗
  const sendModal = $("#send-modal");
  $("#send-cancel").addEventListener("click", () => sendModal.close());
  $("#send-ok").addEventListener("click", async () => {
    const to = $("#send-to").value.trim();
    const subject = $("#send-subject").value.trim();
    const body = $("#send-body").value;
    if (!to || !to.includes("@")) return toast("请填写有效收件人邮箱", "err");
    if (!subject) return toast("请填写主题", "err");
    const ids = JSON.parse(sendModal.dataset.ids || "[]");
    sendModal.close();
    const res = await api().batch_send_mail(ids, to, subject, body);
    if (res.ok) {
      $("#progress-wrap").hidden = false;
      $("#progress-fill").style.width = "0%";
      $("#progress-text").textContent = `正在从 ${res.total} 个账号发信...`;
    } else {
      toast(res.error, "err");
    }
  });

  // 导入弹窗
  const modal = $("#import-modal");
  $("#btn-import").addEventListener("click", () => modal.showModal());
  $("#import-cancel").addEventListener("click", () => modal.close());
  $("#import-ok").addEventListener("click", async () => {
    const text = $("#import-text").value;
    if (!text.trim()) return toast("请输入账号", "err");
    const res = await api().add_accounts(text, $("#import-type").value);
    modal.close();
    $("#import-text").value = "";
    let msg = `导入 ${res.added} 个` + (res.skipped ? `，跳过重复 ${res.skipped} 个` : "");
    if (res.errors.length) msg += `，${res.errors.length} 条格式错误`;
    toast(msg, res.added ? "ok" : "err");
    reload();
  });
}

whenReady(() => {
  bind();
  reload();
});
