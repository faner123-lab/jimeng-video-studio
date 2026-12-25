# 即梦半智能爆款视频流水线 & 出片工作台（v5.0 · Antigravity 单窗口版）

从**爆款文案控度改写 → 原创 IP/场景定妆生图 → 电影分镜提示词与 `0.08s` 机械门禁 → 即梦后台异步直提（可选配原生出片工作台）→ 本地 720p/1080p 精剪交付**，**所有操作窗口全部收敛在 Antigravity（反重力）一个窗口内完成**。

> 底层生图依然通过 **PixRelay** 静默驱动本机已登录的 **Codex CLI**（免 `OPENAI_API_KEY`），但用户全程无需切换窗口、无需手动复制任务单到 Codex Desktop。
> **「即梦出片工作台」为可选组件**：发链接给反重力安装时会弹窗二选一——**愿意装就装完整版（推荐），不愿意装就选精简纯技能版，以后随时可以无缝补装或关闭**。

---

## 为什么和旧版「5 赛道学员包」分开建仓？

旧仓库 [`faner123-lab/daihuo-student-pack`](https://github.com/faner123-lab/daihuo-student-pack) 面向多赛道入门教学（3D 干货 / 墨线健身 / 3D 剧情 / 阿炎日漫 / 全栈导演 v4.0）；本仓库（**v5.0**）是架构级大版本升级：

| 对比维度 | 旧版 `daihuo-student-pack` | 新版 `jimeng-video-studio` (v5.0) |
| :--- | :--- | :--- |
| 定位 | 多风格入门模板集合（含 MiniMax H3 / 本地合成） | **即梦 HappyWan / Seedance 半智能工业化全流程** |
| 交互窗口 | 需配合多工具/多脚本切换 | **纯 Antigravity 单窗口闭环**（PixRelay 后台静默调 Codex） |
| 可视化工作台 | 无 | **可选内置原生 MCP App「即梦出片工作台」**（侧栏/聊天框 + 浏览器 `8777`） |
| 调度与成本风控 | 人工复制提示词提交 | `run_dreamina_job.py` 后台异步直提、**超预算 0 扣费硬拦截、幂等续等、12 帧拼图 + Whisper 转写** |
| 共存性 | 独立技能名 | **插件名与全部技能完全无冲突，可同时安装共存** |

---

## 一、核心三阶段流水线（全自动路由）

| 阶段 | 内置技能 | 做什么 |
| :--- | :--- | :--- |
| **阶段①｜爆款文案改写** | `viral-script-rewriter` | 锁死爆款骨架节拍、去重率 `65%–75%`（重合率 `15%–25%`）、高危医疗词/粗口清零、文画 1:1 咬合，支持一键导出 **A4 横版 Word 左右对照稿** |
| **阶段②｜资产定妆生图** | `pixrelay-img` | 后台静默驱动本机 Codex CLI `image_gen`（免 Key），完成原创 IP 双态母图、空景主景图、大字实景道具图与 `3:4` 封面生图 |
| **阶段③｜分镜、直提与精剪** | `jimeng-video-director`（可选联动 `jimeng-workbench-ops`） | `4 步生成式思考链` + `1+N` 三维动势分镜 + `lint_prompts.py v3.3` 机械门禁 + `run_dreamina_job.py` 后台直提（主力 `dreamina_happywan` `480P` ≤25s / 备选 `seedance_2.5_flash`）+ 本地 `24fps CFR` 抗卡顿精剪与两层缓存快改 |

同时内置 **`plugin/rules/AGENTS.md` 三阶段自动路由规则**，在 Antigravity 里直接说需求即可自动亮牌匹配对应技能，无需手动打 `/`。

---

## 二、可选组件：「即梦出片工作台」（装不装自由选）

| 安装模式 | 包含内容 | 适合谁 |
| :--- | :--- | :--- |
| **完整版（推荐）** | 三阶段全套技能 + 自动路由规则 + `lint_prompts.py` + `run_dreamina_job.py` + **原生 MCP App 工作台（侧栏/聊天框 + 浏览器 `8777`）** | 经常跑多幕并行任务、多即梦账号切换扫码、想直观盯进度和看 12 帧拼图的同学 |
| **精简纯技能版**（`-SkipWorkbench` / `--skip-workbench`） | 三阶段全套技能 + 自动路由规则 + `lint_prompts.py` + `run_dreamina_job.py` + 通用知识库（**不装工作台 MCP 与 `8777` 服务**） | 只想要纯技能和提示词/直提流程、免重启立即可用、以后需要再补装工作台的同学 |

**完整版工作台功能一览**：
- **双形态共享同一 SQLite WAL 数据库**：Antigravity 左侧栏全页 / 右侧边栏 `+` 菜单 / 聊天框说 **「打开即梦出片工作台」**，以及浏览器伴侣版 `http://127.0.0.1:8777`。
- **多账号隔离与扫码绑定**：支持 `default`、`account2`、`account3`……独立 profile 扫码授权、实时积分余额刷新、一键同步跨账号最近画布。
- **多任务并发实时监控**：3 秒自动同步上传/草稿回读/核价/云端生成/下载/转写状态、一键直达对应即梦画布、复制 `nodeId`、查看 12 帧质检拼图与运行日志。
- **4 条硬安全锁**：`credit_ceiling` 超预算 0 扣费硬拦截、`creditConfirmationToken` 仅驻内存绝不落盘、`submitId` 先落盘幂等（超时点 **「安全续等」** 绝不重复扣费）、安全路径限制防越界访问。

---

## 三、1 分钟快速开始（直接丢给 Antigravity，自动弹窗选装不装工作台）

打开 **Antigravity（反重力）** 新建对话，复制下面整段（或打开 [`给反重力的启动提示词.txt`](./给反重力的启动提示词.txt)）：

```text
我要在反重力（Antigravity）里部署这套 v5.0「即梦半智能爆款视频流水线」（全程只在反重力一个窗口里操作）。

仓库地址：https://github.com/faner123-lab/jimeng-video-studio

请你按下面顺序帮我自动装好并检查，不要让我手动找隐藏目录：

1. 如果我电脑上还没有下载这个仓库，请先帮我 git clone 到合适目录（若网络受阻，只用一句话告诉我用浏览器下载 ZIP 后拖进对话）。
2. 阅读仓库里的 INSTALL_FOR_AI.md，**在运行安装脚本之前**，先弹出选择题卡片让我选要不要一并安装「即梦出片工作台」（可选组件）：
   - **完整版（推荐）**：全套三阶段视频流水线技能 ＋ **即梦出片工作台**（Antigravity 原生看板、多账号扫码绑定与余额监控、多任务进度与一键直达画布、浏览器伴侣版）
   - **精简纯技能版（不装工作台）**：只装文案改写 + PixRelay 静默生图 + 即梦总导演/门禁/直提精剪技能（免重启即用、不启本地 8777 服务；以后随时可补装工作台）
3. 按我的选择运行对应系统的安装脚本（Windows 运行 `install.ps1`，精简版加 `-SkipWorkbench`；Mac/Linux 运行 `install.sh`，精简版加 `--skip-workbench`），自动装好运行目录（`~/jimeng-studio`，或按我指定的盘符）以及 Antigravity 插件（`~/.gemini/config/plugins/jimeng-video-studio/`）。不要修改我的 `config.json`，也不要读取或打印任何密钥文件。
4. 运行只读环境自检脚本 `check_env.py`，帮我逐项列出哪些已就绪、哪些还需要补装（如 Python 依赖包、ffmpeg、dreamina-canvas 1.6.0+、以及用于后台静默生图的 Codex CLI + PixRelay 注册命令 `npx -y pixrelay install --harness antigravity --scope user`）。
5. 最后告诉我当前模式的生效方式（如果装了工作台，提醒我刷新/重启一次 Antigravity 即可在左侧栏和右侧栏看到「即梦出片工作台」；如果选了精简纯技能版，说明无需重启立即可用、以后随时可补装），并直接用选择题问我这次想从哪一步开始：① 改写爆款文案 ② 用 PixRelay 设计原创 IP 定妆图/场景图 ③ 直接做即梦分镜策划与出片。
```

### 手动安装（可选）

- **Windows PowerShell**：
  ```powershell
  # 完整版（含即梦出片工作台）
  powershell -ExecutionPolicy Bypass -File .\install.ps1
  # 精简纯技能版（不装工作台）
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -SkipWorkbench
  # 可选：自定义运行与项目目录（推荐大空间磁盘）
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -StudioDir "D:\jimeng-studio"
  ```
- **macOS / Linux**：
  ```bash
  # 完整版（含即梦出片工作台）
  bash ./install.sh
  # 精简纯技能版（不装工作台）
  bash ./install.sh --skip-workbench
  # 可选：自定义运行目录
  bash ./install.sh --studio-dir "$HOME/jimeng-studio"
  ```

安装脚本在**首次安装、升级与两种模式互切**时，均**绝不覆盖**你的 `projects/`、`assets/`、`knowledge/lessons-learned.md` 和 `runtime/dreamina_jobs.db`，也**绝不修改** `~/.gemini/config/config.json`。

---

## 四、前置外部依赖清单

1. **Python 3.10+**（最低 3.8）及依赖包：`pillow`、`numpy`、`python-docx`、`faster-whisper`
2. **FFmpeg & FFprobe**（本地抽帧拼图、16kHz WAV 提取与抗卡顿精剪混音）
3. **即梦官方 CLI `dreamina-canvas`（1.6.0+）**：本仓库不包含字节跳动官方二进制，请按官方渠道安装后在工作台扫码绑定（或运行 `dreamina-canvas auth login`）
4. **Node.js 18+ & Codex CLI（仅后台静默生图）**：
   ```bash
   npm i -g @openai/codex
   codex login
   npx -y pixrelay install --harness antigravity --scope user
   ```

随时可运行以下命令做只读零密钥体检：

```bash
python ~/jimeng-studio/scripts/check_env.py
```

---

## 五、仓库结构

```text
jimeng-video-studio/
├── README.md
├── INSTALL_FOR_AI.md
├── AGENTS.md
├── 给反重力的启动提示词.txt
├── install.ps1 / install.sh             # 支持 -SkipWorkbench / --skip-workbench
├── .agents/skills.json
├── plugin/                              # 安装至 ~/.gemini/config/plugins/jimeng-video-studio/
│   ├── plugin.json
│   ├── mcp_config.template.json         # 仅完整版渲染为 mcp_config.json
│   ├── assets/logo.svg
│   ├── rules/AGENTS.md                  # 三阶段自动路由与护城河规则
│   └── skills/
│       ├── viral-script-rewriter/       # 阶段① 文案控度改写 + Word 左右对照导出
│       ├── pixrelay-img/                # 阶段② PixRelay 静默生图（MIT · gnipbao/PixRelay）
│       ├── jimeng-video-director/       # 阶段③ 即梦 v4.1 总导演 + 01~05 手册
│       └── jimeng-workbench-ops/        # （可选）原生工作台快捷入口
└── studio/                              # 无损部署至 ~/jimeng-studio（可自定义）
    ├── 启动即梦工作台.bat                # （可选）浏览器伴侣版启动器
    ├── workbench/                       # db.py 必装；HTTP 8777 + MCP App 为可选组件
    ├── scripts/                         # run_dreamina_job.py / lint_prompts.py / check_env.py
    ├── knowledge/                       # 通用机制库 / 转场库 / 文案库 / 风格库 / 经验沉淀模板
    ├── templates/spec-example.json      # 任务清单示例
    ├── assets/characters/ & voices/     # 空白模板（不含任何私人 IP/干声）
    └── projects/                        # 空白项目归档目录
```

---

## 六、更新与鸣谢

- **无损升级 / 随时切换模式**：在仓库目录执行 `git pull`，再按需要运行 `install.ps1`（或加 `-SkipWorkbench`）/ `bash install.sh`（或加 `--skip-workbench`）即可；既有项目、IP 素材、声音库、经验库和任务数据库全部保留。
- **鸣谢**：`pixrelay-img` 技能遵循 MIT 协议，来自开源项目 [gnipbao/PixRelay](https://github.com/gnipbao/PixRelay)（底层基于本地 Codex CLI）。
