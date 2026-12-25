/* Jimeng Studio Live Workbench - Vanilla JS (Zero Dependencies) */
(() => {
  const STATUS_META = {
    queued:              { label: "排队等待",       cls: "status-prep",    active: true },
    uploading:           { label: "上传素材中",     cls: "status-prep",    active: true },
    saving_draft:        { label: "存草稿回读校验", cls: "status-prep",    active: true },
    quoting:             { label: "核价中",         cls: "status-prep",    active: true },
    submitting:          { label: "提交受理中",     cls: "status-prep",    active: true },
    running:             { label: "即梦云端生成中", cls: "status-running", active: true },
    downloading:         { label: "下载无水印原片", cls: "status-running", active: true },
    postprocessing:      { label: "转写与拼图中",   cls: "status-running", active: true },
    succeeded:           { label: "已完成",         cls: "status-ok",      active: false },
    blocked_over_budget: { label: "超预算已拦截",   cls: "status-warn",    active: false },
    timeout_recoverable: { label: "超时可安全续等", cls: "status-warn",    active: false },
    failed:              { label: "失败",           cls: "status-err",     active: false },
    dry_run_ok:          { label: "演练校验通过",   cls: "status-ok",      active: false },
  };

  let lastState = { jobs: [], accounts: [], canvases: [], summary: {} };
  let viewMode = localStorage.getItem("jm_view_mode") || "flat";
  let selectedCanvasProfile = "";
  let currentLogJobId = null;
  let currentPreviewJob = null;
  let toastTimer = null;
  let loginPollTimer = null;
  let currentLoginUrl = "";

  const $ = (id) => document.getElementById(id);

  // Fallback for browsers without <dialog closedby="any">
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => { pressedOutside = outside(e, dialog); });
      dialog.addEventListener("pointerup", (e) => { if (pressedOutside && outside(e, dialog)) dialog.close(); });
    }
  }

  // Clear dialog returnValue on close to avoid stale values
  for (const dialog of document.querySelectorAll("dialog")) {
    dialog.addEventListener("close", () => {
      dialog.returnValue = "";
      if (dialog.id === "preview-dialog") {
        const v = $("preview-video");
        v.pause();
        v.removeAttribute("src");
        v.load();
        currentPreviewJob = null;
      } else if (dialog.id === "log-dialog") {
        currentLogJobId = null;
      } else if (dialog.id === "add-account-dialog") {
        clearInterval(loginPollTimer);
        loginPollTimer = null;
      }
    });
  }

  // Theme toggle
  const savedTheme = localStorage.getItem("jm_theme");
  if (savedTheme === "dark" || savedTheme === "light") {
    document.documentElement.setAttribute("data-theme", savedTheme);
  }
  $("btn-theme-toggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const sysDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const isCurrentlyDark = cur === "dark" || (!cur && sysDark);
    const next = isCurrentlyDark ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("jm_theme", next);
  });

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    if (typeof el.showPopover === "function") {
      try { el.showPopover(); } catch { /* already open */ }
    } else {
      el.classList.add(":popover-open");
    }
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      if (typeof el.hidePopover === "function") {
        try { el.hidePopover(); } catch { /* closed */ }
      } else {
        el.classList.remove(":popover-open");
      }
    }, 2600);
  }

  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtTime(ts) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    const hh = String(d.getHours()).padStart(2, "0");
    const mi = String(d.getMinutes()).padStart(2, "0");
    return `${mm}-${dd} ${hh}:${mi}`;
  }

  function fmtDurationElapsed(startSec, endSec) {
    if (!startSec) return "";
    const diff = Math.max(0, Math.floor((endSec || Date.now() / 1000) - startSec));
    const m = Math.floor(diff / 60);
    const s = diff % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function fmtCredits(v) {
    if (v === null || v === undefined || v === "") return "—";
    const n = Number(v);
    return Number.isFinite(n) ? n.toLocaleString("zh-CN") : String(v);
  }

  function copyText(text, label) {
    if (!text) return;
    navigator.clipboard.writeText(text).then(
      () => showToast(`已复制 ${label || text}`),
      () => showToast("复制失败，请手动选中复制")
    );
  }

  function countCanvasesByProfile() {
    const map = {};
    for (const c of lastState.canvases || []) {
      const p = c.profile || "";
      map[p] = (map[p] || 0) + 1;
    }
    return map;
  }

  function nextFreeProfileName() {
    const used = new Set((lastState.accounts || []).map((a) => a.profile));
    for (const c of lastState.canvases || []) {
      if (c.profile) used.add(c.profile);
    }
    if (!used.has("default")) return "default";
    for (let i = 2; i < 99; i++) {
      const candidate = `account${i}`;
      if (!used.has(candidate)) return candidate;
    }
    return "account2";
  }

  function setProfileFilter(profile) {
    const next = selectedCanvasProfile === profile ? "" : profile;
    selectedCanvasProfile = next;
    $("filter-profile").value = next;
    renderAccounts(lastState.accounts || []);
    renderCanvases(lastState.canvases || []);
    fetchState();
  }

  function renderAccounts(accounts) {
    const strip = $("accounts-strip");
    const sel = $("filter-profile");
    const curVal = sel.value;
    const knownProfiles = new Set((accounts || []).map((a) => a.profile));
    for (const j of lastState.jobs || []) {
      if (j.profile) knownProfiles.add(j.profile);
    }
    for (const c of lastState.canvases || []) {
      if (c.profile) knownProfiles.add(c.profile);
    }
    const opts = ['<option value="">全部账号</option>']
      .concat([...knownProfiles].sort().map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`));
    sel.innerHTML = opts.join("");
    sel.value = knownProfiles.has(curVal) ? curVal : "";

    const canvasCounts = countCanvasesByProfile();
    if (!accounts || accounts.length === 0) {
      strip.innerHTML = `<span class="account-placeholder">暂无缓存余额，点击「刷新余额」读取最新即梦账号积分。</span>
        <button type="button" class="account-chip account-chip-add" data-open-add-account="1">+ 绑定新账号</button>`;
      return;
    }

    const chips = accounts.map((a) => {
      const creditsNum = Number(a.available_credits || 0);
      const lowCls = creditsNum < 200 ? "acc-low" : "";
      const vip = a.vip_level ? `<span class="vip-tag">${escapeHtml(a.vip_level.toUpperCase())}</span>` : "";
      const cnt = canvasCounts[a.profile] || 0;
      const isActive = selectedCanvasProfile === a.profile;
      return `
        <button type="button" class="account-chip${isActive ? " active" : ""}" data-select-profile="${escapeHtml(a.profile)}" title="点击仅查看该账号的任务与画布">
          <span>${escapeHtml(a.display_name || a.profile)} · ${escapeHtml(a.profile)}</span>
          ${vip}
          <strong class="${lowCls}">${fmtCredits(a.available_credits)} 积分</strong>
          <span class="acc-count">${cnt} 画布</span>
        </button>
      `;
    });
    chips.push(`<button type="button" class="account-chip account-chip-add" data-open-add-account="1">+ 绑定新账号</button>`);
    strip.innerHTML = chips.join("");
  }

  function renderSummary(summary) {
    $("kpi-running").textContent = String(summary.running || 0);
    $("kpi-prep").textContent = String(summary.prep || 0);
    $("kpi-succeeded").textContent = String(summary.succeeded || 0);
    $("kpi-attention").textContent = String(summary.attention || 0);

    const activeFilter = $("filter-status").value;
    for (const card of document.querySelectorAll(".kpi-card")) {
      card.classList.toggle("active", card.dataset.filter === activeFilter && activeFilter !== "");
    }
  }

  function buildJobRowHtml(j) {
    const meta = STATUS_META[j.status] || { label: j.status || "未知", cls: "status-prep", active: false };
    const dot = meta.active ? `<span class="pulse-dot" aria-hidden="true"></span>` : "";
    const showTimer = j.started_at && (meta.active || j.finished_at);
    const timerHtml = showTimer
      ? `<span class="elapsed-timer" data-start="${j.started_at}" data-end="${j.finished_at || ""}">${fmtDurationElapsed(j.started_at, j.finished_at)}</span>`
      : "";

    const quoteTxt = j.quoted_credits != null ? `报价 ${j.quoted_credits}` : "未报价";
    const ceilTxt = j.credit_ceiling ? `上限 ${j.credit_ceiling}` : "";
    const actualTxt = j.actual_credits != null ? ` · 实扣 ${j.actual_credits}` : "";

    const canvasBtn = j.canvas_url
      ? `<a class="btn btn-primary btn-sm" href="${escapeHtml(j.canvas_url)}" target="_blank" rel="noopener noreferrer">打开即梦画布 ↗</a>`
      : `<span class="empty-hint">画布创建中…</span>`;

    const nodeChip = j.node_id
      ? `<button type="button" class="node-chip" data-copy="${escapeHtml(j.node_id)}" title="点击复制 nodeId">${escapeHtml(j.node_id)}</button>`
      : "";

    const actions = [];
    if (j.status === "succeeded" || j.output_mp4) {
      actions.push(`<button type="button" class="btn btn-secondary btn-sm" data-action="preview" data-id="${escapeHtml(j.job_id)}">看片/拼图</button>`);
    }
    actions.push(`<button type="button" class="btn btn-secondary btn-sm" data-action="log" data-id="${escapeHtml(j.job_id)}">日志</button>`);
    if (j.output_mp4 || j.final_prompt_file || j.prompt_file) {
      const targetPath = j.output_mp4 || j.final_prompt_file || j.prompt_file;
      actions.push(`<button type="button" class="btn btn-secondary btn-sm" data-action="folder" data-path="${escapeHtml(targetPath)}">目录</button>`);
    }
    if (j.status === "timeout_recoverable" && j.submit_id) {
      actions.push(`<button type="button" class="btn btn-warn btn-sm" data-action="resume" data-id="${escapeHtml(j.job_id)}">安全续等</button>`);
    }

    const detailHtml = j.stage_detail ? `<div class="status-detail">${escapeHtml(j.stage_detail)}</div>` : "";
    const errHtml = j.error_message ? `<div class="status-err-text">${escapeHtml(j.error_message)}</div>` : "";

    return `
      <tr>
        <th scope="row">
          <div class="project-title">${escapeHtml(j.project_name || "未命名项目")}</div>
          <div class="act-meta">
            <span class="tag">${escapeHtml(j.act_label || j.title || "单幕")}</span>
            <span>${escapeHtml(j.version || "v1")}</span>
            <span>· ${fmtTime(j.created_at)}</span>
          </div>
          ${j.title && j.title !== j.act_label ? `<div class="status-detail">${escapeHtml(j.title)}</div>` : ""}
        </th>
        <td>
          <div>
            <span class="status-pill ${meta.cls}">${dot}${escapeHtml(meta.label)}</span>
            ${timerHtml}
          </div>
          ${detailHtml}
          ${errHtml}
        </td>
        <td>
          <div class="spec-line">${escapeHtml(j.model || "")} · ${escapeHtml(j.ratio || "")} · ${escapeHtml(j.resolution || "")} · ${j.duration || 0}s</div>
          <div class="credits-line"><span class="tag">${escapeHtml(j.profile || "default")}</span> ${quoteTxt}${ceilTxt ? " / " + ceilTxt : ""}${actualTxt} 积分</div>
        </td>
        <td>
          <div class="canvas-cell-inner">
            ${canvasBtn}
            ${nodeChip}
          </div>
        </td>
        <td>
          <div class="actions-group">${actions.join("")}</div>
        </td>
      </tr>
    `;
  }

  function renderJobs(jobs) {
    const tbody = $("jobs-tbody");
    $("jobs-count").textContent = `${jobs.length} 条任务`;
    if (!jobs.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="5">当前筛选条件下暂无任务。提交新任务后，所有并行行会第一时间出现在这里。</td></tr>`;
      return;
    }

    if (viewMode === "grouped") {
      const groups = new Map();
      for (const j of jobs) {
        const key = `${j.project_name || "未命名项目"}::${j.project_id || j.batch_id || "none"}`;
        if (!groups.has(key)) groups.set(key, { name: j.project_name || "未命名项目", url: j.canvas_url, items: [] });
        const g = groups.get(key);
        if (!g.url && j.canvas_url) g.url = j.canvas_url;
        g.items.push(j);
      }
      const chunks = [];
      for (const g of groups.values()) {
        const link = g.url
          ? `<a class="btn btn-secondary btn-sm" href="${escapeHtml(g.url)}" target="_blank" rel="noopener noreferrer">打开该项目画布 ↗</a>`
          : "";
        chunks.push(`
          <tr class="group-header-row">
            <td colspan="5">
              <div class="group-header-inner">
                <span>📁 ${escapeHtml(g.name)}（${g.items.length} 条）</span>
                ${link}
              </div>
            </td>
          </tr>
        `);
        for (const item of g.items) chunks.push(buildJobRowHtml(item));
      }
      tbody.innerHTML = chunks.join("");
    } else {
      tbody.innerHTML = jobs.map(buildJobRowHtml).join("");
    }
  }

  function renderCanvases(canvases) {
    const list = canvases || [];
    const counts = {};
    const names = {};
    for (const a of lastState.accounts || []) {
      names[a.profile] = a.display_name ? `${a.display_name} · ${a.profile}` : a.profile;
    }
    for (const c of list) {
      const p = c.profile || "";
      counts[p] = (counts[p] || 0) + 1;
      if (!names[p]) names[p] = p || "未标注";
    }
    const profiles = Object.keys(names).sort((a, b) => {
      const order = { default: 0 };
      return (order[a] ?? 1) - (order[b] ?? 1) || a.localeCompare(b);
    });

    const tabsEl = $("canvas-tabs");
    if (tabsEl) {
      const tabItems = [
        `<button type="button" role="tab" aria-selected="${selectedCanvasProfile === ""}" class="canvas-tab${selectedCanvasProfile === "" ? " active" : ""}" data-canvas-tab="">全部账号 (${list.length})</button>`,
        ...profiles.map((p) => `<button type="button" role="tab" aria-selected="${selectedCanvasProfile === p}" class="canvas-tab${selectedCanvasProfile === p ? " active" : ""}" data-canvas-tab="${escapeHtml(p)}">${escapeHtml(names[p])} (${counts[p] || 0})</button>`),
      ];
      tabsEl.innerHTML = tabItems.join("");
    }

    const filtered = selectedCanvasProfile
      ? list.filter((c) => (c.profile || "") === selectedCanvasProfile)
      : list;

    $("canvases-count").textContent = selectedCanvasProfile
      ? `${filtered.length} / ${list.length} 个画布`
      : `${list.length} 个画布`;
    const grid = $("canvases-grid");
    if (!filtered.length) {
      grid.innerHTML = `<p class="empty-hint">该账号暂无已同步画布。点击右上角「同步即梦画布」可立即拉取。</p>`;
      return;
    }
    grid.innerHTML = filtered.map((c) => `
      <article class="canvas-card">
        <div class="canvas-card-title">${escapeHtml(c.canvas_name || c.project_name || c.project_id)}</div>
        <div class="canvas-card-foot">
          <span><span class="tag">${escapeHtml(c.profile || "")}</span> · ${fmtTime(c.updated_at)}</span>
          <a class="btn btn-secondary btn-sm" href="${escapeHtml(c.web_url)}" target="_blank" rel="noopener noreferrer">打开画布 ↗</a>
        </div>
      </article>
    `).join("");
  }

  async function fetchState() {
    const params = new URLSearchParams();
    const st = $("filter-status").value;
    const pf = $("filter-profile").value;
    const q = $("filter-query").value.trim();
    if (st) params.set("status", st);
    if (pf) params.set("profile", pf);
    if (q) params.set("q", q);

    try {
      const resp = await fetch(`/api/state?${params.toString()}`, { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (!data.ok) throw new Error(data.error || "Unknown error");
      lastState = data;
      $("live-dot").classList.remove("offline");
      $("live-status-text").textContent = `在线 · 上次同步 ${new Date().toLocaleTimeString("zh-CN", { hour12: false })}`;
      renderSummary(data.summary || {});
      renderAccounts(data.accounts || []);
      renderJobs(data.jobs || []);
      renderCanvases(data.canvases || []);
      if (currentLogJobId) loadLogDetail(currentLogJobId);
    } catch {
      $("live-dot").classList.add("offline");
      $("live-status-text").textContent = "本地服务断开，正在重连…";
    }
  }

  async function openPreview(jobId) {
    const job = (lastState.jobs || []).find((x) => x.job_id === jobId);
    if (!job) return;
    currentPreviewJob = job;
    $("preview-title").textContent = `${job.project_name} · ${job.act_label || job.title}`;
    $("preview-meta").textContent = `${job.model} · ${job.ratio} · ${job.resolution} · ${job.duration}s · ${job.profile} · nodeId=${job.node_id || "—"}`;
    const link = $("preview-canvas-link");
    if (job.canvas_url) {
      link.href = job.canvas_url;
      link.style.display = "inline-flex";
    } else {
      link.style.display = "none";
    }
    const video = $("preview-video");
    if (job.output_mp4) {
      video.src = `/api/media?path=${encodeURIComponent(job.output_mp4)}`;
      video.style.display = "block";
    } else {
      video.removeAttribute("src");
      video.style.display = "none";
    }
    const sheet = $("preview-sheet");
    if (job.contact_sheet) {
      sheet.src = `/api/media?path=${encodeURIComponent(job.contact_sheet)}`;
      sheet.style.display = "block";
    } else {
      sheet.style.display = "none";
    }

    let fpText = "";
    if (job.ffprobe_json) {
      try {
        const fp = JSON.parse(job.ffprobe_json);
        fpText = `${fp.width || "?"}×${fp.height || "?"} · ${fp.duration || "?"}s · avg_fps=${fp.avg_fps || "?"} · size=${fp.size_mb || "?"}MB · sha256=${(fp.sha256 || "").slice(0, 16)}…`;
      } catch {
        fpText = "";
      }
    }
    $("preview-ffprobe").textContent = fpText;

    const trBox = $("preview-transcript");
    trBox.textContent = "加载转写中…";
    $("preview-dialog").showModal();

    try {
      const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/transcript`);
      const data = await resp.json();
      if (data.has_transcript && data.segments && data.segments.length) {
        trBox.innerHTML = data.segments.map((s) => `
          <div class="seg-item">
            <span class="seg-time">${Number(s.start || 0).toFixed(2)}s</span>
            <span>${escapeHtml(s.text || "")}</span>
          </div>
        `).join("");
      } else {
        trBox.innerHTML = `<span class="empty-hint">暂无词级转写文件。</span>`;
      }
    } catch {
      trBox.innerHTML = `<span class="empty-hint">读取转写失败。</span>`;
    }
  }

  async function loadLogDetail(jobId) {
    try {
      const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/log`, { cache: "no-store" });
      const data = await resp.json();
      if (!data.ok) return;
      const j = data.job;
      $("log-title").textContent = `日志排障 · ${j.project_name} · ${j.act_label || j.title}`;
      $("log-meta").textContent = `状态：${(STATUS_META[j.status] || {}).label || j.status} · ${j.stage_detail || ""}`;
      const link = $("log-canvas-link");
      if (j.canvas_url) {
        link.href = j.canvas_url;
        link.style.display = "inline-flex";
      } else {
        link.style.display = "none";
      }
      const idPairs = [
        ["profile", j.profile],
        ["projectId", j.project_id],
        ["nodeId", j.node_id],
        ["submitId", j.submit_id],
        ["resourceId", j.resource_id],
        ["invocationId", j.invocation_id],
        ["requestId", j.request_id],
      ];
      $("log-ids-grid").innerHTML = idPairs.map(([k, v]) => `
        <div class="id-box"><span>${k}</span><code>${escapeHtml(v || "—")}</code></div>
      `).join("");
      $("log-content").textContent = data.log_text || "暂无日志输出。";
      $("log-prompt").textContent = data.prompt_preview || "暂无提示词正文。";
    } catch {
      // silent retry on next poll
    }
  }

  async function openLog(jobId) {
    currentLogJobId = jobId;
    await loadLogDetail(jobId);
    $("log-dialog").showModal();
  }

  async function openFolder(path) {
    const resp = await fetch("/api/open-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    const data = await resp.json();
    showToast(data.ok ? "已在资源管理器打开" : `打开失败: ${data.error || ""}`);
  }

  async function resumeJob(jobId) {
    const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/resume`, { method: "POST" });
    const data = await resp.json();
    showToast(data.ok ? "已发起安全续等（只读 wait，绝不重复扣费）" : `无法续等: ${data.error || ""}`);
    fetchState();
  }

  // Event delegation on table body
  $("jobs-tbody").addEventListener("click", (e) => {
    const copyBtn = e.target.closest("[data-copy]");
    if (copyBtn) {
      copyText(copyBtn.dataset.copy, "nodeId");
      return;
    }
    const actBtn = e.target.closest("[data-action]");
    if (!actBtn) return;
    const action = actBtn.dataset.action;
    if (action === "preview") openPreview(actBtn.dataset.id);
    else if (action === "log") openLog(actBtn.dataset.id);
    else if (action === "folder") openFolder(actBtn.dataset.path);
    else if (action === "resume") resumeJob(actBtn.dataset.id);
  });

  $("preview-open-folder").addEventListener("click", () => {
    if (currentPreviewJob) {
      openFolder(currentPreviewJob.output_mp4 || currentPreviewJob.final_prompt_file);
    }
  });

  $("log-refresh-btn").addEventListener("click", () => {
    if (currentLogJobId) loadLogDetail(currentLogJobId);
  });

  function openAddAccountDialog() {
    clearInterval(loginPollTimer);
    loginPollTimer = null;
    currentLoginUrl = "";
    $("new-profile-name").value = nextFreeProfileName();
    $("new-profile-force").checked = false;
    $("login-challenge-box").hidden = true;
    $("login-user-code-wrap").hidden = true;
    const statusEl = $("login-poll-status");
    statusEl.textContent = "";
    statusEl.className = "login-poll-status";
    $("btn-start-login").disabled = false;
    $("btn-start-login").textContent = "生成官方授权链接";
    $("add-account-dialog").showModal();
  }

  function startLoginPolling(profile) {
    clearInterval(loginPollTimer);
    const statusEl = $("login-poll-status");
    loginPollTimer = setInterval(async () => {
      try {
        const resp = await fetch(`/api/accounts/login-status?profile=${encodeURIComponent(profile)}`, { cache: "no-store" });
        const data = await resp.json();
        const sess = (data || {}).session || {};
        if (sess.status === "logged_in") {
          clearInterval(loginPollTimer);
          loginPollTimer = null;
          statusEl.textContent = sess.message || "绑定成功，已自动同步余额与画布！";
          statusEl.className = "login-poll-status ok";
          showToast(`账号 ${profile} 绑定成功！`);
          await fetchState();
        } else if (sess.status === "failed") {
          clearInterval(loginPollTimer);
          loginPollTimer = null;
          statusEl.textContent = sess.message || "授权未完成";
          statusEl.className = "login-poll-status err";
          $("btn-start-login").disabled = false;
          $("btn-start-login").textContent = "重新生成授权链接";
        } else if (sess.status === "waiting") {
          statusEl.textContent = sess.message || "等待手机扫码 / 网页确认授权…";
          statusEl.className = "login-poll-status";
        }
      } catch {
        // ignore transient network error
      }
    }, 2000);
  }

  // Account strip & canvas tabs delegation
  $("accounts-strip").addEventListener("click", (e) => {
    const addBtn = e.target.closest("[data-open-add-account]");
    if (addBtn) {
      openAddAccountDialog();
      return;
    }
    const profBtn = e.target.closest("[data-select-profile]");
    if (profBtn) {
      setProfileFilter(profBtn.dataset.selectProfile);
    }
  });

  $("canvas-tabs").addEventListener("click", (e) => {
    const tab = e.target.closest("[data-canvas-tab]");
    if (!tab) return;
    selectedCanvasProfile = tab.dataset.canvasTab;
    $("filter-profile").value = selectedCanvasProfile;
    renderAccounts(lastState.accounts || []);
    renderCanvases(lastState.canvases || []);
    fetchState();
  });

  $("btn-add-account").addEventListener("click", openAddAccountDialog);

  $("btn-copy-login-link").addEventListener("click", () => {
    copyText(currentLoginUrl, "官方授权链接（建议粘贴到无痕窗口）");
  });

  $("add-account-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const profile = $("new-profile-name").value.trim();
    const force = $("new-profile-force").checked;
    const btn = $("btn-start-login");
    const box = $("login-challenge-box");
    const statusEl = $("login-poll-status");
    if (!profile) return;

    btn.disabled = true;
    btn.textContent = "正在生成…";
    statusEl.textContent = "";
    statusEl.className = "login-poll-status";

    try {
      const resp = await fetch("/api/accounts/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile, force }),
      });
      const data = await resp.json();
      if (!data.ok) {
        box.hidden = false;
        statusEl.textContent = data.error || "发起授权失败";
        statusEl.className = "login-poll-status err";
        btn.disabled = false;
        btn.textContent = "生成官方授权链接";
        return;
      }

      if (data.status === "logged_in") {
        box.hidden = false;
        $("login-verify-link").style.display = "none";
        $("btn-copy-login-link").style.display = "none";
        $("login-user-code-wrap").hidden = true;
        statusEl.textContent = data.message || "该账号已登录，已自动刷新余额与画布！";
        statusEl.className = "login-poll-status ok";
        btn.disabled = false;
        btn.textContent = "生成官方授权链接";
        await fetchState();
        showToast(`${profile} 已就绪`);
        return;
      }

      currentLoginUrl = data.verificationUriComplete || data.verificationUri || "";
      box.hidden = false;
      const linkEl = $("login-verify-link");
      linkEl.href = currentLoginUrl;
      linkEl.style.display = "inline-flex";
      $("btn-copy-login-link").style.display = "inline-flex";

      if (data.userCode) {
        $("login-user-code").textContent = data.userCode;
        $("login-user-code-wrap").hidden = false;
      } else {
        $("login-user-code-wrap").hidden = true;
      }
      statusEl.textContent = "等待手机扫码 / 网页确认授权（自动监听最长 5 分钟）…";
      btn.textContent = "监听授权中…";
      startLoginPolling(profile);
    } catch (err) {
      box.hidden = false;
      statusEl.textContent = `网络错误: ${err}`;
      statusEl.className = "login-poll-status err";
      btn.disabled = false;
      btn.textContent = "生成官方授权链接";
    }
  });

  // Top action buttons
  $("btn-refresh-accounts").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "刷新中…";
    try {
      const resp = await fetch("/api/accounts/refresh", { method: "POST" });
      const data = await resp.json();
      if (data.ok) {
        renderAccounts(data.accounts || []);
        const errCnt = (data.errors || []).length;
        showToast(errCnt ? `余额已刷新（${errCnt} 个账号失败）` : "账号余额已刷新");
      } else {
        showToast("刷新失败");
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "刷新余额";
    }
  });

  $("btn-sync-canvases").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "同步中…";
    try {
      const resp = await fetch("/api/canvases/sync", { method: "POST" });
      const data = await resp.json();
      if (data.ok) {
        renderCanvases(data.canvases || []);
        showToast(`已同步 ${data.synced || 0} 个即梦画布`);
      } else {
        showToast("同步失败");
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "同步即梦画布";
    }
  });

  // Filters & KPI cards
  for (const card of document.querySelectorAll(".kpi-card")) {
    card.addEventListener("click", () => {
      const f = card.dataset.filter;
      $("filter-status").value = $("filter-status").value === f ? "" : f;
      fetchState();
    });
  }

  let queryDebounce = null;
  $("filter-query").addEventListener("input", () => {
    clearTimeout(queryDebounce);
    queryDebounce = setTimeout(fetchState, 220);
  });
  $("filter-status").addEventListener("change", fetchState);
  $("filter-profile").addEventListener("change", () => {
    selectedCanvasProfile = $("filter-profile").value;
    renderAccounts(lastState.accounts || []);
    renderCanvases(lastState.canvases || []);
    fetchState();
  });

  for (const btn of document.querySelectorAll(".seg-btn")) {
    btn.classList.toggle("active", btn.dataset.view === viewMode);
    btn.addEventListener("click", () => {
      viewMode = btn.dataset.view;
      localStorage.setItem("jm_view_mode", viewMode);
      for (const b of document.querySelectorAll(".seg-btn")) {
        b.classList.toggle("active", b.dataset.view === viewMode);
      }
      renderJobs(lastState.jobs || []);
    });
  }

  // Live 1s elapsed timer tick
  setInterval(() => {
    const now = Date.now() / 1000;
    for (const el of document.querySelectorAll(".elapsed-timer")) {
      const st = Number(el.dataset.start);
      const ed = el.dataset.end ? Number(el.dataset.end) : null;
      if (st && !ed) {
        el.textContent = fmtDurationElapsed(st, now);
      }
    }
  }, 1000);

  // Initial fetch & 2.5s auto-sync
  fetchState();
  setInterval(fetchState, 2500);
})();
