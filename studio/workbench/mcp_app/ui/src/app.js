import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

const STATUS_META = {
  queued:              { label: "排队等待",       cls: "pill-prep",    active: true },
  uploading:           { label: "上传素材中",     cls: "pill-prep",    active: true },
  saving_draft:        { label: "存草稿回读校验", cls: "pill-prep",    active: true },
  quoting:             { label: "核价中",         cls: "pill-prep",    active: true },
  submitting:          { label: "提交受理中",     cls: "pill-prep",    active: true },
  running:             { label: "即梦云端生成中", cls: "pill-running", active: true },
  downloading:         { label: "下载无水印原片", cls: "pill-running", active: true },
  postprocessing:      { label: "转写与拼图中",   cls: "pill-running", active: true },
  succeeded:           { label: "已完成",         cls: "pill-ok",      active: false },
  blocked_over_budget: { label: "超预算已拦截",   cls: "pill-warn",    active: false },
  timeout_recoverable: { label: "超时可安全续等", cls: "pill-warn",    active: false },
  failed:              { label: "失败",           cls: "pill-err",     active: false },
  dry_run_ok:          { label: "演练校验通过",   cls: "pill-ok",      active: false },
};

const state = {
  snap: null,
  filterProfile: "",
  filterStatus: "",
  filterQuery: "",
  busy: false,
  polling: false,
  toast: null,
  detail: null,
  showAddAccount: false,
  loginProfile: "",
  loginForce: false,
  loginBusy: false,
  loginChallenge: null,
  loginStatusMsg: "",
  loginStatusKind: "",
};

const app = new App({ name: "即梦出片工作台", version: "1.0.0" }, {});
let toastTimer = null;
let pollTimer = null;
let loginPollTimer = null;

function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtTime(ts) {
  if (!ts) return "—";
  const d = new Date(Number(ts) * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function fmtElapsed(startSec, endSec) {
  if (!startSec) return "";
  const diff = Math.max(0, Math.floor((endSec || Date.now() / 1000) - startSec));
  return `${String(Math.floor(diff / 60)).padStart(2, "0")}:${String(diff % 60).padStart(2, "0")}`;
}

function fmtCredits(v) {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  return Number.isFinite(n) ? n.toLocaleString("zh-CN") : String(v);
}

function showToast(msg, isErr = false) {
  state.toast = { msg, isErr };
  render();
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    state.toast = null;
    render();
  }, 3200);
}

function applySnapshot(sc) {
  if (!sc || typeof sc !== "object") return;
  if (sc.summary && Array.isArray(sc.accounts) && Array.isArray(sc.jobs)) {
    state.snap = sc;
  }
}

async function openExternal(url) {
  if (!url) return;
  try {
    await app.openLink({ url });
  } catch {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

async function copyText(text, label) {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    showToast(`已复制 ${label || ""}`);
  } catch {
    showToast("复制失败，请手动选中复制", true);
  }
}

async function callServer(name, args = {}, { silent = false } = {}) {
  if (!silent) {
    state.busy = true;
    render();
  }
  try {
    const res = await app.callServerTool({ name, arguments: args });
    const sc = res?.structuredContent;
    if (res?.isError) {
      if (!silent) showToast(sc?.error || res?.content?.[0]?.text || "操作失败", true);
      return null;
    }
    if (sc) {
      applySnapshot(sc);
      if (!silent && sc.message) showToast(sc.message, false);
    }
    return sc || {};
  } catch (err) {
    if (!silent) showToast(`调用失败：${err?.message || err}`, true);
    return null;
  } finally {
    if (!silent) {
      state.busy = false;
      render();
    }
  }
}

function countCanvasesByProfile() {
  const m = {};
  for (const c of state.snap?.canvases || []) {
    const p = c.profile || "";
    m[p] = (m[p] || 0) + 1;
  }
  return m;
}

function nextFreeAccountProfile() {
  const used = new Set((state.snap?.accounts || []).map((a) => a.profile));
  for (const c of state.snap?.canvases || []) {
    if (c.profile) used.add(c.profile);
  }
  if (!used.has("default")) return "default";
  for (let i = 2; i < 99; i++) {
    const cand = `account${i}`;
    if (!used.has(cand)) return cand;
  }
  return "account2";
}

function stopLoginPoll() {
  if (loginPollTimer) {
    clearInterval(loginPollTimer);
    loginPollTimer = null;
  }
}

function startLoginPoll(profile) {
  stopLoginPoll();
  loginPollTimer = setInterval(async () => {
    const sc = await callServer("app_login_status", { profile }, { silent: true });
    const sess = sc?.session;
    if (!sess) return;
    if (sess.status === "logged_in") {
      stopLoginPoll();
      state.loginBusy = false;
      state.loginStatusMsg = sess.message || "绑定成功，已自动同步余额与画布！";
      state.loginStatusKind = "ok";
      showToast(`账号 ${profile} 绑定成功！`);
      render();
    } else if (sess.status === "failed") {
      stopLoginPoll();
      state.loginBusy = false;
      state.loginStatusMsg = sess.message || "授权未完成";
      state.loginStatusKind = "err";
      render();
    } else if (sess.status === "waiting") {
      state.loginStatusMsg = sess.message || "等待手机扫码 / 网页确认授权…";
      state.loginStatusKind = "";
      render();
    }
  }, 2000);
}

async function refreshSilent() {
  if (state.polling || state.busy) return;
  state.polling = true;
  try {
    await callServer(
      "app_get_state",
      {
        profile: state.filterProfile || undefined,
        status: state.filterStatus || undefined,
        query: state.filterQuery || undefined,
      },
      { silent: true }
    );
    render();
  } finally {
    state.polling = false;
  }
}

function renderAccountsHtml() {
  const accounts = state.snap?.accounts || [];
  const counts = countCanvasesByProfile();
  const chips = accounts.map((a) => {
    const low = Number(a.available_credits || 0) < 200 ? "low" : "";
    const active = state.filterProfile === a.profile ? "active" : "";
    const vip = a.vip_level ? `<span class="vip">${esc(a.vip_level.toUpperCase())}</span>` : "";
    return `<button type="button" class="acc-chip ${active}" data-select-profile="${esc(a.profile)}">
      <span>${esc(a.display_name || a.profile)} · ${esc(a.profile)}</span>
      ${vip}
      <strong class="${low}">${fmtCredits(a.available_credits)} 积分</strong>
      <span class="cnt">${counts[a.profile] || 0} 画布</span>
    </button>`;
  });
  chips.push(`<button type="button" class="acc-chip acc-chip-add" data-open-login="1">+ 绑定新账号</button>`);
  return chips.join("");
}

function renderJobsHtml() {
  const jobs = state.snap?.jobs || [];
  if (!jobs.length) {
    return `<tr><td colspan="5" class="empty-cell">当前筛选条件下暂无调度任务。发起新任务后，所有并行行会第一时间同步显示并可一键直达即梦画布。</td></tr>`;
  }
  return jobs.map((j) => {
    const meta = STATUS_META[j.status] || { label: j.status || "未知", cls: "pill-prep", active: false };
    const dot = meta.active ? `<span class="dot"></span>` : "";
    const timer = j.started_at && (meta.active || j.finished_at)
      ? `<span class="timer" data-start="${j.started_at}" data-end="${j.finished_at || ""}">${fmtElapsed(j.started_at, j.finished_at)}</span>`
      : "";
    const qTxt = j.quoted_credits != null ? `报价 ${j.quoted_credits}` : "未报价";
    const cTxt = j.credit_ceiling ? ` / 上限 ${j.credit_ceiling}` : "";
    const aTxt = j.actual_credits != null ? ` · 实扣 ${j.actual_credits}` : "";
    const canvasBtn = j.canvas_url
      ? `<button type="button" class="btn btn-primary btn-sm" data-open-url="${esc(j.canvas_url)}">打开即梦画布 ↗</button>`
      : `<span class="meta-line">画布创建中…</span>`;
    const nodeBtn = j.node_id
      ? `<button type="button" class="node-id-btn" data-copy="${esc(j.node_id)}">${esc(j.node_id)}</button>`
      : "";
    const resumeBtn = j.status === "timeout_recoverable" && j.submit_id
      ? `<button type="button" class="btn btn-warn btn-sm" data-resume="${esc(j.job_id)}">安全续等</button>`
      : "";
    const folderTarget = j.output_mp4 || j.final_prompt_file || j.prompt_file;
    const folderBtn = folderTarget
      ? `<button type="button" class="btn btn-secondary btn-sm" data-open-path="${esc(folderTarget)}" data-open-mode="folder">目录</button>`
      : "";
    const playBtn = j.output_mp4
      ? `<button type="button" class="btn btn-secondary btn-sm" data-open-path="${esc(j.output_mp4)}" data-open-mode="file">看原片</button>`
      : "";

    return `<tr>
      <td>
        <div class="proj-name">${esc(j.project_name || "未命名项目")}</div>
        <div class="meta-line">
          <span class="tag">${esc(j.act_label || j.title || "单幕")}</span>
          <span>${esc(j.version || "v1")}</span>
          <span>· ${fmtTime(j.created_at)}</span>
        </div>
      </td>
      <td>
        <div><span class="pill ${meta.cls}">${dot}${esc(meta.label)}</span>${timer}</div>
        ${j.stage_detail ? `<div class="detail-txt">${esc(j.stage_detail)}</div>` : ""}
        ${j.error_message ? `<div class="err-txt">${esc(j.error_message)}</div>` : ""}
      </td>
      <td>
        <div class="mono">${esc(j.model || "")} · ${esc(j.ratio || "")} · ${esc(j.resolution || "")} · ${j.duration || 0}s</div>
        <div class="meta-line"><span class="tag">${esc(j.profile || "default")}</span> <span class="mono">${qTxt}${cTxt}${aTxt} 积分</span></div>
      </td>
      <td>
        <div>${canvasBtn}</div>
        <div>${nodeBtn}</div>
      </td>
      <td>
        <div class="cell-actions">
          ${playBtn}
          <button type="button" class="btn btn-secondary btn-sm" data-detail="${esc(j.job_id)}">拼图/日志</button>
          ${folderBtn}
          ${resumeBtn}
        </div>
      </td>
    </tr>`;
  }).join("");
}

function renderCanvasesHtml() {
  const canvases = state.snap?.canvases || [];
  const counts = countCanvasesByProfile();
  const names = {};
  for (const a of state.snap?.accounts || []) {
    names[a.profile] = a.display_name ? `${a.display_name} · ${a.profile}` : a.profile;
  }
  for (const c of canvases) {
    if (c.profile && !names[c.profile]) names[c.profile] = c.profile;
  }
  const profiles = Object.keys(names).sort((a, b) => {
    const order = { default: 0 };
    return (order[a] ?? 1) - (order[b] ?? 1) || a.localeCompare(b);
  });

  const tabs = [
    `<button type="button" class="tab-btn ${state.filterProfile === "" ? "active" : ""}" data-canvas-tab="">全部账号 (${canvases.length})</button>`,
    ...profiles.map((p) => `<button type="button" class="tab-btn ${state.filterProfile === p ? "active" : ""}" data-canvas-tab="${esc(p)}">${esc(names[p])} (${counts[p] || 0})</button>`),
  ].join("");

  const filtered = state.filterProfile
    ? canvases.filter((c) => (c.profile || "") === state.filterProfile)
    : canvases;

  const cards = filtered.length
    ? filtered.map((c) => `<article class="canvas-card">
        <div class="canvas-title">${esc(c.canvas_name || c.project_name || c.project_id)}</div>
        <div class="canvas-foot">
          <span><span class="tag">${esc(c.profile || "")}</span> · ${fmtTime(c.updated_at)}</span>
          <button type="button" class="btn btn-secondary btn-sm" data-open-url="${esc(c.web_url)}">打开画布 ↗</button>
        </div>
      </article>`).join("")
    : `<div class="meta-line">该账号暂无已同步画布，请点击「同步画布」。</div>`;

  return { tabs, cards, countText: state.filterProfile ? `${filtered.length} / ${canvases.length} 个画布` : `${canvases.length} 个画布` };
}

function renderDetailModalHtml() {
  const d = state.detail;
  if (!d) return "";
  const j = d.job || {};
  const idPairs = [
    ["profile", j.profile],
    ["projectId", j.project_id],
    ["nodeId", j.node_id],
    ["submitId", j.submit_id],
    ["resourceId", j.resource_id],
    ["invocationId", j.invocation_id],
    ["requestId", j.request_id],
  ];
  const segs = d.transcript_segments || [];
  return `<dialog id="detail-dialog" class="modal" closedby="any" aria-labelledby="detail-title">
    <div class="modal-head">
      <div>
        <h2 id="detail-title">${esc(j.project_name || "")} · ${esc(j.act_label || j.title || "")}</h2>
        <p class="modal-sub">${esc(j.model || "")} · ${esc(j.ratio || "")} · ${esc(j.resolution || "")} · ${j.duration || 0}s · ${esc(j.profile || "")}</p>
      </div>
      <div class="actions-row">
        ${j.canvas_url ? `<button type="button" class="btn btn-primary btn-sm" data-open-url="${esc(j.canvas_url)}">打开即梦画布 ↗</button>` : ""}
        ${j.output_mp4 ? `<button type="button" class="btn btn-secondary btn-sm" data-open-path="${esc(j.output_mp4)}" data-open-mode="file">系统播放器看原片</button>` : ""}
        ${(j.output_mp4 || j.final_prompt_file) ? `<button type="button" class="btn btn-secondary btn-sm" data-open-path="${esc(j.output_mp4 || j.final_prompt_file)}" data-open-mode="folder">打开目录</button>` : ""}
        <button type="button" class="btn btn-secondary btn-sm" data-close-detail="1">✕</button>
      </div>
    </div>
    <div class="modal-body">
      <div class="ids-grid">${idPairs.map(([k, v]) => `<div class="id-box"><span>${k}</span><code>${esc(v || "—")}</code></div>`).join("")}</div>
      ${d.contact_sheet_data_url ? `<div><h3 class="section-h">12 帧关键帧质检拼图</h3><img class="sheet-img" src="${d.contact_sheet_data_url}" alt="12 帧质检拼图" /></div>` : ""}
      ${segs.length ? `<div><h3 class="section-h">Whisper 词级转写（仅作辅助核对，需听原声终判）</h3><div class="seg-list">${segs.map((s) => `<div class="seg-row"><span class="seg-t">${Number(s.start || 0).toFixed(2)}s</span><span>${esc(s.text || "")}</span></div>`).join("")}</div></div>` : ""}
      <div><h3 class="section-h">运行日志（最近 200 行）</h3><pre class="log-pre">${esc(d.log_text || "暂无日志")}</pre></div>
      ${d.prompt_preview ? `<details><summary class="section-h" style="cursor:pointer">查看最终提示词正文</summary><pre class="log-pre">${esc(d.prompt_preview)}</pre></details>` : ""}
    </div>
  </dialog>`;
}

function renderLoginModalHtml() {
  if (!state.showAddAccount) return "";
  const ch = state.loginChallenge;
  const url = ch?.verificationUriComplete || ch?.verificationUri || "";
  const msgCls = state.loginStatusKind === "ok" ? "ok-msg" : state.loginStatusKind === "err" ? "err-msg" : "mono";
  return `<dialog id="login-dialog" class="modal modal-sm" closedby="any" aria-labelledby="login-title">
    <div class="modal-head">
      <div>
        <h2 id="login-title">绑定新的即梦账号</h2>
        <p class="modal-sub">使用独立 profile 隔离登录，不会覆盖已有账号。</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" data-close-login="1">✕</button>
    </div>
    <div class="modal-body">
      <form id="login-form" class="form-stack">
        <label class="label" for="login-profile-input">Profile 隔离名称（如 account2）</label>
        <input id="login-profile-input" class="input" type="text" required pattern="[A-Za-z0-9_-]{1,32}" value="${esc(state.loginProfile)}" />
        <label class="meta-line" style="cursor:pointer">
          <input id="login-force-input" type="checkbox" ${state.loginForce ? "checked" : ""} />
          <span>覆盖重绑已有 profile（--force）</span>
        </label>
        <div class="actions-row" style="justify-content:flex-end">
          <button type="submit" class="btn btn-primary" ${state.loginBusy ? "disabled" : ""}>${state.loginBusy ? "监听中…" : "生成官方授权链接"}</button>
        </div>
      </form>
      ${ch || state.loginStatusMsg ? `<div class="challenge">
        ${url ? `<p class="hint">建议复制链接到浏览器<strong>无痕窗口</strong>打开，避免自动带入当前已登录账号。</p>
          <div class="actions-row">
            <button type="button" class="btn btn-primary btn-sm" data-open-url="${esc(url)}">打开即梦官方授权页 ↗</button>
            <button type="button" class="btn btn-secondary btn-sm" data-copy="${esc(url)}" data-copy-label="官方授权链接">复制链接</button>
          </div>` : ""}
        ${ch?.userCode ? `<div class="id-box"><span>备用验证码（userCode）</span><code>${esc(ch.userCode)}</code></div>` : ""}
        ${state.loginStatusMsg ? `<div class="${msgCls}">${esc(state.loginStatusMsg)}</div>` : ""}
      </div>` : ""}
    </div>
  </dialog>`;
}

function render() {
  const root = document.getElementById("root");
  if (!root) return;
  if (!state.snap) {
    root.innerHTML = `<div class="loading">正在连接即梦出片工作台…</div>`;
    return;
  }

  const s = state.snap.summary || {};
  const knownProfiles = [...new Set([
    ...(state.snap.accounts || []).map((a) => a.profile),
    ...(state.snap.canvases || []).map((c) => c.profile),
    ...(state.snap.jobs || []).map((j) => j.profile),
  ].filter(Boolean))].sort();

  const canvasBlock = renderCanvasesHtml();
  const dis = state.busy ? "disabled" : "";
  const activeElementId = document.activeElement?.id || "";
  const selStart = document.activeElement?.selectionStart;

  root.innerHTML = `
    <header class="topbar">
      <div class="topbar-row">
        <div class="brand">
          <div class="logo">JM</div>
          <div>
            <h1 class="title">即梦出片工作台</h1>
            <p class="subtitle">
              <span class="live-dot"></span>
              <span>每 3s 自动同步</span>
              <span>·</span>
              <span>Antigravity 直提直审 · 0 轮询</span>
            </p>
          </div>
        </div>
        <div class="actions-row">
          <button type="button" class="btn btn-primary btn-sm" data-open-login="1">+ 绑定新账号</button>
          <button type="button" class="btn btn-secondary btn-sm" data-refresh-accounts="1" ${dis}>刷新余额</button>
          <button type="button" class="btn btn-secondary btn-sm" data-sync-canvases="1" ${dis}>同步画布</button>
          <button type="button" class="btn btn-secondary btn-sm" data-open-url="${esc(state.snap.workbench_url || "http://127.0.0.1:8777")}">浏览器版 ↗</button>
        </div>
      </div>
      <div class="accounts-strip">${renderAccountsHtml()}</div>
    </header>

    <section class="kpi-grid">
      <button type="button" class="kpi-card ${state.filterStatus === "group_running" ? "active" : ""}" data-kpi="group_running">
        <span class="kpi-label">正在即梦生成</span>
        <strong class="kpi-value kpi-running">${s.running || 0}</strong>
      </button>
      <button type="button" class="kpi-card ${state.filterStatus === "group_prep" ? "active" : ""}" data-kpi="group_prep">
        <span class="kpi-label">准备 / 排队中</span>
        <strong class="kpi-value kpi-prep">${s.prep || 0}</strong>
      </button>
      <button type="button" class="kpi-card ${state.filterStatus === "succeeded" ? "active" : ""}" data-kpi="succeeded">
        <span class="kpi-label">已完成</span>
        <strong class="kpi-value kpi-ok">${s.succeeded || 0}</strong>
      </button>
      <button type="button" class="kpi-card ${state.filterStatus === "group_attention" ? "active" : ""}" data-kpi="group_attention">
        <span class="kpi-label">需关注 / 拦截</span>
        <strong class="kpi-value kpi-warn">${s.attention || 0}</strong>
      </button>
    </section>

    <section class="toolbar">
      <div class="toolbar-group">
        <input id="q-input" class="input" type="search" placeholder="搜索项目、幕次、nodeId…" value="${esc(state.filterQuery)}" />
        <select id="status-select" class="select">
          <option value="">全部状态</option>
          <option value="group_running" ${state.filterStatus === "group_running" ? "selected" : ""}>正在即梦生成</option>
          <option value="group_prep" ${state.filterStatus === "group_prep" ? "selected" : ""}>准备 / 排队中</option>
          <option value="succeeded" ${state.filterStatus === "succeeded" ? "selected" : ""}>已完成</option>
          <option value="group_attention" ${state.filterStatus === "group_attention" ? "selected" : ""}>需关注 / 拦截</option>
          <option value="blocked_over_budget" ${state.filterStatus === "blocked_over_budget" ? "selected" : ""}>超预算拦截</option>
          <option value="timeout_recoverable" ${state.filterStatus === "timeout_recoverable" ? "selected" : ""}>超时可续等</option>
          <option value="failed" ${state.filterStatus === "failed" ? "selected" : ""}>失败</option>
        </select>
        <select id="profile-select" class="select">
          <option value="">全部账号</option>
          ${knownProfiles.map((p) => `<option value="${esc(p)}" ${state.filterProfile === p ? "selected" : ""}>${esc(p)}</option>`).join("")}
        </select>
      </div>
      <span class="badge">${(state.snap.jobs || []).length} 条任务</span>
    </section>

    <section class="panel">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>项目与幕次</th>
              <th>实时状态与耗时</th>
              <th>规格与积分</th>
              <th>即梦画布直达</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>${renderJobsHtml()}</tbody>
        </table>
      </div>
    </section>

    <section class="panel">
      <div class="panel-head">
        <span>最近即梦画布总览（跨账号直达）</span>
        <span class="meta-line">${canvasBlock.countText}</span>
      </div>
      <div class="tabs-row">${canvasBlock.tabs}</div>
      <div class="canvas-grid">${canvasBlock.cards}</div>
    </section>

    ${renderDetailModalHtml()}
    ${renderLoginModalHtml()}
    ${state.toast ? `<div class="toast ${state.toast.isErr ? "err" : ""}">${esc(state.toast.msg)}</div>` : ""}
  `;

  // Re-open native modal dialogs if state says open
  const detailDlg = document.getElementById("detail-dialog");
  if (detailDlg && !detailDlg.open) {
    detailDlg.showModal();
    detailDlg.addEventListener("close", () => {
      detailDlg.returnValue = "";
      state.detail = null;
      render();
    }, { once: true });
  }
  const loginDlg = document.getElementById("login-dialog");
  if (loginDlg && !loginDlg.open) {
    loginDlg.showModal();
    loginDlg.addEventListener("close", () => {
      loginDlg.returnValue = "";
      stopLoginPoll();
      state.showAddAccount = false;
      state.loginBusy = false;
      render();
    }, { once: true });
  }

  // Restore input focus for smooth typing across renders
  if (activeElementId === "q-input" || activeElementId === "login-profile-input") {
    const el = document.getElementById(activeElementId);
    if (el) {
      el.focus();
      if (typeof selStart === "number" && el.setSelectionRange) {
        try { el.setSelectionRange(selStart, selStart); } catch {}
      }
    }
  }
}

// Event delegation on root
document.addEventListener("click", async (e) => {
  const t = e.target;
  const openUrlBtn = t.closest("[data-open-url]");
  if (openUrlBtn) { openExternal(openUrlBtn.dataset.openUrl); return; }

  const copyBtn = t.closest("[data-copy]");
  if (copyBtn) { copyText(copyBtn.dataset.copy, copyBtn.dataset.copyLabel || "nodeId"); return; }

  const openPathBtn = t.closest("[data-open-path]");
  if (openPathBtn) {
    await callServer("app_open_path", { path: openPathBtn.dataset.openPath, mode: openPathBtn.dataset.openMode || "folder" });
    return;
  }

  if (t.closest("[data-refresh-accounts]")) { await callServer("app_refresh_accounts"); return; }
  if (t.closest("[data-sync-canvases]")) { await callServer("app_sync_canvases"); return; }

  const selProf = t.closest("[data-select-profile]");
  if (selProf) {
    const p = selProf.dataset.selectProfile;
    state.filterProfile = state.filterProfile === p ? "" : p;
    await callServer("app_get_state", { profile: state.filterProfile || undefined, status: state.filterStatus || undefined, query: state.filterQuery || undefined }, { silent: true });
    render();
    return;
  }

  const ctab = t.closest("[data-canvas-tab]");
  if (ctab) {
    state.filterProfile = ctab.dataset.canvasTab;
    await callServer("app_get_state", { profile: state.filterProfile || undefined, status: state.filterStatus || undefined, query: state.filterQuery || undefined }, { silent: true });
    render();
    return;
  }

  const kpi = t.closest("[data-kpi]");
  if (kpi) {
    const f = kpi.dataset.kpi;
    state.filterStatus = state.filterStatus === f ? "" : f;
    await callServer("app_get_state", { profile: state.filterProfile || undefined, status: state.filterStatus || undefined, query: state.filterQuery || undefined }, { silent: true });
    render();
    return;
  }

  const detBtn = t.closest("[data-detail]");
  if (detBtn) {
    const sc = await callServer("app_get_job_detail", { job_id: detBtn.dataset.detail });
    if (sc?.job_detail) {
      state.detail = sc.job_detail;
      render();
    }
    return;
  }

  const resBtn = t.closest("[data-resume]");
  if (resBtn) {
    await callServer("app_resume_job", { job_id: resBtn.dataset.resume });
    return;
  }

  if (t.closest("[data-open-login]")) {
    stopLoginPoll();
    state.showAddAccount = true;
    state.loginProfile = nextFreeAccountProfile();
    state.loginForce = false;
    state.loginBusy = false;
    state.loginChallenge = null;
    state.loginStatusMsg = "";
    state.loginStatusKind = "";
    render();
    return;
  }

  if (t.closest("[data-close-detail]")) {
    document.getElementById("detail-dialog")?.close();
    return;
  }
  if (t.closest("[data-close-login]")) {
    document.getElementById("login-dialog")?.close();
    return;
  }
});

let qTimer = null;
document.addEventListener("input", (e) => {
  if (e.target.id === "q-input") {
    state.filterQuery = e.target.value;
    clearTimeout(qTimer);
    qTimer = setTimeout(refreshSilent, 250);
  } else if (e.target.id === "login-profile-input") {
    state.loginProfile = e.target.value;
  }
});

document.addEventListener("change", (e) => {
  if (e.target.id === "status-select") {
    state.filterStatus = e.target.value;
    refreshSilent();
  } else if (e.target.id === "profile-select") {
    state.filterProfile = e.target.value;
    refreshSilent();
  } else if (e.target.id === "login-force-input") {
    state.loginForce = e.target.checked;
  }
});

document.addEventListener("submit", async (e) => {
  if (e.target.id !== "login-form") return;
  e.preventDefault();
  const profile = state.loginProfile.trim();
  if (!profile) return;
  state.loginBusy = true;
  state.loginStatusMsg = "正在请求即梦官方授权链接…";
  state.loginStatusKind = "";
  render();

  const sc = await callServer("app_start_login", { profile, force: state.loginForce }, { silent: true });
  if (!sc || !sc.login_result) {
    state.loginBusy = false;
    state.loginStatusMsg = "发起授权失败，请检查 profile 名称或网络";
    state.loginStatusKind = "err";
    render();
    return;
  }
  const lr = sc.login_result;
  if (lr.status === "logged_in") {
    state.loginBusy = false;
    state.loginChallenge = null;
    state.loginStatusMsg = lr.message || "该账号已登录，已自动同步！";
    state.loginStatusKind = "ok";
    showToast(`${profile} 已就绪`);
    render();
    return;
  }
  state.loginChallenge = lr;
  state.loginStatusMsg = "等待手机扫码 / 网页确认授权（自动监听最长 5 分钟）…";
  state.loginStatusKind = "";
  render();
  startLoginPoll(profile);
});

// Register ALL MCP Apps handlers BEFORE app.connect()
app.ontoolinput = () => {};
app.ontoolresult = (result) => {
  if (result?.structuredContent) {
    applySnapshot(result.structuredContent);
    if (result.structuredContent.filter_profile) state.filterProfile = result.structuredContent.filter_profile;
    if (result.structuredContent.filter_status) state.filterStatus = result.structuredContent.filter_status;
    render();
  }
};
app.onhostcontextchanged = (ctx) => {
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

// Local 1s elapsed timer tick
setInterval(() => {
  const now = Date.now() / 1000;
  for (const el of document.querySelectorAll(".timer")) {
    const st = Number(el.dataset.start);
    const ed = el.dataset.end ? Number(el.dataset.end) : null;
    if (st && !ed) el.textContent = fmtElapsed(st, now);
  }
}, 1000);

(async () => {
  try {
    await app.connect();
    const ctx = app.getHostContext();
    if (ctx?.theme) applyDocumentTheme(ctx.theme);
    if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    // Load fresh snapshot right away if entrypoint launched with {}
    await callServer("app_get_state", {}, { silent: true });
    render();
    pollTimer = setInterval(refreshSilent, 3000);
  } catch (err) {
    const root = document.getElementById("root");
    if (root) root.innerHTML = `<div class="loading">连接工作台失败：${esc(err?.message || err)}</div>`;
  }
})();
