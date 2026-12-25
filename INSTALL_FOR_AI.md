# 给 Antigravity（反重力）的自动安装与自检说明（INSTALL_FOR_AI）

当用户把本仓库地址或压缩包交给你安装时，请严格按以下 5 步完成（**绝不修改 `~/.gemini/config/config.json`，绝不读取或打印任何密钥文件**）：

1. **获取仓库**：
   - 若用户尚未下载：优先 `git clone https://github.com/faner123-lab/jimeng-video-studio.git`；若网络受阻，请用一句话提醒用户在浏览器下载 ZIP 后拖入对话。
2. **运行安装脚本**：
   - **Windows**：
     ```powershell
     powershell -ExecutionPolicy Bypass -File .\install.ps1
     ```
     （若用户希望把视频项目/资产放在 D 盘，可加 `-StudioDir "D:\jimeng-studio"`。）
   - **macOS / Linux**：
     ```bash
     bash ./install.sh
     ```
     （可用 `--studio-dir /your/path` 自定义运行目录。）
   - 安装脚本是**无损幂等**的：重复运行只更新脚本/工作台/技能，**绝不覆盖**用户的 `projects/`、`assets/`、`knowledge/lessons-learned.md` 和 `runtime/dreamina_jobs.db`。
3. **根据自检报告逐项引导补齐外部依赖**（只提示缺失项，已就绪项直接跳过）：
   - Python 包：`python -m pip install pillow numpy python-docx faster-whisper`
   - `ffmpeg` / `ffprobe`：Windows `winget install Gyan.FFmpeg`，macOS `brew install ffmpeg`，Linux `sudo apt install ffmpeg`
   - 即梦官方 CLI `dreamina-canvas` (1.6.0+)：安装完成后，引导用户在「即梦出片工作台」点击 **「+ 绑定新账号」** 扫码授权
   - 静默生图后台依赖（PixRelay + Codex CLI，免 API Key，全程无需手动切 Codex 窗口）：
     1. 安装 Node.js 18+
     2. `npm i -g @openai/codex` 并运行 `codex login` 登录 ChatGPT 账号
     3. 运行 `npx -y pixrelay install --harness antigravity --scope user`（自动把 PixRelay MCP 写入 `~/.gemini/config/mcp_config.json`）
4. **提醒加载原生插件**：
   - 告知用户刷新或重启一次 Antigravity，左侧栏与右侧栏 `+` 菜单即可直接打开 **「即梦出片工作台」**。
5. **启动首条任务**：
   - 询问用户本次想从哪一步开始：
     - **A. 改写爆款文案**（启用 `viral-script-rewriter`）
     - **B. 设计原创 IP 定妆图 / 场景图**（启用 `pixrelay-img`）
     - **C. 文案已定稿，直接分镜策划并走即梦出片**（启用 `jimeng-video-director` + `open_workbench`）
