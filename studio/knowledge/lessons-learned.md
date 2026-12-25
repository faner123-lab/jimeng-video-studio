# 实战复盘与经验沉淀库（Lessons Learned）

> 本文件保存你在日常出片中沉淀的**通用机制（渔）、省分硬坑与易滑音词**。升级仓库时 **绝不会被覆盖**。

---

## 一、v5.0 底座核心已验证基线

- **单窗口全流程闭环**：Antigravity 作为唯一交互窗口，覆盖「阶段① 文案控度改写 → 阶段② PixRelay 静默生图（底层调本机 Codex CLI，免手动开窗口）→ 阶段③ 即梦 v4.1 分镜提示词、`lint_prompts.py v3.3` 门禁、`run_dreamina_job.py` 后台异步直提与本地精剪」。
- **即梦原生工作台**：`http://127.0.0.1:8777` 浏览器版与 Antigravity 侧栏/聊天框原生 MCP App 插件共享同一套 SQLite WAL 数据库（`runtime/dreamina_jobs.db`），实时监控多账号积分余额、多任务进度、一键直达画布、12 帧拼图与安全续等。
- **预算与幂等硬锁**：`credit_ceiling` 超额 0 扣费硬拦截；`creditConfirmationToken` 仅驻内存绝不落盘；`node run` 前先持久化 `submitId`，超时只准 `resume --job-id` 只读续等。
- **音画铁律**：`dreamina_happywan` 分辨率必须大写 `480P`、单幕时长硬控 `≤ 25s`、参考图上限 50 张；`seedance_2.5_flash` 分辨率小写 `480p`、保守控制 `--ref ≤ 7`。音频上传须先 `resource upload` 再 `node create audio --import-kind local_upload`。
- **抗卡顿精剪**：每个即梦原片在 `trim` 前先加 `setpts=N/(24*TB)` 规整为原生 24fps CFR；采用「两层缓存（裸成片 / 无字幕净片）」加速多轮字幕微调。

---

## 二、★「30 秒防忘沉淀飞轮」固定 3 行模板（有真增量才写，0 新增免打卡）

```markdown
- **[YYYY-MM-DD｜项目简称｜引擎｜终版积分]**
  1. 新通用机制/高光运镜（仅记可迁移「渔」）：
  2. 新省分硬坑/新滑音词（精确写原词→实听误读）：
  3. 是否已同步 `lint_prompts.py` / 对应手册（是/否/待积累）：
```
