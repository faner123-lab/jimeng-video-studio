# -*- coding: utf-8 -*-
"""Jimeng Studio multi-task Dreamina CLI runner (dreamina-canvas 1.6.0).

Replaces manual Codex Desktop handoffs with:
  - Per-canvas serialized draft/upload/quote/submit prep (prevents draft lock races)
  - Hard credit budget gate (quote > credit_ceiling -> hard abort at 0 credits)
  - In-memory-only creditConfirmationToken (never persisted or logged)
  - Idempotent submitId persistence before `node run` (timeout -> read-only resume only)
  - Parallel `operation wait` + watermark-free download + faster-whisper + 12-frame sheet
  - Live SQLite WAL sync into http://127.0.0.1:8777 Workbench UI

Subcommands:
  submit --spec <spec.json> [--dry-run] [--record-dry-run] [--skip-lint]
         [--max-workers 4] [--wait-timeout 20m] [--wait-interval 8s] [--no-workbench]
  resume --job-id <job_id> [--wait-timeout 20m] [--wait-interval 8s]
  status [--batch <batch_id>] [--project <name>] [--limit 20]
  accounts [--profiles default,account2]
  ensure-workbench
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SCRIPT_DIR = Path(__file__).resolve().parent
_WORKBENCH_CANDIDATE = SCRIPT_DIR.parent / "workbench"
sys.path.insert(0, str(_WORKBENCH_CANDIDATE))
import db  # noqa: E402

STUDIO_ROOT = db.STUDIO_ROOT
WORKBENCH_DIR = STUDIO_ROOT / "workbench"
RUNTIME_DIR = db.RUNTIME_DIR
LOGS_DIR = RUNTIME_DIR / "logs"
LINT_SCRIPT = STUDIO_ROOT / "scripts" / "lint_prompts.py"
START_WB_PS1 = WORKBENCH_DIR / "start_workbench.ps1"
START_WB_SH = WORKBENCH_DIR / "start_workbench.sh"
WORKBENCH_PORT = int(os.getenv("JIMENG_WB_PORT", "8777"))
WORKBENCH_URL = f"http://127.0.0.1:{WORKBENCH_PORT}"
WHISPER_MODEL_ID = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"


def _find_dreamina_bin() -> str:
    env_bin = os.getenv("DREAMINA_CANVAS_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    which = shutil.which("dreamina-canvas")
    if which:
        return which
    home = Path.home()
    candidates = [
        home / "bin" / ("dreamina-canvas.exe" if os.name == "nt" else "dreamina-canvas"),
        home / ".local" / "bin" / ("dreamina-canvas.exe" if os.name == "nt" else "dreamina-canvas"),
        Path("/usr/local/bin/dreamina-canvas"),
        Path("/opt/homebrew/bin/dreamina-canvas"),
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return "dreamina-canvas"


def _win_flags() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


DREAMINA_BIN = _find_dreamina_bin()
FFMPEG_BIN = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE_BIN = shutil.which("ffprobe") or "ffprobe"

_WHISPER_LOCK = threading.Lock()
_WHISPER_MODEL = None
_WHISPER_DEVICE = None
_LOG_LOCK = threading.Lock()
_PLACEHOLDER_RE = re.compile(r"@(图片|音频|视频)\d+")


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _safe_filename(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", str(name).strip()).strip("_") or "item"


def _norm_path(p: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(Path(p).resolve())))


def _append_log(log_path: Path | None, msg: str) -> None:
    if not log_path:
        return
    # Extra guard: never allow token strings into logs
    if "creditConfirmationToken" in msg:
        msg = re.sub(r'("creditConfirmationToken"\s*:\s*")[^"]+(")', r"\1[REDACTED]\2", msg)
    line = f"[{_now_str()}] {msg}\n"
    with _LOG_LOCK:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(line)


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(str(tmp), str(path))


def normalize_resolution(model: str, resolution: str) -> str:
    m = (model or "").strip().lower()
    r = (resolution or "480P").strip()
    if m.startswith("dreamina_happywan") or "happywan" in m:
        return r.upper()
    if m.startswith("seedance"):
        return r.lower()
    return r


def replace_placeholders(prompt_text: str, mapping: dict[str, str]) -> str:
    """Replace @图片N/@音频N/@视频N with {{node:<id>}}, longest keys first."""
    out = prompt_text
    for key in sorted(mapping.keys(), key=len, reverse=True):
        val = mapping[key]
        if not val.startswith("{{node:") and not val.startswith("{{res:"):
            val = f"{{{{node:{val}}}}}"
        out = out.replace(key, val)
    return out


def find_leftover_placeholders(prompt_text: str) -> list[str]:
    return sorted(set(m.group(0) for m in _PLACEHOLDER_RE.finditer(prompt_text)))


def extract_prompt_from_md(md_path: Path, block_index: int = 0, act_label: str = "", title: str = "") -> str:
    raw = md_path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    # Match fenced ```text ... ``` blocks with optional preceding heading
    blocks = list(re.finditer(r"```text\s*\n(.*?)\n```", raw, flags=re.DOTALL))
    if not blocks:
        raise ValueError(f"在 {md_path} 中未找到 ```text ... ``` 提示词代码块")

    if len(blocks) > 1 and (act_label or title):
        markers = [m for m in (act_label, title) if m]
        for idx, m in enumerate(blocks):
            head_start = max(0, m.start() - 600)
            heading_ctx = raw[head_start : m.start()]
            # Check the nearest heading lines before the block
            last_lines = "\n".join(heading_ctx.splitlines()[-8:])
            if any(mk in last_lines for mk in markers):
                return m.group(1).strip()

    if block_index < 0 or block_index >= len(blocks):
        raise IndexError(f"{md_path} 只有 {len(blocks)} 个 ```text 块，无法读取索引 {block_index}")
    return blocks[block_index].group(1).strip()


def resolve_prompt_text(task: dict[str, Any]) -> str:
    inline = task.get("prompt_text")
    if inline:
        return str(inline).replace("\r\n", "\n").replace("\r", "\n").strip()
    pf = task.get("prompt_file")
    if not pf:
        raise ValueError(f"任务 {task.get('act_label') or task.get('title')} 缺少 prompt_file 或 prompt_text")
    p = Path(pf)
    if not p.is_file():
        raise FileNotFoundError(f"提示词文件不存在: {p}")
    if p.suffix.lower() == ".md":
        return extract_prompt_from_md(
            p,
            block_index=int(task.get("prompt_block_index", 0)),
            act_label=str(task.get("act_label") or ""),
            title=str(task.get("title") or ""),
        )
    return p.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n").strip()


def infer_media_type(path: Path, explicit_type: str | None = None) -> str:
    if explicit_type:
        t = explicit_type.strip().lower()
        if t in ("image", "video", "audio", "model3d"):
            return t
    ext = path.suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".heic", ".heif", ".tiff", ".gif"):
        return "image"
    if ext in (".mp4", ".mov", ".webm", ".mkv"):
        return "video"
    if ext in (".mp3", ".wav", ".m4a", ".aac", ".flac"):
        return "audio"
    raise ValueError(f"无法识别素材媒体类型: {path}")


def run_dreamina(
    args: list[str],
    *,
    profile: str | None = None,
    timeout: int = 120,
    log_path: Path | None = None,
    redact_token: bool = False,
) -> tuple[int, dict[str, Any] | None, str]:
    cmd = [DREAMINA_BIN] + args
    if profile and "--profile" not in args:
        cmd.extend(["--profile", profile])
    if "--non-interactive" not in args:
        cmd.append("--non-interactive")
    if "--format" not in args:
        cmd.extend(["--format", "json"])

    safe_cmd_str = " ".join(
        "[REDACTED]" if (i > 0 and cmd[i - 1] == "--credit-token") else (c if len(c) < 120 else c[:60] + "…")
        for i, c in enumerate(cmd)
    )
    _append_log(log_path, f"EXEC: {safe_cmd_str}")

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
    except subprocess.TimeoutExpired:
        _append_log(log_path, f"TIMEOUT after {timeout}s")
        return 20, None, f"CLI timed out after {timeout}s"
    except Exception as exc:
        _append_log(log_path, f"EXEC_ERR: {exc}")
        return 1, None, str(exc)

    raw_out = (proc.stdout or "").strip()
    raw_err = (proc.stderr or "").strip()
    parsed: dict[str, Any] | None = None
    if raw_out:
        try:
            parsed = json.loads(raw_out)
        except json.JSONDecodeError:
            s = raw_out.find("{")
            e = raw_out.rfind("}")
            if s != -1 and e > s:
                try:
                    parsed = json.loads(raw_out[s : e + 1])
                except json.JSONDecodeError:
                    parsed = None

    if redact_token:
        _append_log(log_path, f"EXIT={proc.returncode} (response redacted for confirm token safety)")
    else:
        snippet = (raw_out or raw_err)[:600]
        _append_log(log_path, f"EXIT={proc.returncode} {snippet}")

    err_msg = raw_err or ""
    if parsed and not parsed.get("ok"):
        err_obj = parsed.get("error") or {}
        diags = [d.get("detail", "") for d in (err_obj.get("diagnostics") or []) if isinstance(d, dict)]
        parts = [str(err_obj.get("message") or ""), *diags]
        if err_obj.get("code") is not None:
            parts.insert(0, f"code={err_obj.get('code')}")
        err_msg = " | ".join(p for p in parts if p)
    return proc.returncode, parsed, err_msg


def _extract_meta_ids(payload: dict[str, Any] | None) -> tuple[str, str]:
    if not payload or not isinstance(payload.get("meta"), dict):
        return "", ""
    meta = payload["meta"]
    return str(meta.get("invocationId") or ""), str(meta.get("requestId") or "")


def is_workbench_enabled() -> bool:
    return not (STUDIO_ROOT / ".no_workbench").is_file() and (WORKBENCH_DIR / "server.py").is_file()


def ensure_workbench() -> bool:
    if not is_workbench_enabled():
        return False
    try:
        with urllib.request.urlopen(f"{WORKBENCH_URL}/api/health", timeout=1.5) as resp:
            if resp.status == 200:
                return True
    except Exception:
        pass
    try:
        if os.name == "nt":
            if not START_WB_PS1.is_file():
                return False
            subprocess.run(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(START_WB_PS1)],
                capture_output=True,
                text=True,
                timeout=15,
                shell=False,
                **_win_flags(),
            )
        else:
            server_py = WORKBENCH_DIR / "server.py"
            if not server_py.is_file():
                return False
            env = os.environ.copy()
            env["JIMENG_STUDIO_ROOT"] = str(STUDIO_ROOT)
            env["JIMENG_WB_PORT"] = str(WORKBENCH_PORT)
            RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            log_path = RUNTIME_DIR / "workbench.log"
            with open(str(log_path), "a", encoding="utf-8") as log_f:
                subprocess.Popen(
                    [sys.executable, str(server_py)],
                    stdout=log_f,
                    stderr=log_f,
                    stdin=subprocess.DEVNULL,
                    cwd=str(WORKBENCH_DIR),
                    env=env,
                    start_new_session=True,
                    close_fds=True,
                )
            deadline = time.time() + 6.0
            while time.time() < deadline:
                time.sleep(0.25)
                try:
                    with urllib.request.urlopen(f"{WORKBENCH_URL}/api/health", timeout=1.0) as resp:
                        if resp.status == 200:
                            return True
                except Exception:
                    continue
    except Exception:
        return False
    try:
        with urllib.request.urlopen(f"{WORKBENCH_URL}/api/health", timeout=2.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def refresh_accounts_cli(profiles: list[str]) -> list[dict[str, Any]]:
    out = []
    for p in profiles:
        rc, payload, err = run_dreamina(["auth", "account"], profile=p, timeout=25)
        if rc == 0 and payload and payload.get("ok"):
            d = payload.get("data") or {}
            details = (d.get("credits") or {}).get("details") or []
            exp = str(details[0].get("expiresAt") or "") if details else str(d.get("vipLevelExpiresAt") or "")
            credits = str(d.get("availableCredits") or (d.get("credits") or {}).get("available") or "0")
            db.upsert_account(
                profile=p,
                display_name=str(d.get("displayName") or p),
                available_credits=credits,
                is_vip=bool(d.get("isVip")),
                vip_level=str(d.get("vipLevel") or ""),
                expires_at=exp,
            )
            out.append({"profile": p, "displayName": d.get("displayName"), "availableCredits": credits, "vipLevel": d.get("vipLevel")})
        else:
            out.append({"profile": p, "error": err or f"exit={rc}"})
    return out


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _ffprobe_info(mp4_path: Path) -> dict[str, Any]:
    cmd = [
        FFPROBE_BIN,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(mp4_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, **_win_flags())
    if proc.returncode != 0:
        return {"error": proc.stderr.strip()[:300]}
    data = json.loads(proc.stdout or "{}")
    vstream = next((s for s in data.get("streams") or [] if s.get("codec_type") == "video"), {})
    fmt = data.get("format") or {}
    dur = float(fmt.get("duration") or vstream.get("duration") or 0.0)
    size_bytes = mp4_path.stat().st_size if mp4_path.is_file() else 0
    return {
        "width": int(vstream.get("width") or 0),
        "height": int(vstream.get("height") or 0),
        "codec": str(vstream.get("codec_name") or ""),
        "avg_fps": str(vstream.get("avg_frame_rate") or ""),
        "r_frame_rate": str(vstream.get("r_frame_rate") or ""),
        "nb_frames": int(vstream.get("nb_frames") or 0) if str(vstream.get("nb_frames") or "").isdigit() else 0,
        "duration": round(dur, 3),
        "size_bytes": size_bytes,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "sha256": _sha256_file(mp4_path) if mp4_path.is_file() else "",
    }


def _extract_16k_wav(mp4_path: Path, wav_path: Path) -> None:
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        FFMPEG_BIN, "-y", "-i", str(mp4_path),
        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        str(wav_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, **_win_flags())
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg extract wav failed: {proc.stderr[-300:]}")


def _has_cuda_runtime() -> bool:
    if os.getenv("JIMENG_WHISPER_DEVICE", "").strip().lower() == "cpu":
        return False
    try:
        if os.name == "nt":
            ctypes.WinDLL("cublas64_12.dll")
            ctypes.WinDLL("cublasLt64_12.dll")
            return True
        if sys.platform.startswith("linux"):
            ctypes.CDLL("libcublas.so.12")
            return True
        return False
    except Exception:
        return False


def _load_whisper_model(force_cpu: bool = False):
    global _WHISPER_MODEL, _WHISPER_DEVICE
    if _WHISPER_MODEL is not None and not (force_cpu and _WHISPER_DEVICE != "cpu/int8"):
        return _WHISPER_MODEL
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("未安装 faster-whisper，请运行：pip install faster-whisper") from exc

    model_id = os.getenv("JIMENG_WHISPER_MODEL", "").strip() or WHISPER_MODEL_ID

    if not force_cpu and _has_cuda_runtime():
        for local_only in (True, False):
            try:
                _WHISPER_MODEL = WhisperModel(model_id, device="cuda", compute_type="float16", local_files_only=local_only)
                _WHISPER_DEVICE = "cuda/float16"
                return _WHISPER_MODEL
            except Exception:
                continue
    try:
        _WHISPER_MODEL = WhisperModel(model_id, device="cpu", compute_type="int8", local_files_only=True)
    except Exception:
        _WHISPER_MODEL = WhisperModel(model_id, device="cpu", compute_type="int8", local_files_only=False)
    _WHISPER_DEVICE = "cpu/int8"
    return _WHISPER_MODEL


def _run_whisper_on_wav_inprocess(wav_path: Path, json_path: Path, log_path: Path | None = None) -> dict[str, Any]:
    """Read 16kHz mono PCM WAV via wave+numpy (avoids PyAV metadata_errors), with safe CPU fallback."""
    global _WHISPER_MODEL, _WHISPER_DEVICE
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        frames = wf.readframes(wf.getnframes())
    audio_np = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

    def _transcribe_once(force_cpu: bool) -> list[dict[str, Any]]:
        model = _load_whisper_model(force_cpu=force_cpu)
        _append_log(log_path, f"Running faster-whisper ({_WHISPER_DEVICE}) on {wav_path.name}")
        segments_iter, _info = model.transcribe(
            audio_np,
            language="zh",
            beam_size=5,
            word_timestamps=True,
            vad_filter=False,
        )
        segments_out: list[dict[str, Any]] = []
        for seg in segments_iter:
            words_out = []
            for w in (seg.words or []):
                words_out.append({
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                    "word": w.word,
                    "probability": round(float(w.probability), 6),
                })
            segments_out.append({
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": (seg.text or "").strip(),
                "words": words_out,
            })
        return segments_out

    try:
        segments_out = _transcribe_once(force_cpu=False)
    except Exception as exc:
        if _WHISPER_DEVICE and _WHISPER_DEVICE.startswith("cuda"):
            _append_log(log_path, f"WARN faster-whisper CUDA failed ({exc}); retrying on CPU int8")
            _WHISPER_MODEL = None
            _WHISPER_DEVICE = None
            segments_out = _transcribe_once(force_cpu=True)
        else:
            raise

    result = {
        "sample_rate_hz": sr,
        "channels": ch,
        "model": WHISPER_MODEL_ID,
        "device": _WHISPER_DEVICE or "cpu/int8",
        "segments": segments_out,
    }
    _atomic_write_json(json_path, result)
    return result


def _run_whisper_on_wav(wav_path: Path, json_path: Path, log_path: Path | None = None) -> dict[str, Any]:
    """Run Whisper in an isolated child process so native DLL faults can never kill the batch runner."""
    with _WHISPER_LOCK:
        _append_log(log_path, f"Spawning isolated whisper worker for {wav_path.name}")
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            "_whisper-worker",
            "--wav", str(wav_path),
            "--out", str(json_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=240,
                shell=False,
                **_win_flags(),
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Whisper 子进程超时 (>240s)") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise RuntimeError(f"Whisper 子进程退出码 {proc.returncode}: {detail}")
        if not json_path.is_file():
            raise RuntimeError("Whisper 子进程未生成 JSON 输出文件")
        return json.loads(json_path.read_text(encoding="utf-8"))


def _build_contact_sheet(mp4_path: Path, out_jpg: Path, duration: float, cols: int = 4, rows: int = 3) -> None:
    total = cols * rows
    if duration <= 0.1:
        duration = 10.0
    timestamps = [round(duration * (i + 0.5) / total, 2) for i in range(total)]
    tmp_dir = Path(tempfile.mkdtemp(prefix="jm_sheet_"))
    tiles: list[tuple[float, Image.Image]] = []
    try:
        for i, ts in enumerate(timestamps):
            tile_path = tmp_dir / f"t_{i:02d}.jpg"
            cmd = [
                FFMPEG_BIN, "-y", "-ss", str(ts), "-i", str(mp4_path),
                "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "3",
                str(tile_path),
            ]
            subprocess.run(cmd, capture_output=True, shell=False, **_win_flags())
            if tile_path.is_file():
                tiles.append((ts, Image.open(tile_path).convert("RGB")))
        if not tiles:
            raise RuntimeError("未能抽取任何拼图关键帧")
        tw, th = tiles[0][1].size
        pad = 6
        sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (16, 20, 28))
        draw = ImageDraw.Draw(sheet)
        font = None
        for fp in (
            "C:/Windows/Fonts/consola.ttf",
            "/System/Library/Fonts/Menlo.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        ):
            if Path(fp).is_file():
                try:
                    font = ImageFont.truetype(fp, 20)
                    break
                except Exception:
                    continue
        if font is None:
            font = ImageFont.load_default()
        for idx, (ts, im) in enumerate(tiles):
            r = idx // cols
            c = idx % cols
            x = pad + c * (tw + pad)
            y = pad + r * (th + pad)
            if im.size != (tw, th):
                im = im.resize((tw, th))
            sheet.paste(im, (x, y))
            label = f"{ts:05.2f}s"
            draw.rectangle([x + 6, y + 6, x + 92, y + 32], fill=(0, 0, 0))
            draw.text((x + 12, y + 8), label, fill=(255, 235, 56), font=font)
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(str(out_jpg), quality=88)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _write_report_md(
    report_path: Path,
    job: dict[str, Any],
    fp: dict[str, Any],
    wav_path: Path,
    whisper_path: Path,
    sheet_path: Path,
    mp4_path: Path,
    prompt_path: Path,
    transcript_data: dict[str, Any],
) -> None:
    full_text = "".join(s.get("text", "") for s in (transcript_data.get("segments") or []))
    lines = [
        f"# {job.get('act_label') or job.get('title')} 出片回报（{job.get('version') or 'v1'}）",
        "",
        f"[打开即梦画布（{job.get('profile')}）]({job.get('canvas_url')})",
        "",
        f"- 节点 `{job.get('node_id')}` ｜ 提交 `{job.get('submit_id')}` ｜ 资源 `{job.get('resource_id')}`",
        f"- 模型 `{job.get('model')}` ｜ `{job.get('mode')}` ｜ `{job.get('ratio')}` ｜ `{job.get('resolution')}` ｜ `{job.get('duration')}s`",
        f"- 报价 `{job.get('quoted_credits')}` 积分 ｜ 上限 `{job.get('credit_ceiling')}` 积分 ｜ 实扣快照 `{job.get('actual_credits')}`",
        f"- `ffprobe`：{fp.get('width')}×{fp.get('height')} · `{fp.get('codec')}` · `{fp.get('duration')}s` · `avg_fps={fp.get('avg_fps')}` · `{fp.get('size_mb')} MB`",
        f"- SHA-256：`{fp.get('sha256')}`",
        "",
        "## Whisper 词级转写摘要（仅作定位参考，须亲耳听原片终判）",
        f"> {full_text or '（无语音或转写为空）'}",
        "",
        f"[{mp4_path.name}]({mp4_path.name}) · [{prompt_path.name}]({prompt_path.name}) · [{sheet_path.name}]({sheet_path.name}) · [{wav_path.name}]({wav_path.name}) · [{whisper_path.name}]({whisper_path.name})",
        "",
    ]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


def _run_local_postprocess(
    job_id: str,
    mp4_path: Path,
    out_dir: Path,
    act_safe: str,
    ver: str,
    log_path: Path | None = None,
) -> dict[str, Any]:
    """Run ffprobe, 12-frame contact sheet FIRST, then 16k WAV + isolated Whisper + report."""
    job = db.get_job(job_id) or {}
    out_dir.mkdir(parents=True, exist_ok=True)
    db.update_job(
        job_id,
        output_mp4=str(mp4_path),
        status="postprocessing",
        runner_pid=os.getpid(),
        stage_detail="本地生成 12 帧拼图、16kHz 音轨与词级转写",
    )

    fp = _ffprobe_info(mp4_path)
    wav_path = out_dir / f"{act_safe}_{ver}_16k.wav"
    whisper_path = out_dir / f"{act_safe}_{ver}_词级时间戳.json"
    sheet_path = out_dir / f"{act_safe}_{ver}_质检拼图.jpg"
    report_path = out_dir / f"出片回报_{ver}.md"
    transcript_data: dict[str, Any] = {"segments": []}
    qa_warnings: list[str] = []

    # 1) Fast 12-frame contact sheet FIRST so visual QA is always available quickly
    try:
        _build_contact_sheet(mp4_path, sheet_path, float(fp.get("duration") or 10.0))
        if sheet_path.is_file():
            db.update_job(job_id, contact_sheet=str(sheet_path))
    except Exception as exc:
        qa_warnings.append(f"拼图失败: {exc}")
        _append_log(log_path, f"WARN contact_sheet: {exc}")

    # 2) Extract 16kHz WAV (reuse if already non-empty) + isolated Whisper worker
    try:
        if not wav_path.is_file() or wav_path.stat().st_size < 1024:
            _extract_16k_wav(mp4_path, wav_path)
        db.update_job(job_id, stage_detail="本地运行 Whisper 词级转写（子进程隔离）")
        transcript_data = _run_whisper_on_wav(wav_path, whisper_path, log_path=log_path)
    except Exception as exc:
        qa_warnings.append(f"Whisper 失败: {exc}")
        _append_log(log_path, f"WARN whisper: {exc}")

    fresh_job = db.get_job(job_id) or job
    prompt_p = Path(job.get("final_prompt_file") or "") if job.get("final_prompt_file") else Path(f"final_prompt_{ver}.txt")
    _write_report_md(
        report_path,
        fresh_job,
        fp,
        wav_path,
        whisper_path,
        sheet_path,
        mp4_path,
        prompt_p,
        transcript_data,
    )

    detail = "已完成 · 可点击「看片/拼图」审片" if not qa_warnings else ("已完成（" + "；".join(qa_warnings) + "）")
    db.update_job(
        job_id,
        status="succeeded",
        stage_detail=detail,
        error_message="",
        output_mp4=str(mp4_path),
        contact_sheet=str(sheet_path) if sheet_path.is_file() else "",
        whisper_json=str(whisper_path) if whisper_path.is_file() else "",
        report_md=str(report_path),
        ffprobe_json=json.dumps(fp, ensure_ascii=False),
        finished_at=fresh_job.get("finished_at") or time.time(),
    )
    _append_log(log_path, f"=== DONE: {mp4_path} ({fp.get('size_mb')} MB, segs={len(transcript_data.get('segments') or [])}) ===")
    return {
        "job_id": job_id,
        "act_label": fresh_job.get("act_label"),
        "status": "succeeded",
        "node_id": fresh_job.get("node_id"),
        "resource_id": fresh_job.get("resource_id"),
        "quoted_credits": fresh_job.get("quoted_credits"),
        "actual_credits": fresh_job.get("actual_credits"),
        "output_mp4": str(mp4_path),
        "contact_sheet": str(sheet_path) if sheet_path.is_file() else "",
        "whisper_json": str(whisper_path) if whisper_path.is_file() else "",
        "segments_count": len(transcript_data.get("segments") or []),
        "report_md": str(report_path),
        "canvas_url": fresh_job.get("canvas_url"),
        "warnings": qa_warnings,
    }


def _wait_download_and_qa(
    job_id: str,
    *,
    wait_timeout: str = "20m",
    wait_interval: str = "8s",
) -> dict[str, Any]:
    job = db.get_job(job_id)
    if not job:
        return {"job_id": job_id, "status": "failed", "error": "job not found"}

    log_path = Path(job["log_file"]) if job.get("log_file") else (LOGS_DIR / f"{job_id}.log")
    pid = job["project_id"]
    sid = job["submit_id"]
    profile = job["profile"] or "default"
    ver = job["version"] or "v1"
    act_safe = _safe_filename(job["act_label"] or job["title"] or "act")
    out_dir = Path(job["final_prompt_file"]).parent if job.get("final_prompt_file") else (RUNTIME_DIR / "outputs" / job_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    _append_log(log_path, f"=== WAIT start: submit_id={sid} timeout={wait_timeout} ===")
    db.update_job(job_id, status="running", runner_pid=os.getpid(), stage_detail="等待即梦云端生成完成（只读 wait）")

    rc, payload, err = run_dreamina(
        ["operation", "wait", sid, "--project-id", pid, "--timeout", wait_timeout, "--interval", wait_interval],
        profile=profile,
        timeout=1500,
        log_path=log_path,
    )
    inv_id, req_id = _extract_meta_ids(payload)

    if rc == 20:
        msg = f"等待超时（任务可能仍在即梦云端运行），可点击「安全续等」继续观察原 submitId（绝不重复扣费）。{err}"
        db.update_job(
            job_id,
            status="timeout_recoverable",
            stage_detail="等待超时，可安全续等",
            error_message=msg[:500],
            invocation_id=inv_id or job.get("invocation_id", ""),
            request_id=req_id or job.get("request_id", ""),
        )
        return {"job_id": job_id, "status": "timeout_recoverable", "error": msg}

    if rc != 0 or not payload or not payload.get("ok"):
        msg = err or f"operation wait failed (exit={rc})"
        db.update_job(
            job_id,
            status="failed",
            stage_detail="等待生成失败",
            error_message=msg[:500],
            invocation_id=inv_id or job.get("invocation_id", ""),
            request_id=req_id or job.get("request_id", ""),
            finished_at=time.time(),
        )
        return {"job_id": job_id, "status": "failed", "error": msg}

    data = payload.get("data") or {}
    resources = data.get("resources") or []
    op_state = str(data.get("state") or "")
    chosen_res = None
    for r in resources:
        if isinstance(r, dict) and r.get("state") == "succeeded" and r.get("resourceId"):
            chosen_res = r
            break
    if not chosen_res:
        failed_res = next((r for r in resources if isinstance(r, dict) and r.get("state") == "failed"), None)
        if failed_res:
            reason = f"生成失败: state={failed_res.get('state')} errorCode={failed_res.get('errorCode')} serviceCode={failed_res.get('serviceCode')} {failed_res.get('message') or ''}"
            db.update_job(
                job_id,
                status="failed",
                stage_detail="即梦云端返回失败",
                error_message=reason[:500],
                resource_id=str(failed_res.get("resourceId") or ""),
                invocation_id=inv_id,
                request_id=req_id,
                finished_at=time.time(),
            )
            return {"job_id": job_id, "status": "failed", "error": reason}
        if op_state in ("pending", "running"):
            msg = f"接口返回 state={op_state}，尚未出现终态资源，可安全续等。"
            db.update_job(job_id, status="timeout_recoverable", stage_detail="尚未终态，可安全续等", error_message=msg)
            return {"job_id": job_id, "status": "timeout_recoverable", "error": msg}
        msg = f"未返回成功资源（state={op_state}, resources={len(resources)}）"
        db.update_job(job_id, status="failed", stage_detail="无可用产物资源", error_message=msg, finished_at=time.time())
        return {"job_id": job_id, "status": "failed", "error": msg}

    resource_id = str(chosen_res["resourceId"])
    actual_credits = chosen_res.get("creditsAmount")
    db.update_job(
        job_id,
        resource_id=resource_id,
        actual_credits=int(actual_credits) if isinstance(actual_credits, (int, float)) else None,
        status="downloading",
        stage_detail="正在下载无水印原片",
        invocation_id=inv_id,
        request_id=req_id,
    )

    mp4_path = out_dir / f"原片_{ver}.mp4"
    dl_rc, dl_payload, dl_err = run_dreamina(
        ["resource", "download", resource_id, "--project-id", pid, "--output", str(mp4_path)],
        profile=profile,
        timeout=300,
        log_path=log_path,
    )
    if dl_rc != 0 or not mp4_path.is_file():
        msg = f"下载原片失败: {dl_err or f'exit={dl_rc}'}"
        db.update_job(job_id, status="failed", stage_detail="下载失败", error_message=msg[:500], finished_at=time.time())
        return {"job_id": job_id, "status": "failed", "error": msg}

    # QA postprocessing: ffprobe + 12-frame sheet FIRST + 16k wav + isolated Whisper + report
    return _run_local_postprocess(job_id, mp4_path, out_dir, act_safe, ver, log_path=log_path)


def _load_or_init_assets_map(map_path: Path, profile: str, canvas_id_override: str | None) -> dict[str, Any]:
    if map_path.is_file():
        try:
            data = json.loads(map_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if canvas_id_override and data.get("canvas_id") != canvas_id_override:
                    return {"canvas_id": canvas_id_override, "canvas_url": f"https://jimeng.jianying.com/ai-tool/ai-canvas/{canvas_id_override}", "profile": profile, "assets": []}
                if data.get("profile") and data.get("profile") != profile:
                    return {"canvas_id": canvas_id_override or "", "canvas_url": "", "profile": profile, "assets": []}
                data.setdefault("assets", [])
                return data
        except Exception:
            pass
    return {
        "canvas_id": canvas_id_override or "",
        "canvas_url": f"https://jimeng.jianying.com/ai-tool/ai-canvas/{canvas_id_override}" if canvas_id_override else "",
        "profile": profile,
        "assets": [],
    }


def _run_lint_if_needed(prompt_file: str, skip_lint: bool) -> None:
    if skip_lint or not prompt_file:
        return
    p = Path(prompt_file)
    if p.suffix.lower() != ".md" or not LINT_SCRIPT.is_file():
        return
    proc = subprocess.run(
        [sys.executable, str(LINT_SCRIPT), str(p)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        **_win_flags(),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"lint_prompts.py 未通过 ({p.name}):\n{proc.stdout}\n{proc.stderr}")


def _verify_readback(
    project_id: str,
    node_id: str,
    expected_prompt: str,
    expected_ref_node_ids: list[str],
    profile: str,
    log_path: Path | None,
) -> tuple[bool, str]:
    rc, payload, err = run_dreamina(
        ["node", "show", "--project-id", project_id, "--node-id", node_id],
        profile=profile,
        timeout=30,
        log_path=log_path,
    )
    if rc != 0 or not payload or not payload.get("ok"):
        return False, f"node show 失败: {err}"
    nodes = (payload.get("data") or {}).get("nodes") or []
    found = next((n for n in nodes if n.get("result") == "FOUND" and (n.get("node") or {}).get("nodeId") == node_id), None)
    if not found:
        return False, f"node show 未找到 {node_id}"
    node = found["node"]
    gen = node.get("generation") or {}
    saved_prompt = str(gen.get("prompt") or "").replace("\r\n", "\n").strip()
    if saved_prompt != expected_prompt.strip():
        return False, f"正文回读不一致（保存 {len(saved_prompt)} 字 vs 期望 {len(expected_prompt.strip())} 字）"
    upstream = set(node.get("upstreamNodeIds") or [])
    refs = gen.get("references") or []
    ref_ids = set()
    for r in refs:
        if isinstance(r, dict):
            rid = r.get("nodeId") or r.get("id")
            if rid:
                ref_ids.add(str(rid))
    present = upstream | ref_ids
    missing = [nid for nid in expected_ref_node_ids if nid not in present]
    if missing:
        return False, f"参考节点连线缺失: {missing}"
    return True, "ok"


def cmd_submit(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec).resolve()
    if not spec_path.is_file():
        print(f"[ERROR] spec 文件不存在: {spec_path}", file=sys.stderr)
        return 2
    spec = json.loads(spec_path.read_text(encoding="utf-8"))

    project_name = str(spec.get("project_name") or spec_path.stem)
    project_dir = Path(spec.get("project_dir") or spec_path.parent).resolve()
    profile = str(spec.get("profile") or "default")
    canvas_id_override = str(spec.get("canvas_id") or "").strip() or None
    canvas_name = str(spec.get("canvas_name") or project_name)
    assets_spec: list[dict[str, Any]] = spec.get("assets") or []
    tasks_spec: list[dict[str, Any]] = spec.get("tasks") or []

    if not tasks_spec:
        print("[ERROR] spec.tasks 为空", file=sys.stderr)
        return 2

    # 1) Validate all local asset paths upfront
    validated_assets: dict[str, dict[str, Any]] = {}
    for a in assets_spec:
        ph = str(a.get("placeholder") or "").strip()
        ap = Path(a.get("path") or "")
        if not ph:
            print(f"[ERROR] assets 项缺少 placeholder: {a}", file=sys.stderr)
            return 2
        if not ap.is_file():
            print(f"[ERROR] 本地素材不存在: {ph} -> {ap}", file=sys.stderr)
            return 2
        mtype = infer_media_type(ap, a.get("type"))
        validated_assets[ph] = {"placeholder": ph, "path": str(ap.resolve()), "type": mtype}

    # 2) Resolve prompts & run lint gate upfront (0 API calls)
    linted_files: set[str] = set()
    prepared_tasks: list[dict[str, Any]] = []
    for idx, t in enumerate(tasks_spec):
        pf = str(t.get("prompt_file") or "")
        if pf and pf not in linted_files:
            try:
                _run_lint_if_needed(pf, args.skip_lint)
                linted_files.add(pf)
            except Exception as exc:
                print(f"[ERROR] 门禁未通过: {exc}", file=sys.stderr)
                return 2
        prompt_text = resolve_prompt_text(t)
        model = str(t.get("model") or "dreamina_happywan")
        mode = str(t.get("mode") or "m2v")
        ratio = str(t.get("ratio") or "16:9")
        resolution = normalize_resolution(model, str(t.get("resolution") or "480P"))
        duration = int(t.get("duration") or 20)
        default_ceiling = duration * 5 + 15 if "happywan" in model.lower() else duration * 7 + 15
        credit_ceiling = int(t.get("credit_ceiling") or default_ceiling)
        refs = list(t.get("refs") or [])
        for rph in refs:
            if rph not in validated_assets:
                print(f"[ERROR] 任务引用了未在 assets 定义的占位符: {rph}", file=sys.stderr)
                return 2
        act_label = str(t.get("act_label") or f"第{idx + 1}幕")
        version = str(t.get("version") or "v1")
        title = str(t.get("title") or f"{act_label}_{version}")
        out_dir = Path(t.get("output_dir") or (project_dir / "试片_HappyWan" / _safe_filename(act_label)))
        prepared_tasks.append({
            **t,
            "prompt_text": prompt_text,
            "model": model,
            "mode": mode,
            "ratio": ratio,
            "resolution": resolution,
            "duration": duration,
            "credit_ceiling": credit_ceiling,
            "refs": refs,
            "act_label": act_label,
            "version": version,
            "title": title,
            "output_dir": str(out_dir),
            "prompt_file": pf,
        })

    # 3) Dry-run mode (0 network, 0 credits)
    if args.dry_run:
        print(f"=== DRY-RUN: {project_name} (profile={profile}, assets={len(validated_assets)}, tasks={len(prepared_tasks)}) ===")
        dummy_map: dict[str, str] = {}
        for i, (ph, info) in enumerate(validated_assets.items(), start=1):
            rc, _payload, err = run_dreamina(
                ["resource", "upload", "--dry-run", "--file", info["path"], "--type", info["type"]],
                profile=profile,
                timeout=30,
            )
            if rc != 0:
                print(f"[ERROR] 素材本地校验失败 {ph} ({info['path']}): {err}", file=sys.stderr)
                return 2
            dummy_map[ph] = f"node_dryrun_{i:02d}"
            print(f"  [OK] asset {ph} ({info['type']}): {Path(info['path']).name}")

        batch_id = f"dryrun_{uuid.uuid4().hex[:8]}"
        for pt in prepared_tasks:
            sub_map = {ph: dummy_map[ph] for ph in pt["refs"]}
            # Also substitute any placeholder defined in validated_assets if present
            full_map = {**dummy_map, **sub_map}
            replaced = replace_placeholders(pt["prompt_text"], full_map)
            leftover = find_leftover_placeholders(replaced)
            if leftover:
                print(f"[ERROR] 任务 {pt['act_label']} 仍存在未替换占位符: {leftover}", file=sys.stderr)
                return 2
            cmd_args = [
                "node", "create", "video",
                "--dry-run",
                "--mode", pt["mode"],
                "--model", pt["model"],
                "--ratio", pt["ratio"],
                "--resolution", pt["resolution"],
                "--duration", str(pt["duration"]),
                "--title", pt["title"],
                "--prompt", replaced,
            ]
            for rph in pt["refs"]:
                cmd_args.extend(["--ref", f"node:{dummy_map[rph]}"])
            rc, _payload, err = run_dreamina(cmd_args, profile=profile, timeout=30)
            if rc != 0:
                print(f"[ERROR] 节点参数本地校验失败 {pt['act_label']}: {err}", file=sys.stderr)
                return 2
            print(
                f"  [OK] task {pt['act_label']} ({pt['title']}): {pt['model']} {pt['mode']} "
                f"{pt['ratio']} {pt['resolution']} {pt['duration']}s refs={len(pt['refs'])} ceiling={pt['credit_ceiling']} "
                f"prompt_len={len(replaced)}"
            )
            if args.record_dry_run:
                db.create_job({
                    "job_id": f"job_{uuid.uuid4().hex[:12]}",
                    "batch_id": batch_id,
                    "project_name": project_name,
                    "act_label": pt["act_label"],
                    "title": pt["title"],
                    "version": pt["version"],
                    "profile": profile,
                    "model": pt["model"],
                    "mode": pt["mode"],
                    "ratio": pt["ratio"],
                    "resolution": pt["resolution"],
                    "duration": pt["duration"],
                    "credit_ceiling": pt["credit_ceiling"],
                    "status": "dry_run_ok",
                    "stage_detail": "本地 --dry-run 校验通过（0 积分消耗）",
                    "prompt_file": pt["prompt_file"],
                })
        print("DRY-RUN PASS (0 network writes, 0 credits consumed).")
        return 0

    # 4) Ensure live Workbench is running (only if installed / enabled)
    wb_enabled = is_workbench_enabled()
    if (not args.no_workbench) and wb_enabled:
        wb_ok = ensure_workbench()
        if wb_ok:
            print(f"[WORKBENCH] Live dashboard: {WORKBENCH_URL}")

    # 5) Register ALL tasks upfront in SQLite as queued
    batch_id = f"batch_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    for pt in prepared_tasks:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        log_path = LOGS_DIR / f"{job_id}.log"
        pt["job_id"] = job_id
        pt["log_path"] = log_path
        db.create_job({
            "job_id": job_id,
            "batch_id": batch_id,
            "project_name": project_name,
            "act_label": pt["act_label"],
            "title": pt["title"],
            "version": pt["version"],
            "profile": profile,
            "model": pt["model"],
            "mode": pt["mode"],
            "ratio": pt["ratio"],
            "resolution": pt["resolution"],
            "duration": pt["duration"],
            "credit_ceiling": pt["credit_ceiling"],
            "status": "queued",
            "stage_detail": "等待创建/绑定画布并上传素材",
            "prompt_file": pt["prompt_file"],
            "log_file": str(log_path),
            "runner_pid": os.getpid(),
        })

    # 6) Phase A: Per-canvas serialized prep (canvas + uploads + drafts + quotes + submits)
    map_path = project_dir / "prompts" / "canvas_assets_map.json"
    assets_map = _load_or_init_assets_map(map_path, profile, canvas_id_override)
    canvas_id = assets_map.get("canvas_id") or ""
    canvas_url = assets_map.get("canvas_url") or ""

    if not canvas_id:
        rc, payload, err = run_dreamina(
            ["canvas", "create", canvas_name],
            profile=profile,
            timeout=30,
            log_path=prepared_tasks[0]["log_path"],
        )
        if rc != 0 or not payload or not payload.get("ok"):
            msg = f"创建画布失败: {err}"
            for pt in prepared_tasks:
                db.update_job(pt["job_id"], status="failed", stage_detail="创建画布失败", error_message=msg[:500], finished_at=time.time())
            print(f"[ERROR] {msg}", file=sys.stderr)
            return 1
        proj = (payload.get("data") or {}).get("project") or {}
        canvas_id = str(proj.get("projectId") or "")
        canvas_url = str(proj.get("webUrl") or f"https://jimeng.jianying.com/ai-tool/ai-canvas/{canvas_id}")
        assets_map["canvas_id"] = canvas_id
        assets_map["canvas_url"] = canvas_url
        assets_map["profile"] = profile
        _atomic_write_json(map_path, assets_map)

    if not canvas_url:
        canvas_url = f"https://jimeng.jianying.com/ai-tool/ai-canvas/{canvas_id}"
        assets_map["canvas_url"] = canvas_url
        _atomic_write_json(map_path, assets_map)

    db.upsert_canvas(
        project_id=canvas_id,
        canvas_name=canvas_name,
        project_name=project_name,
        profile=profile,
        web_url=canvas_url,
        project_dir=str(project_dir),
        source="runner",
    )
    for pt in prepared_tasks:
        db.update_job(pt["job_id"], project_id=canvas_id, canvas_url=canvas_url, stage_detail="已绑定即梦画布，准备上传素材")

    print(f"[CANVAS] {canvas_url} (profile={profile})")

    # Build lookup of already-uploaded assets by normalized path
    existing_by_path: dict[str, dict[str, Any]] = {}
    for entry in assets_map.get("assets") or []:
        if entry.get("path") and entry.get("node_id"):
            existing_by_path[_norm_path(entry["path"])] = entry

    placeholder_to_node: dict[str, str] = {}
    for ph, info in validated_assets.items():
        npth = _norm_path(info["path"])
        if npth in existing_by_path:
            placeholder_to_node[ph] = str(existing_by_path[npth]["node_id"])
            _append_log(prepared_tasks[0]["log_path"], f"REUSE asset {ph} -> {placeholder_to_node[ph]}")
            continue

        for pt in prepared_tasks:
            db.update_job(pt["job_id"], status="uploading", stage_detail=f"正在上传素材 {ph} ({Path(info['path']).name})")

        if info["type"] == "audio":
            rc1, p1, e1 = run_dreamina(
                ["resource", "upload", "--project-id", canvas_id, "--file", info["path"], "--type", "audio"],
                profile=profile,
                timeout=120,
                log_path=prepared_tasks[0]["log_path"],
            )
            if rc1 != 0 or not p1 or not p1.get("ok"):
                msg = f"上传音频失败 {ph}: {e1}"
                for pt in prepared_tasks:
                    db.update_job(pt["job_id"], status="failed", stage_detail="上传素材失败", error_message=msg[:500], finished_at=time.time())
                print(f"[ERROR] {msg}", file=sys.stderr)
                return 1
            rid = str((p1.get("data") or {}).get("resourceId") or "")
            rc2, p2, e2 = run_dreamina(
                [
                    "node", "create", "audio",
                    "--project-id", canvas_id,
                    "--resource-id", rid,
                    "--import-kind", "local_upload",
                    "--title", Path(info["path"]).name,
                ],
                profile=profile,
                timeout=60,
                log_path=prepared_tasks[0]["log_path"],
            )
            if rc2 != 0 or not p2 or not p2.get("ok"):
                msg = f"创建音频节点失败 {ph}: {e2}"
                for pt in prepared_tasks:
                    db.update_job(pt["job_id"], status="failed", stage_detail="创建音频节点失败", error_message=msg[:500], finished_at=time.time())
                print(f"[ERROR] {msg}", file=sys.stderr)
                return 1
            nid = str(((p2.get("data") or {}).get("node") or {}).get("nodeId") or "")
        else:
            rc1, p1, e1 = run_dreamina(
                ["resource", "upload", "--project-id", canvas_id, "--file", info["path"], "--type", info["type"], "--as-node"],
                profile=profile,
                timeout=120,
                log_path=prepared_tasks[0]["log_path"],
            )
            if rc1 != 0 or not p1 or not p1.get("ok"):
                msg = f"上传素材失败 {ph}: {e1}"
                for pt in prepared_tasks:
                    db.update_job(pt["job_id"], status="failed", stage_detail="上传素材失败", error_message=msg[:500], finished_at=time.time())
                print(f"[ERROR] {msg}", file=sys.stderr)
                return 1
            d1 = p1.get("data") or {}
            rid = str(d1.get("resourceId") or "")
            nid = str(d1.get("nodeId") or "")

        placeholder_to_node[ph] = nid
        entry = {"placeholder": ph, "path": info["path"].replace("\\", "/"), "node_id": nid, "resource_id": rid}
        assets_map["assets"].append(entry)
        existing_by_path[npth] = entry
        _atomic_write_json(map_path, assets_map)

    # Create drafts, verify readback, quote, enforce budget gate, confirm & run
    submitted_ids: list[str] = []
    prep_outcomes: list[dict[str, Any]] = []

    for pt in prepared_tasks:
        jid = pt["job_id"]
        log_path: Path = pt["log_path"]
        out_dir = Path(pt["output_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)

        replaced_prompt = replace_placeholders(pt["prompt_text"], placeholder_to_node)
        leftover = find_leftover_placeholders(replaced_prompt)
        if leftover:
            msg = f"正文仍存在未替换占位符: {leftover}"
            db.update_job(jid, status="failed", stage_detail="占位符校验失败", error_message=msg, finished_at=time.time())
            prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "failed", "error": msg})
            continue

        final_prompt_path = out_dir / f"final_prompt_{pt['version']}.txt"
        final_prompt_path.write_text(replaced_prompt, encoding="utf-8")
        db.update_job(jid, final_prompt_file=str(final_prompt_path), status="saving_draft", stage_detail="正在保存视频草稿节点")

        create_args = [
            "node", "create", "video",
            "--project-id", canvas_id,
            "--mode", pt["mode"],
            "--model", pt["model"],
            "--ratio", pt["ratio"],
            "--resolution", pt["resolution"],
            "--duration", str(pt["duration"]),
            "--title", pt["title"],
            "--prompt", replaced_prompt,
        ]
        ref_nids: list[str] = []
        for rph in pt["refs"]:
            rnid = placeholder_to_node[rph]
            ref_nids.append(rnid)
            create_args.extend(["--ref", f"node:{rnid}"])

        rc, payload, err = run_dreamina(create_args, profile=profile, timeout=60, log_path=log_path)
        inv_id, req_id = _extract_meta_ids(payload)
        if rc != 0 or not payload or not payload.get("ok"):
            msg = f"保存草稿失败: {err}"
            db.update_job(jid, status="failed", stage_detail="保存草稿失败", error_message=msg[:500], invocation_id=inv_id, request_id=req_id, finished_at=time.time())
            prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "failed", "error": msg})
            continue

        node_id = str(((payload.get("data") or {}).get("node") or {}).get("nodeId") or "")
        db.update_job(jid, node_id=node_id, stage_detail="正在只读回读核验正文与参考槽位")

        ok_rb, rb_msg = _verify_readback(canvas_id, node_id, replaced_prompt, ref_nids, profile, log_path)
        if not ok_rb:
            db.update_job(jid, status="failed", stage_detail="草稿回读校验未通过", error_message=rb_msg[:500], finished_at=time.time())
            prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "failed", "error": rb_msg})
            continue

        # Quote
        db.update_job(jid, status="quoting", stage_detail="正在获取权威积分报价")
        qrc, qpayload, qerr = run_dreamina(
            ["node", "quote", "--project-id", canvas_id, "--node-id", node_id],
            profile=profile,
            timeout=30,
            log_path=log_path,
        )
        q_inv, q_req = _extract_meta_ids(qpayload)
        if qrc != 0 or not qpayload or not qpayload.get("ok"):
            msg = f"报价失败: {qerr}"
            db.update_job(jid, status="failed", stage_detail="报价失败", error_message=msg[:500], invocation_id=q_inv, request_id=q_req, finished_at=time.time())
            prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "failed", "error": msg})
            continue

        qdata = qpayload.get("data") or {}
        total_max = qdata.get("totalMaxCredits")
        confirm_required = bool(qdata.get("confirmationRequired"))
        ceiling = int(pt["credit_ceiling"])
        db.update_job(jid, quoted_credits=int(total_max) if total_max is not None else None)

        # HARD BUDGET GATE
        if total_max is None or int(total_max) > ceiling:
            msg = f"报价 {total_max} 积分超过上限 {ceiling} 积分，已硬拦截中止（0 积分消耗）"
            _append_log(log_path, f"BLOCKED_OVER_BUDGET: {msg}")
            db.update_job(jid, status="blocked_over_budget", stage_detail="超预算硬拦截（0 扣费）", error_message=msg, finished_at=time.time())
            prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "blocked_over_budget", "error": msg, "node_id": node_id, "quoted_credits": total_max})
            continue

        # Confirm (token STRICTLY in memory, NEVER logged or saved)
        credit_token: str | None = None
        if confirm_required:
            crc, cpayload, cerr = run_dreamina(
                ["node", "confirm", "--project-id", canvas_id, "--node-id", node_id, "--credit-ceiling", str(ceiling)],
                profile=profile,
                timeout=30,
                log_path=log_path,
                redact_token=True,
            )
            if crc != 0 or not cpayload or not cpayload.get("ok"):
                msg = f"积分确认失败: {cerr}"
                db.update_job(jid, status="failed", stage_detail="积分确认失败", error_message=msg[:500], finished_at=time.time())
                prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "failed", "error": msg})
                continue
            credit_token = str((cpayload.get("data") or {}).get("creditConfirmationToken") or "") or None

        # Persist submitId BEFORE invoking node run (idempotency invariant)
        submit_id = str(uuid.uuid4())
        state_file = out_dir / f"job_state_{pt['version']}.json"
        _atomic_write_json(state_file, {
            "jobKey": jid,
            "canvasId": canvas_id,
            "canvasUrl": canvas_url,
            "profile": profile,
            "nodeId": node_id,
            "submitId": submit_id,
            "quotedCredits": total_max,
            "creditCeiling": ceiling,
        })
        db.update_job(jid, submit_id=submit_id, status="submitting", stage_detail="正在提交至即梦云端队列")

        run_args = ["node", "run", "--project-id", canvas_id, "--node-id", node_id, "--submit-id", submit_id]
        if credit_token:
            run_args.extend(["--credit-token", credit_token])
        rrc, rpayload, rerr = run_dreamina(run_args, profile=profile, timeout=60, log_path=log_path)
        credit_token = None  # Discard token immediately
        r_inv, r_req = _extract_meta_ids(rpayload)

        if rrc != 0 or not rpayload or not rpayload.get("ok"):
            # Do NOT auto-retry node run on uncertain outcome
            msg = f"提交返回异常（请先核对画布与原 submitId，切勿盲目重提）: {rerr}"
            db.update_job(
                jid,
                status="timeout_recoverable" if rrc == 20 else "failed",
                stage_detail="提交结果不确定，请核对原 submitId" if rrc == 20 else "提交失败",
                error_message=msg[:500],
                invocation_id=r_inv,
                request_id=r_req,
            )
            prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "failed", "error": msg})
            continue

        items = (rpayload.get("data") or {}).get("items") or []
        item0 = items[0] if items else {}
        if item0.get("state") != "accepted":
            msg = f"节点未被受理: state={item0.get('state')} error={item0.get('error') or item0.get('reason') or ''}"
            db.update_job(jid, status="failed", stage_detail="服务端未受理", error_message=msg[:500], invocation_id=r_inv, request_id=r_req, finished_at=time.time())
            prep_outcomes.append({"job_id": jid, "act_label": pt["act_label"], "status": "failed", "error": msg})
            continue

        db.update_job(
            jid,
            status="running",
            started_at=time.time(),
            stage_detail="已受理，即梦云端生成中",
            invocation_id=r_inv,
            request_id=r_req,
        )
        submitted_ids.append(jid)
        print(f"[SUBMITTED] {pt['act_label']} node={node_id} submit={submit_id} quoted={total_max}/{ceiling}")

    # 7) Phase B: Parallel wait + download + QA
    final_results = list(prep_outcomes)
    if submitted_ids:
        workers = max(1, min(int(args.max_workers), len(submitted_ids)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {
                ex.submit(_wait_download_and_qa, jid, wait_timeout=args.wait_timeout, wait_interval=args.wait_interval): jid
                for jid in submitted_ids
            }
            for fut in as_completed(futs):
                try:
                    final_results.append(fut.result())
                except Exception as exc:
                    jid = futs[fut]
                    db.update_job(jid, status="failed", stage_detail="后台异常", error_message=str(exc)[:500], finished_at=time.time())
                    final_results.append({"job_id": jid, "status": "failed", "error": str(exc)})

    # 8) Concise wakeup summary for Antigravity
    print(f"\n=== BATCH SUMMARY ({batch_id}) ===")
    if wb_enabled:
        print(f"Workbench: {WORKBENCH_URL}")
    print(f"Canvas: {canvas_url}")
    ok_cnt = 0
    for r in final_results:
        st = r.get("status")
        if st == "succeeded":
            ok_cnt += 1
            print(f"- [OK] {r.get('act_label')}: node={r.get('node_id')} credits={r.get('actual_credits') or r.get('quoted_credits')} mp4={r.get('output_mp4')} sheet={r.get('contact_sheet')}")
        else:
            print(f"- [{st}] {r.get('act_label') or r.get('job_id')}: {r.get('error') or ''}")
    return 0 if ok_cnt == len(prepared_tasks) else 1


def cmd_resume(args: argparse.Namespace) -> int:
    job = db.get_job(args.job_id)
    if not job:
        print(f"[ERROR] 未找到任务: {args.job_id}", file=sys.stderr)
        return 2
    if not job.get("submit_id"):
        print(f"[ERROR] 任务 {args.job_id} 缺少 submit_id，无法执行只读续等", file=sys.stderr)
        return 2
    res = _wait_download_and_qa(args.job_id, wait_timeout=args.wait_timeout, wait_interval=args.wait_interval)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("status") == "succeeded" else 1


def cmd_postprocess(args: argparse.Namespace) -> int:
    job = db.get_job(args.job_id)
    if not job:
        print(f"[ERROR] 未找到任务: {args.job_id}", file=sys.stderr)
        return 2
    mp4_str = str(job.get("output_mp4") or "").strip()
    if not mp4_str or not Path(mp4_str).is_file():
        print(f"[ERROR] 本地原片不存在，无法执行本地后处理: {mp4_str}", file=sys.stderr)
        return 2
    mp4_path = Path(mp4_str)
    ver = job.get("version") or "v1"
    act_safe = _safe_filename(job.get("act_label") or job.get("title") or "act")
    log_path = Path(job["log_file"]) if job.get("log_file") else (LOGS_DIR / f"{args.job_id}.log")
    _append_log(log_path, f"=== POSTPROCESS start (0 credits): {mp4_path} ===")
    res = _run_local_postprocess(args.job_id, mp4_path, mp4_path.parent, act_safe, ver, log_path=log_path)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("status") == "succeeded" else 1


def cmd_whisper_worker(args: argparse.Namespace) -> int:
    wav_path = Path(args.wav)
    out_path = Path(args.out)
    _run_whisper_on_wav_inprocess(wav_path, out_path, log_path=None)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    rows = db.list_jobs(limit=args.limit, batch_id=args.batch, project_name=args.project)
    print(json.dumps({"summary": db.get_summary_counts(), "jobs": rows}, ensure_ascii=False, indent=2))
    return 0


def cmd_accounts(args: argparse.Namespace) -> int:
    raw = (args.profiles or "").strip()
    profiles = [p.strip() for p in raw.split(",") if p.strip()] if raw else db.list_known_profiles()
    res = refresh_accounts_cli(profiles)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_ensure_workbench(_args: argparse.Namespace) -> int:
    if not is_workbench_enabled():
        print("workbench=disabled (installed in skills-only mode)")
        return 0
    ok = ensure_workbench()
    print(f"workbench={'up' if ok else 'down'} url={WORKBENCH_URL}")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Jimeng Studio multi-task Dreamina CLI runner")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_sub = sub.add_parser("submit", help="提交单个或多个并行视频任务（含预算硬闸门与自动审片材料）")
    sp_sub.add_argument("--spec", required=True, help="任务清单 JSON 路径")
    sp_sub.add_argument("--dry-run", action="store_true", help="仅做本地校验（0 网络写入，0 积分）")
    sp_sub.add_argument("--record-dry-run", action="store_true", help="配合 --dry-run，在工作台登记演练记录")
    sp_sub.add_argument("--skip-lint", action="store_true", help="跳过 lint_prompts.py 检查")
    sp_sub.add_argument("--max-workers", type=int, default=4, help="并发等待/下载线程上限")
    sp_sub.add_argument("--wait-timeout", default="20m", help="单任务 operation wait 超时时间")
    sp_sub.add_argument("--wait-interval", default="8s", help="operation wait 轮询间隔")
    sp_sub.add_argument("--no-workbench", action="store_true", help="不自动拉起本地工作台")
    sp_sub.set_defaults(func=cmd_submit)

    sp_res = sub.add_parser("resume", help="对超时任务按原 submitId 安全续等（绝不重复提交）")
    sp_res.add_argument("--job-id", required=True)
    sp_res.add_argument("--wait-timeout", default="20m")
    sp_res.add_argument("--wait-interval", default="8s")
    sp_res.set_defaults(func=cmd_resume)

    sp_pp = sub.add_parser("postprocess", help="对已下载原片重跑本地拼图与 Whisper 转写（0 网络、0 积分）")
    sp_pp.add_argument("--job-id", required=True)
    sp_pp.set_defaults(func=cmd_postprocess)

    sp_ww = sub.add_parser("_whisper-worker", help=argparse.SUPPRESS)
    sp_ww.add_argument("--wav", required=True)
    sp_ww.add_argument("--out", required=True)
    sp_ww.set_defaults(func=cmd_whisper_worker)

    sp_st = sub.add_parser("status", help="查看工作台 SQLite 任务状态")
    sp_st.add_argument("--batch")
    sp_st.add_argument("--project")
    sp_st.add_argument("--limit", type=int, default=20)
    sp_st.set_defaults(func=cmd_status)

    sp_acc = sub.add_parser("accounts", help="刷新并打印即梦账号余额")
    sp_acc.add_argument("--profiles", default="", help="逗号分隔的 profile 列表；留空自动读取全部已知账号")
    sp_acc.set_defaults(func=cmd_accounts)

    sp_wb = sub.add_parser("ensure-workbench", help="确保本地工作台服务已启动")
    sp_wb.set_defaults(func=cmd_ensure_workbench)
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
