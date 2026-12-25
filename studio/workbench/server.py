# -*- coding: utf-8 -*-
"""Zero-dependency local multi-task Workbench server for Jimeng Studio (127.0.0.1:8777)."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

WORKBENCH_DIR = Path(__file__).resolve().parent
WEB_DIR = WORKBENCH_DIR / "web"

sys.path.insert(0, str(WORKBENCH_DIR))
import db  # noqa: E402

STUDIO_ROOT = db.STUDIO_ROOT
RUNNER_SCRIPT = STUDIO_ROOT / "scripts" / "run_dreamina_job.py"

HOST = "127.0.0.1"
PORT = int(os.getenv("JIMENG_WB_PORT", "8777"))


def find_dreamina_bin() -> str:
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


def open_in_file_manager(safe: Path, open_file: bool = False) -> None:
    if os.name == "nt":
        if open_file and safe.is_file():
            os.startfile(str(safe))  # type: ignore[attr-defined]
        elif safe.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{safe}"], shell=False)
        elif safe.is_dir():
            subprocess.Popen(["explorer.exe", str(safe)], shell=False)
        elif safe.parent.is_dir():
            subprocess.Popen(["explorer.exe", str(safe.parent)], shell=False)
    elif sys.platform == "darwin":
        if open_file and safe.is_file():
            subprocess.Popen(["open", str(safe)], shell=False)
        elif safe.is_file():
            subprocess.Popen(["open", "-R", str(safe)], shell=False)
        elif safe.is_dir():
            subprocess.Popen(["open", str(safe)], shell=False)
        elif safe.parent.is_dir():
            subprocess.Popen(["open", str(safe.parent)], shell=False)
    else:
        target = safe if (open_file and safe.is_file()) or safe.is_dir() else safe.parent
        subprocess.Popen(["xdg-open", str(target)], shell=False)


DREAMINA_BIN = find_dreamina_bin()

MEDIA_CONTENT_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
}

STATIC_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def _run_dreamina(args: list[str], timeout: int = 30) -> tuple[int, dict[str, Any] | None, str]:
    cmd = [DREAMINA_BIN] + args
    run_kwargs: dict[str, Any] = {}
    if os.name == "nt":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            **run_kwargs,
        )
    except subprocess.TimeoutExpired:
        return 20, None, "dreamina-canvas command timed out"
    except Exception as exc:
        return 1, None, str(exc)

    raw = (proc.stdout or "").strip()
    parsed: dict[str, Any] | None = None
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            # Handle rare leading/trailing noise lines
            start = raw.find("{")
            end = raw.rfind("}")
            if start != -1 and end > start:
                try:
                    parsed = json.loads(raw[start : end + 1])
                except json.JSONDecodeError:
                    parsed = None
    err = (proc.stderr or "").strip() or raw[:400]
    return proc.returncode, parsed, err


def refresh_accounts(profiles: list[str] | None = None) -> dict[str, Any]:
    targets = profiles or db.list_known_profiles()
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for profile in targets:
        rc, payload, err = _run_dreamina(
            ["auth", "account", "--profile", profile, "--non-interactive", "--format", "json"],
            timeout=25,
        )
        if rc == 0 and payload and payload.get("ok") and isinstance(payload.get("data"), dict):
            data = payload["data"]
            expires_at = ""
            details = (data.get("credits") or {}).get("details") or []
            if details and isinstance(details, list):
                expires_at = str(details[0].get("expiresAt") or "")
            if not expires_at:
                expires_at = str(data.get("vipLevelExpiresAt") or "")
            db.upsert_account(
                profile=profile,
                display_name=str(data.get("displayName") or profile),
                available_credits=str(data.get("availableCredits") or (data.get("credits") or {}).get("available") or "0"),
                is_vip=bool(data.get("isVip")),
                vip_level=str(data.get("vipLevel") or ""),
                expires_at=expires_at,
            )
            results.append({"profile": profile, "ok": True})
        else:
            errors.append({"profile": profile, "error": err or f"exit={rc}"})
    return {"accounts": db.list_accounts(), "results": results, "errors": errors}


def sync_canvases(profiles: list[str] | None = None, per_profile_limit: int = 30) -> dict[str, Any]:
    targets = profiles or db.list_known_profiles()
    synced = 0
    errors: list[dict[str, str]] = []
    for profile in targets:
        rc, payload, err = _run_dreamina(
            ["canvas", "ls", "--profile", profile, "--non-interactive", "--format", "json"],
            timeout=30,
        )
        if rc == 0 and payload and payload.get("ok") and isinstance(payload.get("data"), dict):
            data = payload["data"]
            # Handle either data.items or data.projects depending on CLI payload shape
            items = data.get("items") or data.get("projects") or []
            for item in items[:per_profile_limit]:
                pid = str(item.get("projectId") or "").strip()
                if not pid:
                    continue
                name = str(item.get("name") or "")
                web_url = str(item.get("webUrl") or f"https://jimeng.jianying.com/ai-tool/ai-canvas/{pid}")
                upd_raw = item.get("updatedAt") or item.get("createdAt") or time.time()
                upd_sec = float(upd_raw) / 1000.0 if float(upd_raw) > 1e11 else float(upd_raw)
                db.upsert_canvas(
                    project_id=pid,
                    canvas_name=name,
                    project_name=name,
                    profile=profile,
                    web_url=web_url,
                    source="synced",
                    updated_at=upd_sec,
                )
                synced += 1
        else:
            errors.append({"profile": profile, "error": err or f"exit={rc}"})
    return {"synced": synced, "canvases": db.list_canvases(limit=50), "errors": errors}


_LOGIN_LOCK = threading.Lock()
# Strictly stores ONLY public challenge/session metadata — NEVER deviceCode!
_LOGIN_SESSIONS: dict[str, dict[str, Any]] = {}
_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _get_login_session(profile: str) -> dict[str, Any]:
    with _LOGIN_LOCK:
        sess = _LOGIN_SESSIONS.get(profile)
        return dict(sess) if sess else {"status": "idle", "profile": profile}


def _set_login_session(profile: str, data: dict[str, Any]) -> None:
    # Defense in depth: strip any deviceCode key if ever passed
    safe = {k: v for k, v in data.items() if k != "deviceCode" and k != "device_code"}
    safe["profile"] = profile
    safe["updated_at"] = time.time()
    with _LOGIN_LOCK:
        _LOGIN_SESSIONS[profile] = safe


def _wait_auth_worker(profile: str, device_code: str) -> None:
    rc, payload, err = _run_dreamina(
        [
            "auth", "wait",
            "--device-code", device_code,
            "--profile", profile,
            "--timeout", "5m",
            "--non-interactive",
            "--format", "json",
        ],
        timeout=330,
    )
    del device_code
    status = str(((payload or {}).get("data") or {}).get("status") or "")
    if rc == 0 and payload and payload.get("ok") and status in ("logged_in", "reused"):
        refresh_accounts([profile])
        sync_canvases([profile])
        _set_login_session(
            profile,
            {
                "status": "logged_in",
                "message": "授权成功，已自动同步账号余额与最近画布！",
            },
        )
    else:
        err_obj = (payload or {}).get("error") or {}
        err_code = err_obj.get("code")
        err_msg = err_obj.get("message") or err or f"exit={rc}"
        if err_code == 40014:
            msg = "授权链接已过期，请重新点击「生成官方授权链接」"
        elif err_code == 40011:
            msg = "本次等待超时（5 分钟内未完成授权），请重新发起授权"
        else:
            msg = f"授权未完成：{str(err_msg)[:200]}"
        _set_login_session(profile, {"status": "failed", "message": msg})


def start_account_login(profile: str, force: bool = False) -> tuple[int, dict[str, Any]]:
    if not _PROFILE_NAME_RE.match(profile):
        return HTTPStatus.BAD_REQUEST, {
            "ok": False,
            "error": "profile 名称仅支持 1–32 位字母、数字、下划线或短横线（如 account2）",
        }

    existing = _get_login_session(profile)
    if existing.get("status") == "waiting" and not force:
        return HTTPStatus.OK, {
            "ok": True,
            "status": "authorization_required",
            "reused_pending": True,
            "profile": profile,
            "verificationUriComplete": existing.get("verification_uri_complete", ""),
            "verificationUri": existing.get("verification_uri", ""),
            "userCode": existing.get("user_code", ""),
            "expiresAt": existing.get("expires_at", ""),
        }

    cmd = ["auth", "login", "--no-browser", "--profile", profile, "--non-interactive", "--format", "json"]
    if force:
        cmd.append("--force")

    rc, payload, err = _run_dreamina(cmd, timeout=30)
    if rc != 0 or not payload or not payload.get("ok"):
        err_msg = str(((payload or {}).get("error") or {}).get("message") or err or f"exit={rc}")
        _set_login_session(profile, {"status": "failed", "message": err_msg[:200]})
        return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": f"发起授权失败：{err_msg[:200]}"}

    data = payload.get("data") or {}
    login_status = str(data.get("status") or "")

    if login_status in ("reused", "logged_in"):
        refresh_accounts([profile])
        sync_canvases([profile])
        _set_login_session(
            profile,
            {
                "status": "logged_in",
                "message": "该账号已登录，已自动刷新余额与画布！",
            },
        )
        return HTTPStatus.OK, {
            "ok": True,
            "status": "logged_in",
            "profile": profile,
            "message": "该账号已登录，已自动刷新余额与画布！",
            "accounts": db.list_accounts(),
        }

    if login_status == "authorization_required":
        challenge = data.get("challenge") or {}
        device_code = str(challenge.get("deviceCode") or "")
        if not device_code:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": "服务端未返回有效授权挑战"}

        ver_complete = str(challenge.get("verificationUriComplete") or "")
        ver_uri = str(challenge.get("verificationUri") or "")
        user_code = str(challenge.get("userCode") or "")
        expires_at = str(challenge.get("expiresAt") or "")

        _set_login_session(
            profile,
            {
                "status": "waiting",
                "verification_uri_complete": ver_complete,
                "verification_uri": ver_uri,
                "user_code": user_code,
                "expires_at": expires_at,
                "message": "等待手机扫码 / 网页确认授权（自动监听最长 5 分钟）…",
            },
        )

        t = threading.Thread(target=_wait_auth_worker, args=(profile, device_code), daemon=True)
        t.start()

        return HTTPStatus.OK, {
            "ok": True,
            "status": "authorization_required",
            "profile": profile,
            "verificationUriComplete": ver_complete,
            "verificationUri": ver_uri,
            "userCode": user_code,
            "expiresAt": expires_at,
        }

    return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": f"未知授权状态：{login_status}"}


def _read_tail_lines(path_str: str, max_lines: int = 200) -> str:
    safe = db.is_safe_studio_path(path_str)
    if not safe or not safe.is_file():
        return ""
    try:
        text = safe.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        return "\n".join(lines[-max_lines:])
    except Exception as exc:
        return f"[读取日志失败: {exc}]"


def _read_json_preview(path_str: str) -> dict[str, Any] | None:
    safe = db.is_safe_studio_path(path_str)
    if not safe or not safe.is_file():
        return None
    try:
        return json.loads(safe.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def _read_text_preview(path_str: str, max_chars: int = 12000) -> str:
    safe = db.is_safe_studio_path(path_str)
    if not safe or not safe.is_file():
        return ""
    try:
        content = safe.read_text(encoding="utf-8", errors="replace")
        if len(content) > max_chars:
            return content[:max_chars] + "\n... [已截断]"
        return content
    except Exception:
        return ""


class WorkbenchHandler(BaseHTTPRequestHandler):
    server_version = "JimengWorkbench/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Quiet routine polling logs
        path = getattr(self, "path", "")
        if path.startswith("/api/state") or path.startswith("/api/health"):
            return
        sys.stderr.write(f"[{time.strftime('%H:%M:%S')}] {self.address_string()} {format % args}\n")

    def _send_json(self, status: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 1024 * 1024))
        try:
            obj = json.loads(raw.decode("utf-8"))
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        if ".." in clean or clean.startswith("/"):
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden"})
            return
        target = (WEB_DIR / clean).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden"})
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return
        ext = target.suffix.lower()
        ctype = STATIC_CONTENT_TYPES.get(ext, "application/octet-stream")
        body = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _serve_media(self, raw_path: str) -> None:
        safe = db.is_safe_studio_path(raw_path)
        if not safe:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": f"Path outside {db.STUDIO_ROOT} is forbidden"})
            return
        if not safe.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Media file not found"})
            return
        ext = safe.suffix.lower()
        ctype = MEDIA_CONTENT_TYPES.get(ext) or mimetypes.guess_type(str(safe))[0] or "application/octet-stream"
        file_size = safe.stat().st_size
        range_header = self.headers.get("Range")

        if range_header:
            m = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
            if m:
                start_s, end_s = m.groups()
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else file_size - 1
                if start >= file_size or end < start:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.end_headers()
                    return
                end = min(end, file_size - 1)
                length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                with safe.open("rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        try:
                            self.wfile.write(chunk)
                        except (BrokenPipeError, ConnectionResetError):
                            break
                        remaining -= len(chunk)
                return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(file_size))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with safe.open("rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"ok": True, "port": PORT, "pid": os.getpid(), "db": str(db.DB_PATH)})
            return

        if path == "/api/state":
            status_f = (qs.get("status") or [""])[0].strip() or None
            profile_f = (qs.get("profile") or [""])[0].strip() or None
            q_f = (qs.get("q") or [""])[0].strip() or None
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "server_time": time.time(),
                    "summary": db.get_summary_counts(),
                    "accounts": db.list_accounts(),
                    "jobs": db.list_jobs(limit=200, status=status_f, profile=profile_f, query=q_f),
                    "canvases": db.list_canvases(limit=50),
                },
            )
            return

        m_log = re.fullmatch(r"/api/jobs/([^/]+)/log", path)
        if m_log:
            job_id = unquote(m_log.group(1))
            job = db.get_job(job_id)
            if not job:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Job not found"})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "job": {
                        "job_id": job["job_id"],
                        "project_name": job["project_name"],
                        "act_label": job["act_label"],
                        "title": job["title"],
                        "status": job["status"],
                        "stage_detail": job["stage_detail"],
                        "profile": job["profile"],
                        "project_id": job["project_id"],
                        "canvas_url": job["canvas_url"],
                        "node_id": job["node_id"],
                        "submit_id": job["submit_id"],
                        "resource_id": job["resource_id"],
                        "invocation_id": job["invocation_id"],
                        "request_id": job["request_id"],
                        "error_message": job["error_message"],
                        "log_file": job["log_file"],
                        "final_prompt_file": job["final_prompt_file"],
                    },
                    "log_text": _read_tail_lines(job["log_file"], max_lines=200) if job["log_file"] else "",
                    "prompt_preview": _read_text_preview(job["final_prompt_file"] or job["prompt_file"]),
                },
            )
            return

        m_tr = re.fullmatch(r"/api/jobs/([^/]+)/transcript", path)
        if m_tr:
            job_id = unquote(m_tr.group(1))
            job = db.get_job(job_id)
            if not job:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Job not found"})
                return
            data = _read_json_preview(job["whisper_json"]) if job.get("whisper_json") else None
            segments = (data or {}).get("segments") or []
            full_text = "".join(str(s.get("text") or "") for s in segments)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "has_transcript": bool(data),
                    "model": (data or {}).get("model") or "",
                    "segments": segments,
                    "full_text": full_text,
                    "report_md": _read_text_preview(job.get("report_md") or "", max_chars=8000),
                },
            )
            return

        if path == "/api/accounts/login-status":
            profile = (qs.get("profile") or [""])[0].strip()
            if not _PROFILE_NAME_RE.match(profile):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid profile name"})
                return
            self._send_json(HTTPStatus.OK, {"ok": True, "session": _get_login_session(profile)})
            return

        if path == "/api/media":
            raw_p = (qs.get("path") or [""])[0]
            self._serve_media(unquote(raw_p))
            return

        if path == "/" or path == "/index.html":
            self._serve_static("index.html")
            return

        if path.startswith("/api/"):
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "API endpoint not found"})
            return

        self._serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/accounts/refresh":
            body = self._read_json_body()
            profiles = body.get("profiles") if isinstance(body.get("profiles"), list) else None
            res = refresh_accounts(profiles=profiles)
            self._send_json(HTTPStatus.OK, {"ok": True, **res})
            return

        if path == "/api/accounts/login":
            body = self._read_json_body()
            profile = str(body.get("profile") or "").strip()
            force = bool(body.get("force", False))
            code, resp = start_account_login(profile, force=force)
            self._send_json(code, resp)
            return

        if path == "/api/canvases/sync":
            body = self._read_json_body()
            profiles = body.get("profiles") if isinstance(body.get("profiles"), list) else None
            res = sync_canvases(profiles=profiles)
            self._send_json(HTTPStatus.OK, {"ok": True, **res})
            return

        if path == "/api/open-folder":
            body = self._read_json_body()
            raw_path = str(body.get("path") or "").strip()
            safe = db.is_safe_studio_path(raw_path)
            if not safe:
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": f"Path outside {db.STUDIO_ROOT} is forbidden"})
                return
            if safe.is_file() or safe.is_dir() or safe.parent.is_dir():
                open_in_file_manager(safe, open_file=False)
                opened = str(safe if (safe.is_file() or safe.is_dir()) else safe.parent)
                self._send_json(HTTPStatus.OK, {"ok": True, "opened": opened})
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Path does not exist"})
            return

        m_res = re.fullmatch(r"/api/jobs/([^/]+)/resume", path)
        if m_res:
            job_id = unquote(m_res.group(1))
            job = db.get_job(job_id)
            if not job:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Job not found"})
                return
            if job.get("status") not in ("timeout_recoverable", "running"):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": f"当前状态 ({job.get('status')}) 不支持安全续等"},
                )
                return
            if not job.get("submit_id"):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "缺少 submit_id，无法执行只读续等"},
                )
                return
            log_path = Path(job["log_file"]) if job.get("log_file") else (db.RUNTIME_DIR / "logs" / f"{job_id}.log")
            log_path.parent.mkdir(parents=True, exist_ok=True)
            popen_kwargs: dict[str, Any] = {}
            if os.name == "nt":
                popen_kwargs["creationflags"] = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )
            else:
                popen_kwargs["start_new_session"] = True
            with open(str(log_path), "a", encoding="utf-8") as log_f:
                subprocess.Popen(
                    [sys.executable, str(RUNNER_SCRIPT), "resume", "--job-id", job_id],
                    stdout=log_f,
                    stderr=log_f,
                    stdin=subprocess.DEVNULL,
                    shell=False,
                    close_fds=True,
                    **popen_kwargs,
                )
            db.update_job(job_id, status="running", stage_detail="已发起只读续等原 submitId（绝不重复扣费）")
            self._send_json(HTTPStatus.OK, {"ok": True, "job_id": job_id, "message": "已开始安全续等"})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "API endpoint not found"})


def main() -> None:
    db.init_db()
    server = ThreadingHTTPServer((HOST, PORT), WorkbenchHandler)
    sys.stderr.write(f"Jimeng Studio Workbench listening on http://{HOST}:{PORT} (pid={os.getpid()})\n")
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
