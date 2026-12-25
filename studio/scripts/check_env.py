#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only, zero-secret environment diagnostic for Jimeng Video Studio (v5.0)."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

SCRIPT_DIR = Path(__file__).resolve().parent
STUDIO_ROOT = Path(os.getenv("JIMENG_STUDIO_ROOT", "").strip() or SCRIPT_DIR.parent).expanduser().resolve()
WB_PORT = int(os.getenv("JIMENG_WB_PORT", "8777"))
WB_URL = f"http://127.0.0.1:{WB_PORT}"
PLUGIN_DIR = Path(os.getenv("JIMENG_GEMINI_CONFIG_DIR", "").strip() or (Path.home() / ".gemini" / "config")).expanduser() / "plugins" / "jimeng-video-studio"
MCP_CONFIG_PATH = Path(os.getenv("JIMENG_GEMINI_CONFIG_DIR", "").strip() or (Path.home() / ".gemini" / "config")).expanduser() / "mcp_config.json"


def _win_flags() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _run_cmd(cmd: list[str], timeout: int = 12) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            **_win_flags(),
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except FileNotFoundError:
        return 127, "", "command not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"
    except Exception as exc:
        return 1, "", str(exc)


def _find_dreamina_bin() -> str | None:
    env_bin = os.getenv("DREAMINA_CANVAS_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    which = shutil.which("dreamina-canvas")
    if which:
        return which
    home = Path.home()
    for cand in (
        home / "bin" / ("dreamina-canvas.exe" if os.name == "nt" else "dreamina-canvas"),
        home / ".local" / "bin" / ("dreamina-canvas.exe" if os.name == "nt" else "dreamina-canvas"),
        Path("/usr/local/bin/dreamina-canvas"),
        Path("/opt/homebrew/bin/dreamina-canvas"),
    ):
        if cand.is_file():
            return str(cand)
    return None


def _parse_json(raw: str) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        s = raw.find("{")
        e = raw.rfind("}")
        if s != -1 and e > s:
            try:
                obj = json.loads(raw[s : e + 1])
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def _version_tuple(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) if nums else (0, 0, 0)


def check_python_and_packages() -> dict[str, Any]:
    ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    pkgs: dict[str, bool] = {}
    for mod in ("PIL", "numpy", "docx", "faster_whisper"):
        try:
            importlib.import_module(mod)
            pkgs[mod] = True
        except Exception:
            pkgs[mod] = False
    return {
        "ok": sys.version_info >= (3, 8) and pkgs["PIL"] and pkgs["numpy"],
        "executable": sys.executable,
        "version": ver,
        "recommended_ok": sys.version_info >= (3, 10),
        "packages": pkgs,
    }


def check_ffmpeg() -> dict[str, Any]:
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    ffmpeg_ver = ""
    if ffmpeg_bin:
        rc, out, err = _run_cmd([ffmpeg_bin, "-version"], timeout=6)
        first = (out or err).splitlines()[0] if (out or err) else ""
        if rc == 0:
            ffmpeg_ver = first[:120]
    return {
        "ok": bool(ffmpeg_bin and ffprobe_bin and ffmpeg_ver),
        "ffmpeg": ffmpeg_bin or "",
        "ffprobe": ffprobe_bin or "",
        "version": ffmpeg_ver,
    }


def check_dreamina() -> dict[str, Any]:
    binary = _find_dreamina_bin()
    if not binary:
        return {"ok": False, "installed": False, "binary": "", "version": "", "version_ok": False, "account": None}

    rc_v, out_v, _err_v = _run_cmd([binary, "--version", "--format", "json"], timeout=10)
    pv = _parse_json(out_v)
    version = str(((pv or {}).get("data") or {}).get("version") or "")
    if not version and out_v:
        m = re.search(r"(\d+\.\d+\.\d+)", out_v)
        version = m.group(1) if m else ""
    version_ok = _version_tuple(version) >= (1, 6, 0) if version else False

    account_info: dict[str, Any] | None = None
    rc_a, out_a, err_a = _run_cmd(
        [binary, "auth", "account", "--profile", "default", "--non-interactive", "--format", "json"],
        timeout=15,
    )
    pa = _parse_json(out_a)
    if rc_a == 0 and pa and pa.get("ok") and isinstance(pa.get("data"), dict):
        d = pa["data"]
        avail = d.get("availableCredits")
        if avail is None:
            avail = (d.get("credits") or {}).get("available")
        account_info = {
            "logged_in": True,
            "displayName": str(d.get("displayName") or ""),
            "availableCredits": str(avail) if avail is not None else "",
            "isVip": bool(d.get("isVip")),
        }
    else:
        reason = str(((pa or {}).get("error") or {}).get("message") or err_a or "not logged in")
        account_info = {"logged_in": False, "note": reason[:160]}

    return {
        "ok": bool(binary and rc_v == 0 and version_ok and account_info and account_info.get("logged_in")),
        "installed": True,
        "binary": binary,
        "version": version,
        "version_ok": version_ok,
        "account": account_info,
    }


def check_pixrelay_chain() -> dict[str, Any]:
    node_bin = shutil.which("node")
    node_ver = ""
    node_ok = False
    if node_bin:
        rc, out, _ = _run_cmd([node_bin, "--version"], timeout=6)
        if rc == 0:
            node_ver = out.strip()
            node_ok = _version_tuple(node_ver) >= (18, 0, 0)

    codex_bin = shutil.which("codex")
    pixrelay_bin = shutil.which("pixrelay")
    npx_bin = shutil.which("npx")

    # Read-only key presence check in ~/.gemini/config/mcp_config.json (never prints values or contents)
    mcp_has_pixrelay = False
    if MCP_CONFIG_PATH.is_file():
        try:
            raw_cfg = json.loads(MCP_CONFIG_PATH.read_text(encoding="utf-8", errors="replace"))
            servers = raw_cfg.get("mcpServers") if isinstance(raw_cfg, dict) else {}
            mcp_has_pixrelay = isinstance(servers, dict) and ("pixrelay" in servers)
        except Exception:
            mcp_has_pixrelay = False

    doctor_ok: bool | None = None
    doctor_summary = ""
    if pixrelay_bin:
        rc, out, err = _run_cmd([pixrelay_bin, "doctor"], timeout=20)
        doctor_ok = rc == 0
        # Only keep a very short safe status line
        first_line = (out or err).splitlines()[0] if (out or err) else ""
        doctor_summary = first_line[:160]

    return {
        "ok": bool(node_ok and codex_bin and (pixrelay_bin or mcp_has_pixrelay)),
        "node_ok": node_ok,
        "node_version": node_ver,
        "codex_installed": bool(codex_bin),
        "pixrelay_installed": bool(pixrelay_bin),
        "npx_available": bool(npx_bin),
        "mcp_pixrelay_registered": mcp_has_pixrelay,
        "doctor_ok": doctor_ok,
        "doctor_summary": doctor_summary,
    }


def check_studio_and_plugin() -> dict[str, Any]:
    workbench_installed = (
        not (STUDIO_ROOT / ".no_workbench").is_file()
        and (STUDIO_ROOT / "workbench" / "mcp_app" / "server.py").is_file()
    )

    required_studio = [
        "workbench/db.py",
        "scripts/run_dreamina_job.py",
        "scripts/lint_prompts.py",
    ]
    if workbench_installed:
        required_studio.extend([
            "workbench/server.py",
            "workbench/mcp_app/server.py",
            "workbench/mcp_app/dist/app.html",
        ])
    studio_missing = [rel for rel in required_studio if not (STUDIO_ROOT / rel).is_file()]

    required_plugin = ["plugin.json"]
    if workbench_installed:
        required_plugin.append("mcp_config.json")
    plugin_missing = [rel for rel in required_plugin if not (PLUGIN_DIR / rel).is_file()]

    wb_online = False
    if workbench_installed:
        try:
            with urllib.request.urlopen(f"{WB_URL}/api/health", timeout=1.5) as resp:
                wb_online = resp.status == 200
        except Exception:
            wb_online = False

    return {
        "ok": (not studio_missing) and (not plugin_missing),
        "workbench_installed": workbench_installed,
        "studio_root": str(STUDIO_ROOT),
        "studio_missing": studio_missing,
        "plugin_dir": str(PLUGIN_DIR),
        "plugin_missing": plugin_missing,
        "workbench_url": WB_URL if workbench_installed else "",
        "workbench_online": wb_online,
    }


def build_hints(report: dict[str, Any]) -> list[str]:
    hints: list[str] = []
    py = report["python"]
    missing_pkgs = [k for k, v in py["packages"].items() if not v]
    pip_names = {"PIL": "pillow", "numpy": "numpy", "docx": "python-docx", "faster_whisper": "faster-whisper"}
    if missing_pkgs:
        hints.append(f"安装缺失 Python 包：{py['executable']} -m pip install " + " ".join(pip_names[k] for k in missing_pkgs))

    if not report["ffmpeg"]["ok"]:
        if os.name == "nt":
            hints.append("安装 FFmpeg：winget install Gyan.FFmpeg（装完重启终端）")
        elif sys.platform == "darwin":
            hints.append("安装 FFmpeg：brew install ffmpeg")
        else:
            hints.append("安装 FFmpeg：sudo apt install ffmpeg")

    dm = report["dreamina"]
    wb_installed = bool(report["studio_plugin"].get("workbench_installed"))
    if not dm["installed"]:
        if wb_installed:
            hints.append("请先安装即梦官方 CLI `dreamina-canvas` (1.6.0+)，再在工作台内点击「+ 绑定新账号」扫码登录")
        else:
            hints.append("请先安装即梦官方 CLI `dreamina-canvas` (1.6.0+)，再运行 `dreamina-canvas auth login` 扫码登录")
    elif not dm["version_ok"]:
        hints.append("`dreamina-canvas` 版本低于 1.6.0，请运行：`dreamina-canvas update`")
    elif not (dm["account"] or {}).get("logged_in"):
        if wb_installed:
            hints.append("尚未登录即梦账号：可在 Antigravity 说「打开即梦出片工作台」点击「+ 绑定新账号」，或运行 `dreamina-canvas auth login`")
        else:
            hints.append("尚未登录即梦账号：请运行 `dreamina-canvas auth login`（或在对话里让 Antigravity 发起设备授权）")

    pr = report["pixrelay"]
    if not pr["node_ok"]:
        hints.append("安装 Node.js 18+（用于 PixRelay 静默生图后台通道）")
    if not pr["codex_installed"]:
        hints.append("安装并登录 Codex CLI：npm i -g @openai/codex && codex login")
    if not pr["pixrelay_installed"] and not pr["mcp_pixrelay_registered"]:
        hints.append("注册 PixRelay 生图 MCP 到 Antigravity：npx -y pixrelay install --harness antigravity --scope user")

    st = report["studio_plugin"]
    if st["studio_missing"]:
        hints.append(f"工作台文件缺失：{st['studio_missing']}，请重新运行 install.ps1 / install.sh")
    if st["plugin_missing"]:
        hints.append(f"Antigravity 插件文件缺失：{st['plugin_missing']}，请重新运行 install.ps1 / install.sh")
    return hints


def print_human(report: dict[str, Any]) -> None:
    def mark(ok: bool) -> str:
        return "[OK]" if ok else "[!!]"

    print("=== 即梦出片工作台 & 半智能视频流水线 环境自检（只读 · 零密钥读取）===")
    py = report["python"]
    print(f"{mark(py['ok'])} Python {py['version']} ({py['executable']})")
    pkg_str = " ".join(f"{k}={'OK' if v else 'MISS'}" for k, v in py["packages"].items())
    print(f"     依赖包: {pkg_str}")

    ff = report["ffmpeg"]
    print(f"{mark(ff['ok'])} FFmpeg / FFprobe: {ff['version'] or '未检测到'}")

    dm = report["dreamina"]
    if dm["installed"]:
        acc = dm["account"] or {}
        if acc.get("logged_in"):
            acc_txt = f"已登录 default（{acc.get('displayName') or '-'}，可用积分 {acc.get('availableCredits') or '-'}）"
        else:
            acc_txt = f"未登录 default（{acc.get('note') or '请扫码授权'}）"
        print(f"{mark(dm['ok'])} dreamina-canvas {dm['version'] or '?'} · {acc_txt}")
    else:
        print("[!!] dreamina-canvas: 未安装")

    pr = report["pixrelay"]
    print(
        f"{mark(pr['ok'])} 生图链(PixRelay): node={pr['node_version'] or 'MISS'} "
        f"codex={'OK' if pr['codex_installed'] else 'MISS'} "
        f"pixrelay_cli={'OK' if pr['pixrelay_installed'] else 'MISS'} "
        f"mcp_registered={'OK' if pr['mcp_pixrelay_registered'] else 'NO'}"
    )

    st = report["studio_plugin"]
    print(f"{mark(st['ok'])} 运行目录: {st['studio_root']} (缺失 {len(st['studio_missing'])})")
    print(f"{mark(not st['plugin_missing'])} Antigravity 插件: {st['plugin_dir']} (缺失 {len(st['plugin_missing'])})")
    if st.get("workbench_installed"):
        print(f"[--] 浏览器伴侣工作台 {st['workbench_url']}: {'在线' if st['workbench_online'] else '未启动（提交任务时会自动拉起）'}")
    else:
        print("[--] 即梦出片工作台: 未安装（已选精简纯技能模式；随时可不带 --skip-workbench 重跑安装脚本开启）")

    if report["hints"]:
        print("\n建议补齐项：")
        for i, h in enumerate(report["hints"], 1):
            print(f"  {i}. {h}")
    else:
        print("\n全部核心依赖已就绪，可以直接在 Antigravity 中开干！")


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only environment checker for Jimeng Video Studio v5.0")
    parser.add_argument("--json", action="store_true", help="Output structured JSON report")
    args = parser.parse_args()

    report: dict[str, Any] = {
        "python": check_python_and_packages(),
        "ffmpeg": check_ffmpeg(),
        "dreamina": check_dreamina(),
        "pixrelay": check_pixrelay_chain(),
        "studio_plugin": check_studio_and_plugin(),
    }
    report["hints"] = build_hints(report)
    report["all_ok"] = len(report["hints"]) == 0

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
