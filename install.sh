#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
STUDIO_DIR="${HOME}/jimeng-studio"
GEMINI_CONFIG_DIR="${HOME}/.gemini/config"
PYTHON_EXE=""
SKIP_WORKBENCH=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --studio-dir)
      STUDIO_DIR="$2"
      shift 2
      ;;
    --gemini-config-dir)
      GEMINI_CONFIG_DIR="$2"
      shift 2
      ;;
    --python)
      PYTHON_EXE="$2"
      shift 2
      ;;
    --skip-workbench)
      SKIP_WORKBENCH=1
      shift 1
      ;;
    -h|--help)
      echo "Usage: bash install.sh [--studio-dir PATH] [--gemini-config-dir PATH] [--python PATH] [--skip-workbench]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

resolve_python() {
  if [ -n "$PYTHON_EXE" ] && [ -x "$PYTHON_EXE" ]; then
    echo "$PYTHON_EXE"
    return 0
  fi
  for cmd in python3 python; do
    if command -v "$cmd" >/dev/null 2>&1; then
      if "$cmd" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
        command -v "$cmd"
        return 0
      fi
    fi
  done
  echo "ERROR: Python 3.8+ not found. Please install Python 3.10+ or pass --python." >&2
  exit 1
}

PY="$(resolve_python)"
mkdir -p "$STUDIO_DIR"
STUDIO_DIR="$(cd "$STUDIO_DIR" && pwd)"
mkdir -p "$GEMINI_CONFIG_DIR"
GEMINI_CONFIG_DIR="$(cd "$GEMINI_CONFIG_DIR" && pwd)"
PLUGIN_DEST="${GEMINI_CONFIG_DIR}/plugins/jimeng-video-studio"

if [ "$SKIP_WORKBENCH" -eq 1 ]; then
  MODE_LABEL="精简纯技能模式（不装工作台）"
else
  MODE_LABEL="完整版（含即梦出片工作台）"
fi

echo "=== 即梦半智能视频流水线 (v5.0) 安装程序 ==="
echo "Mode        : ${MODE_LABEL}"
echo "Python      : ${PY}"
echo "StudioDir   : ${STUDIO_DIR}"
echo "PluginDest  : ${PLUGIN_DEST}"
echo ""

# 1. 创建并无损更新 Studio 目录（绝不覆盖用户项目、资产、声音、数据库与经验库）
mkdir -p "${STUDIO_DIR}/scripts" \
         "${STUDIO_DIR}/workbench" \
         "${STUDIO_DIR}/templates" \
         "${STUDIO_DIR}/knowledge" \
         "${STUDIO_DIR}/assets/characters" \
         "${STUDIO_DIR}/assets/voices" \
         "${STUDIO_DIR}/projects" \
         "${STUDIO_DIR}/runtime"

cp -R "${REPO_ROOT}/studio/scripts/." "${STUDIO_DIR}/scripts/"
cp -R "${REPO_ROOT}/studio/templates/." "${STUDIO_DIR}/templates/"

if [ "$SKIP_WORKBENCH" -eq 1 ]; then
  printf 'skills-only mode\n' > "${STUDIO_DIR}/.no_workbench"
  cp -f "${REPO_ROOT}/studio/workbench/db.py" "${STUDIO_DIR}/workbench/db.py"
  rm -rf "${STUDIO_DIR}/workbench/server.py" \
         "${STUDIO_DIR}/workbench/start_workbench.ps1" \
         "${STUDIO_DIR}/workbench/start_workbench.sh" \
         "${STUDIO_DIR}/workbench/web" \
         "${STUDIO_DIR}/workbench/mcp_app" \
         "${STUDIO_DIR}/启动即梦工作台.bat"
else
  rm -f "${STUDIO_DIR}/.no_workbench"
  cp -R "${REPO_ROOT}/studio/workbench/." "${STUDIO_DIR}/workbench/"
  cp -f "${REPO_ROOT}/studio/启动即梦工作台.bat" "${STUDIO_DIR}/启动即梦工作台.bat"
  chmod +x "${STUDIO_DIR}/workbench/start_workbench.sh" 2>/dev/null || true
fi

for doc in metaphor-library.md transition-prompts.md copywriting-playbook.md style-playbooks.md; do
  if [ -f "${REPO_ROOT}/studio/knowledge/${doc}" ]; then
    cp -f "${REPO_ROOT}/studio/knowledge/${doc}" "${STUDIO_DIR}/knowledge/${doc}"
  fi
done

for rel in \
  "knowledge/lessons-learned.md" \
  "assets/characters/CHARACTER_INDEX.md" \
  "assets/voices/README.md" \
  "projects/README.md"; do
  if [ -f "${REPO_ROOT}/studio/${rel}" ] && [ ! -e "${STUDIO_DIR}/${rel}" ]; then
    mkdir -p "$(dirname "${STUDIO_DIR}/${rel}")"
    cp "${REPO_ROOT}/studio/${rel}" "${STUDIO_DIR}/${rel}"
  fi
done

chmod +x "${STUDIO_DIR}/scripts/"*.py 2>/dev/null || true
echo "[1/3] 已更新运行目录：${STUDIO_DIR}（已保护既有项目/资产/经验库/数据库）"

# 2. 安装 Antigravity 原生插件（绝不修改 config.json）
mkdir -p "$PLUGIN_DEST"
for sub in assets rules skills; do
  rm -rf "${PLUGIN_DEST}/${sub}"
done
cp -R "${REPO_ROOT}/plugin/assets" "${PLUGIN_DEST}/assets"
cp -R "${REPO_ROOT}/plugin/rules" "${PLUGIN_DEST}/rules"

if [ "$SKIP_WORKBENCH" -eq 1 ]; then
  rm -f "${PLUGIN_DEST}/mcp_config.json"
  mkdir -p "${PLUGIN_DEST}/skills"
  for sk in viral-script-rewriter pixrelay-img jimeng-video-director; do
    cp -R "${REPO_ROOT}/plugin/skills/${sk}" "${PLUGIN_DEST}/skills/${sk}"
  done
else
  cp -f "${REPO_ROOT}/plugin/plugin.json" "${PLUGIN_DEST}/plugin.json"
  cp -R "${REPO_ROOT}/plugin/skills" "${PLUGIN_DEST}/skills"
fi

"$PY" - "$REPO_ROOT" "$PLUGIN_DEST" "$PY" "$STUDIO_DIR" "$SKIP_WORKBENCH" <<'PYEOF'
import json
import sys
from pathlib import Path

repo_root, plugin_dest, py_exe, studio_dir, skip_wb_raw = sys.argv[1:6]
skip_wb = skip_wb_raw == "1"
studio_fwd = studio_dir.rstrip("/")
repo = Path(repo_root)
plugin_root = Path(plugin_dest)

if skip_wb:
    base = json.loads((repo / "plugin" / "plugin.json").read_text(encoding="utf-8"))
    lite = {
        "name": base["name"],
        "displayName": "即梦爆款视频流水线（纯技能版）",
        "description": "Antigravity 单窗口全链路爆款视频生产插件（精简纯技能模式，未装可视化工作台）：内置文案控度改写、PixRelay 静默生图、即梦 v4.1 总导演与本地精剪技能及三阶段自动路由规则。",
        "logo": base["logo"],
        "suggestedPrompts": [
            "帮我把这条参考爆款文案改写成原创高转化脚本",
            "用 PixRelay 帮我设计原创 IP 正脸和全身定妆图",
            "用即梦总导演技能从 0 到 1 带我做一条爆款视频",
        ],
        "version": base["version"],
        "repository": base["repository"],
    }
    (plugin_root / "plugin.json").write_text(json.dumps(lite, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rules_file = plugin_root / "rules" / "AGENTS.md"
    mode_note = (
        "\n---\n\n> **当前安装模式**：精简纯技能版（未安装「即梦出片工作台」MCP App）。"
        "`run_dreamina_job.py` 会自动跳过工作台并直接在回复中输出可点击即梦画布链接；"
        "以后若想开启工作台，随时不带 `--skip-workbench` 重跑安装脚本即可。\n"
    )
    rules_file.write_text(rules_file.read_text(encoding="utf-8") + mode_note, encoding="utf-8")
else:
    tpl = json.loads((repo / "plugin" / "mcp_config.template.json").read_text(encoding="utf-8"))
    wb = tpl["mcpServers"]["workbench"]
    wb["command"] = py_exe
    wb["args"] = [f"{studio_fwd}/workbench/mcp_app/server.py"]
    wb["env"]["JIMENG_STUDIO_ROOT"] = studio_fwd
    wb["env"]["JIMENG_WB_HTML_PATH"] = f"{studio_fwd}/workbench/mcp_app/dist/app.html"
    (plugin_root / "mcp_config.json").write_text(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

targets = list((plugin_root / "rules").rglob("*.md"))
targets += list((plugin_root / "skills" / "jimeng-video-director").rglob("*.md"))
targets += list((plugin_root / "skills" / "pixrelay-img").rglob("*.md"))
for f in targets:
    txt = f.read_text(encoding="utf-8")
    if "~/jimeng-studio" in txt:
        f.write_text(txt.replace("~/jimeng-studio", studio_fwd), encoding="utf-8")
PYEOF

echo "[2/3] 已安装 Antigravity 插件（${MODE_LABEL}）：${PLUGIN_DEST}"

# 3. 执行只读环境自检
echo "[3/3] 正在运行环境自检（只读 · 零密钥读取）..."
JIMENG_STUDIO_ROOT="$STUDIO_DIR" JIMENG_GEMINI_CONFIG_DIR="$GEMINI_CONFIG_DIR" \
  "$PY" "${STUDIO_DIR}/scripts/check_env.py" || true

echo ""
echo "安装完成！（${MODE_LABEL}）"
if [ "$SKIP_WORKBENCH" -eq 1 ]; then
  echo "- 无需重启 Antigravity，全套技能与三阶段自动路由规则立即生效！"
  echo "- 以后如果想要「即梦出片工作台」，随时不带 --skip-workbench 重跑 bash install.sh 即可开启。"
else
  echo "- 请刷新或重启一次 Antigravity，左侧栏与右侧栏 + 菜单即会出现「即梦出片工作台」。"
  echo "- 浏览器伴侣版可随时运行：bash ${STUDIO_DIR}/workbench/start_workbench.sh --open-browser"
  echo "- 以后更新只需在仓库目录执行 git pull，再重跑 bash install.sh 即可。"
fi
