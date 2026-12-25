# 即梦半智能视频流水线 & 出片工作台（v5.0 · Antigravity 单窗口工作区规则）

如果用户直接在 **Antigravity** 中打开了本仓库文件夹：

1. **首次使用检测**：先检查 `~/.gemini/config/plugins/jimeng-video-studio/plugin.json` 是否已存在；若尚未安装，请先阅读 [INSTALL_FOR_AI.md](./INSTALL_FOR_AI.md)，用选择题让用户决定是否一并安装**可选组件「即梦出片工作台」**，再运行 `install.ps1` / `install.sh`（不装则加 `-SkipWorkbench` / `--skip-workbench`）。
2. **三阶段单向流水线**（全程留在 Antigravity 单窗口，无需用户手动切 Codex 窗口）：
   - 阶段①｜爆款文案改写 → `plugin/skills/viral-script-rewriter/SKILL.md`
   - 阶段②｜资产定妆生图 → `plugin/skills/pixrelay-img/SKILL.md`（后台静默驱动本机 Codex CLI `image_gen`）
   - 阶段③｜剧情分镜、即梦直提出片与本地精剪 → `plugin/skills/jimeng-video-director/SKILL.md`（若已安装工作台，可联动 `plugin/skills/jimeng-workbench-ops/SKILL.md` 打开原生即梦出片工作台）
3. **安全铁律**：严禁读取、打印或上传任何用户的账号凭据、Cookie、Token 或 `creditConfirmationToken`；发起即梦付费生成前必须经用户确认积分上限（`credit_ceiling`）。
