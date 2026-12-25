# 05｜`run_dreamina_job.py` 后台直提规范与即梦出片工作台操控手册

> 所有即梦 CLI 调用均由 `~/jimeng-studio/scripts/run_dreamina_job.py` 统一调度，并在 Antigravity 原生插件「即梦出片工作台」与浏览器伴侣页 `http://127.0.0.1:8777` 实时同步。本仓库不重新分发字节跳动官方 `dreamina-canvas` 二进制文件与官方说明；请提前安装官方 `dreamina-canvas` CLI（1.6.0+）。

---

## 一、常用子命令

```bash
# 0. 只读环境自检（零密钥读取）
python ~/jimeng-studio/scripts/check_env.py

# 1. 本地预演校验（0 网络写入、0 积分消耗）
python ~/jimeng-studio/scripts/run_dreamina_job.py submit --spec <spec.json> --dry-run

# 2. 经用户确认预算上限后，后台异步正式提交（等待期间 0 轮询、自动唤醒）
python ~/jimeng-studio/scripts/run_dreamina_job.py submit --spec <spec.json> --max-workers 4

# 3. 超时任务按原 submitId 只读续等（绝不重复扣费！）
python ~/jimeng-studio/scripts/run_dreamina_job.py resume --job-id <job_id>

# 4. 已下载原片补跑本地 12 帧拼图 + Whisper 词级转写（0 积分）
python ~/jimeng-studio/scripts/run_dreamina_job.py postprocess --job-id <job_id>

# 5. 查看任务状态 / 刷新多账号积分余额 / 确保工作台在线
python ~/jimeng-studio/scripts/run_dreamina_job.py status --limit 20
python ~/jimeng-studio/scripts/run_dreamina_job.py accounts
python ~/jimeng-studio/scripts/run_dreamina_job.py ensure-workbench
```

---

## 二、`spec.json` 核心字段（模板见 `~/jimeng-studio/templates/spec-example.json`）

| 字段 | 必填 | 说明 |
| :--- | :---: | :--- |
| `project_name` | 是 | 项目名（显示在工作台列表） |
| `project_dir` | 是 | 项目本地目录（会在此生成 `prompts/canvas_assets_map.json` 复用已上传素材） |
| `profile` | 否 | 即梦账号隔离名，默认 `default`；多账号可填 `account2`、`account3` 等 |
| `canvas_id` | 否 | 复用已有画布时填写；省略则新建独立画布（不带 `--use`，防多项目抢绑定） |
| `assets[]` | 是 | `{ "placeholder": "@图片1", "path": "...", "type": "image|audio|video" }`；音频会自动走 `resource upload` → `node create audio --import-kind local_upload` |
| `tasks[]` | 是 | 每幕任务：`act_label`、`title`、`version`、`model`（默认 `dreamina_happywan`）、`mode`（`m2v`）、`ratio`（`16:9`）、`resolution`（HappyWan **必须大写 `480P`**，Seedance **小写 `480p`**）、`duration`（HappyWan `≤ 25`）、`credit_ceiling`（硬预算上限）、`prompt_file`、`prompt_block_index`、`refs` |

---

## 三、多账号绑定与实时监控（全程留在 Antigravity）

1. 在 Antigravity 对话里说 **「打开即梦出片工作台」**（或点击左侧栏 / 右侧边栏 `+` 菜单的「即梦出片工作台」）。
2. 首次登录或新增账号：点击工作台右上角 **「+ 绑定新账号」** → 输入 `default` 或 `account2` → 点击 **「生成官方授权链接」** → 建议复制到浏览器无痕窗口扫码确认，工作台自动监听并在授权完成后同步积分与最近画布。
3. 浏览器伴侣版：Windows 可双击 `~/jimeng-studio/启动即梦工作台.bat`；macOS/Linux 可运行 `bash ~/jimeng-studio/workbench/start_workbench.sh --open-browser`（默认端口 `8777`，可通过环境变量 `JIMENG_WB_PORT` 覆盖）。

---

## 四、4 条不可逾越的安全铁律

1. **硬预算拦截**：`quote > credit_ceiling` 时脚本在 **0 积分消耗处**硬中止并标为 `blocked_over_budget`。
2. **令牌零落盘**：`creditConfirmationToken` 仅驻留内存，绝不写入日志、SQLite 或 JSON 状态文件。
3. **幂等续等**：`node run` 前强制先持久化 `submitId`；遇超时或中断**严禁盲目重提**，一律点击工作台 **「安全续等」** 或运行 `resume --job-id`。
4. **审片防误判**：`faster-whisper` 对同音词/感叹词可能误写，凡仅报同音替换先亲耳听辨原片音画，再决定是否花 20–25 积分跑 4–5s 原生补音。
