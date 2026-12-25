# 给 Antigravity（反重力）的自动安装与自检说明（INSTALL_FOR_AI）

当用户把本仓库地址或压缩包交给你安装时，请严格按以下 6 步完成（**绝不修改 `~/.gemini/config/config.json`，绝不读取或打印任何密钥文件**）：

1. **获取仓库**：
   - 若用户尚未下载：优先 `git clone https://github.com/faner123-lab/jimeng-video-studio.git`；若网络受阻，请用一句话提醒用户在浏览器下载 ZIP 后拖入对话。
2. **先让用户选择是否安装「即梦出片工作台」（可选组件）**：
   - **在运行安装脚本前**，优先用原生选择题工具（`ask_question`）弹出二选一卡片：
     1. **`(Recommended) 完整版：全套技能 + 即梦出片工作台`**（包含 Antigravity 侧栏/聊天框原生看板、多账号扫码绑定与余额监控、多任务进度、12 帧拼图及浏览器伴侣版 `8777`）
     2. **`精简纯技能版：不装工作台（仅技能与自动路由规则）`**（免重启立即可用、不装 MCP App 与本地 `8777` 服务；以后随时可不带 `--skip-workbench` 重跑补装）
3. **运行安装脚本**：
   - **Windows**：
     - 完整版：`powershell -ExecutionPolicy Bypass -File .\install.ps1`
     - 精简版：`powershell -ExecutionPolicy Bypass -File .\install.ps1 -SkipWorkbench`
     - （若用户希望把视频项目/资产放在 D 盘，可加 `-StudioDir "D:\jimeng-studio"`。）
   - **macOS / Linux**：
     - 完整版：`bash ./install.sh`
     - 精简版：`bash ./install.sh --skip-workbench`
     - （可用 `--studio-dir /your/path` 自定义运行目录。）
   - 安装脚本是**无损幂等**的：重复运行或在两种模式间切换，**绝不覆盖**用户的 `projects/`、`assets/`、`knowledge/lessons-learned.md` 和 `runtime/dreamina_jobs.db`。
4. **根据自检报告逐项引导补齐外部依赖**（只提示缺失项，已就绪项直接跳过）：
   - Python 包：`python -m pip install pillow numpy python-docx faster-whisper`
   - `ffmpeg` / `ffprobe`：Windows `winget install Gyan.FFmpeg`，macOS `brew install ffmpeg`，Linux `sudo apt install ffmpeg`
   - 即梦官方 CLI `dreamina-canvas` (1.6.0+)：完整版引导用户在「即梦出片工作台」点击 **「+ 绑定新账号」** 扫码授权；精简版引导运行 `dreamina-canvas auth login`
   - 静默生图后台依赖（PixRelay + Codex CLI，免 API Key，全程无需手动切 Codex 窗口）：
     1. 安装 Node.js 18+
     2. `npm i -g @openai/codex` 并运行 `codex login` 登录 ChatGPT 账号
     3. 运行 `npx -y pixrelay install --harness antigravity --scope user`（自动把 PixRelay MCP 写入 `~/.gemini/config/mcp_config.json`）
5. **告知生效方式**：
   - **完整版**：提醒用户刷新或重启一次 Antigravity，左侧栏与右侧栏 `+` 菜单即可直接打开 **「即梦出片工作台」**。
   - **精简纯技能版**：告知用户**无需重启**，全套技能与三阶段路由规则立即生效；以后若想启用工作台，随时不带 `-SkipWorkbench` / `--skip-workbench` 重跑安装脚本即可。
6. **启动首条任务**：
   - 用选择题询问用户本次想从哪一步开始：
     - **A. 改写爆款文案**（启用 `viral-script-rewriter`）
     - **B. 设计原创 IP 定妆图 / 场景图**（启用 `pixrelay-img`）
     - **C. 文案已定稿，直接分镜策划并走即梦出片**（启用 `jimeng-video-director`，完整版可联动 `open_workbench`）
