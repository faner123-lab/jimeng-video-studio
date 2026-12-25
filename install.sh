#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
STUDIO_DIR="${HOME}/jimeng-studio"
GEMINI_CONFIG_DIR="${HOME}/.gemini/config"
PYTHON_EXE=""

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
    -h|--help)
      echo "Usage: bash install.sh [--studio-dir PATH] [--gemini-config-dir PATH] [--python PATH]"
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

echo "=== 即梦出片工作台 & 半智能视频流水线 (v5.0) 安装程序 ==="
echo "Python      : ${PY}"
echo "StudioDir   : ${STUDIO_DIR}"
echo "PluginDest  : ${PLUGIN_DEST}"
echo ""

# 1. 创建并无损更新 Studio 目录（绝不覆盖用户项目、资产、声音与经验库）
mkdir -p "${STUDIO_DIR}/scripts" \
         "${STUDIO_DIR}/workbench" \
         "${STUDIO_DIR}/templates" \
         "${STUDIO_DIR}/knowledge" \
         "${STUDIO_DIR}/assets/characters" \
         "${STUDIO_DIR}/assets/voices" \
         "${STUDIO_DIR}/projects" \
         "${STUDIO_DIR}/runtime"

cp -R "${REPO_ROOT}/studio/scripts/." "${STUDIO_DIR}/scripts/"
cp -R "${REPO_ROOT}/studio/workbench/." "${STUDIO_DIR}/workbench/"
cp -R "${REPO_ROOT}/studio/templates/." "${STUDIO_DIR}/templates/"
cp -f "${REPO_ROOT}/studio/启动即梦工作台.bat" "${STUDIO_DIR}/启动即梦工作台.bat"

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

chmod +x "${STUDIO_DIR}/workbench/start_workbench.sh" "${STUDIO_DIR}/scripts/"*.py 2>/dev/null || true
echo "[1/3] 已更新工作台与脚本目录：${STUDIO_DIR}（已保护既有项目/资产/经验库）"

# 2. 安装 Antigravity 原生插件（绝不修改 config.json）
mkdir -p "$PLUGIN_DEST"
cp -f "${REPO_ROOT}/plugin/plugin.json" "${PLUGIN_DEST}/plugin.json"
for sub in assets rules skills; do
  rm -rf "${PLUGIN_DEST}/${sub}"
  cp -R "${REPO_ROOT}/plugin/${sub}" "${PLUGIN_DEST}/${sub}"
done

"$PY" - "$REPO_ROOT/plugin/mcp_config.template.json" "$PLUGIN_DEST/mcp_config.json" "$PY" "$STUDIO_DIR" "$PLUGIN_DEST" <<'PYEOF'
import json
import sys
from pathlib import Path

tpl_path, out_path, py_exe, studio_dir, plugin_dest = sys.argv[1:6]
studio_fwd = studio_dir.rstrip("/")
tpl = json.loads(Path(tpl_path).read_text(encoding="utf-8"))
wb = tpl["mcpServers"]["workbench"]
wb["command"] = py_exe
wb["args"] = [f"{studio_fwd}/workbench/mcp_app/server.py"]
wb["env"]["JIMENG_STUDIO_ROOT"] = studio_fwd
wb["env"]["JIMENG_WB_HTML_PATH"] = f"{studio_fwd}/workbench/mcp_app/dist/app.html"
Path(out_path).write_text(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

plugin_root = Path(plugin_dest)
targets = list((plugin_root / "rules").rglob("*.md"))
targets += list((plugin_root / "skills" / "jimeng-video-director").rglob("*.md"))
targets += list((plugin_root / "skills" / "pixrelay-img").rglob("*.md"))
for f in targets:
    txt = f.read_text(encoding="utf-8")
    if "~/jimeng-studio" in txt:
        f.write_text(txt.replace("~/jimeng-studio", studio_fwd), encoding="utf-8")
PYEOF

echo "[2/3] 已安装 Antigravity 原生插件：${PLUGIN_DEST}"

# 3. 执行只读环境自检
echo "[3/3] 正在运行环境自检（只读 · 零密钥读取）..."
JIMENG_STUDIO_ROOT="$STUDIO_DIR" JIMENG_GEMINI_CONFIG_DIR="$GEMINI_CONFIG_DIR" \
  "$PY" "${STUDIO_DIR}/scripts/check_env.py" || true

echo ""
echo "安装完成！"
echo "- 请刷新或重启一次 Antigravity，左侧栏与右侧栏 + 菜单即会出现「即梦出片工作台」。"
echo "- 浏览器伴侣版可随时运行：bash ${STUDIO_DIR}/workbench/start_workbench.sh --open-browser"
echo "- 以后更新只需在仓库目录执行 git pull，再重跑 bash install.sh 即可。"
