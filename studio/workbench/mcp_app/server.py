#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Native Antigravity MCP App server for Jimeng Studio Workbench.

Reuses the shared SQLite WAL database (<STUDIO_ROOT>/runtime/dreamina_jobs.db)
and core backend helpers from <STUDIO_ROOT>/workbench/server.py.
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Force clean UTF-8 stdio on Windows
try:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

MCP_DIR = Path(__file__).resolve().parent
WORKBENCH_DIR = MCP_DIR.parent
if str(WORKBENCH_DIR) not in sys.path:
    sys.path.insert(0, str(WORKBENCH_DIR))

import db  # noqa: E402
import server as wb_server  # noqa: E402

APP_URI = "ui://jimeng-workbench/app.html"
DEFAULT_HTML_PATH = MCP_DIR / "dist" / "app.html"
WORKBENCH_URL = f"http://127.0.0.1:{int(os.getenv('JIMENG_WB_PORT', '8777'))}"


def _html_path() -> Path:
    custom = os.getenv("JIMENG_WB_HTML_PATH", "").strip()
    return Path(custom) if custom else DEFAULT_HTML_PATH


def _tool_result(summary_text: str, structured: dict[str, Any], is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": summary_text}],
        "structuredContent": structured,
        "isError": is_error,
    }


def _snapshot(
    *,
    status: str | None = None,
    profile: str | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    db.init_db()
    return {
        "summary": db.get_summary_counts(),
        "accounts": db.list_accounts(),
        "jobs": db.list_jobs(
            limit=100,
            status=status or None,
            profile=profile or None,
            query=query or None,
        ),
        "canvases": db.list_canvases(limit=60),
        "filter_profile": profile or "",
        "filter_status": status or "",
        "workbench_url": WORKBENCH_URL,
        "now_ts": time.time(),
    }


def _encode_contact_sheet(path_str: str, max_bytes: int = 450_000) -> str:
    safe = db.is_safe_studio_path(path_str)
    if not safe or not safe.is_file():
        return ""
    try:
        raw = safe.read_bytes()
        if len(raw) <= max_bytes:
            return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as img:
            img = img.convert("RGB")
            if img.width > 1200:
                new_h = max(1, int(img.height * 1200 / img.width))
                img = img.resize((1200, new_h), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=78, optimize=True)
            data = buf.getvalue()
            if len(data) > max_bytes:
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=60, optimize=True)
                data = buf.getvalue()
            return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
    except Exception:
        return ""


TOOLS: list[dict[str, Any]] = [
    {
        "name": "open_workbench",
        "title": "即梦出片工作台",
        "description": "在 Antigravity 聊天框、右侧边栏或左侧栏打开「即梦出片工作台」，实时监控多账号积分余额、多任务并行出片进度、一键直达即梦画布、绑定新账号、看拼图与日志排障。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {"type": "string", "description": "可选：初始筛选的即梦账号 profile（如 default / account2）"},
                "status": {"type": "string", "description": "可选：初始筛选的任务状态"},
            },
            "required": [],
        },
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "即梦出片工作台"},
                    {"type": "global", "title": "即梦出片工作台"},
                ]
            },
        },
    },
    {
        "name": "app_get_state",
        "description": "读取最新工作台状态快照",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "profile": {"type": "string"},
                "query": {"type": "string"},
            },
            "required": [],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_refresh_accounts",
        "description": "刷新所有已绑定即梦账号的实时余额",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_sync_canvases",
        "description": "同步所有已绑定即梦账号的最近画布",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_start_login",
        "description": "为新的或指定 profile 发起即梦官方设备授权登录",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {"type": "string"},
                "force": {"type": "boolean"},
            },
            "required": ["profile"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_login_status",
        "description": "查询指定 profile 的授权登录监听状态",
        "inputSchema": {
            "type": "object",
            "properties": {"profile": {"type": "string"}},
            "required": ["profile"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_get_job_detail",
        "description": "读取单条任务的日志、提示词、词级转写和 12 帧质检拼图",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_resume_job",
        "description": "对超时任务发起只读安全续等（绝不重复提交扣费）",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_open_path",
        "description": "在资源管理器定位目录或用系统默认播放器打开本地成片",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "mode": {"type": "string"},
            },
            "required": ["path"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]


def _handle_tool_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "open_workbench":
        snap = _snapshot(
            status=str(args.get("status") or "").strip() or None,
            profile=str(args.get("profile") or "").strip() or None,
        )
        acc_txt = "、".join(
            f"{a.get('display_name') or a['profile']}（{a['available_credits']}积分）"
            for a in snap["accounts"]
        )
        msg = f"已打开即梦出片工作台（{len(snap['accounts'])} 个账号：{acc_txt or '待刷新'}；{snap['summary']['total']} 条任务；{len(snap['canvases'])} 个画布）。"
        return _tool_result(msg, snap)

    if name == "app_get_state":
        snap = _snapshot(
            status=str(args.get("status") or "").strip() or None,
            profile=str(args.get("profile") or "").strip() or None,
            query=str(args.get("query") or "").strip() or None,
        )
        return _tool_result("ok", snap)

    if name == "app_refresh_accounts":
        res = wb_server.refresh_accounts()
        snap = _snapshot()
        err_cnt = len(res.get("errors") or [])
        msg = f"已刷新 {len(res.get('accounts') or [])} 个账号余额" + (f"（{err_cnt} 个失败）" if err_cnt else "")
        snap["message"] = msg
        return _tool_result(msg, snap)

    if name == "app_sync_canvases":
        res = wb_server.sync_canvases()
        snap = _snapshot()
        err_cnt = len(res.get("errors") or [])
        msg = f"已同步 {res.get('synced') or 0} 个即梦画布" + (f"（{err_cnt} 个账号异常）" if err_cnt else "")
        snap["message"] = msg
        return _tool_result(msg, snap)

    if name == "app_start_login":
        profile = str(args.get("profile") or "").strip()
        force = bool(args.get("force", False))
        code, resp = wb_server.start_account_login(profile, force=force)
        if code >= 400 or not resp.get("ok"):
            return _tool_result(resp.get("error") or "发起授权失败", {"error": resp.get("error") or "发起授权失败"}, is_error=True)
        out: dict[str, Any] = {"login_result": resp}
        if resp.get("status") == "logged_in":
            out.update(_snapshot())
            out["message"] = resp.get("message") or f"{profile} 已就绪"
        return _tool_result(str(resp.get("message") or resp.get("status") or "ok"), out)

    if name == "app_login_status":
        profile = str(args.get("profile") or "").strip()
        if not wb_server._PROFILE_NAME_RE.match(profile):
            return _tool_result("Invalid profile name", {"error": "Invalid profile name"}, is_error=True)
        sess = wb_server._get_login_session(profile)
        out: dict[str, Any] = {"session": sess}
        if sess.get("status") == "logged_in":
            out.update(_snapshot())
            out["message"] = sess.get("message") or f"{profile} 绑定成功！"
        return _tool_result(str(sess.get("status") or "idle"), out)

    if name == "app_get_job_detail":
        job_id = str(args.get("job_id") or "").strip()
        job = db.get_job(job_id)
        if not job:
            return _tool_result("未找到任务", {"error": "未找到任务"}, is_error=True)
        tr_data = wb_server._read_json_preview(job.get("whisper_json") or "") if job.get("whisper_json") else None
        segments = (tr_data or {}).get("segments") or []
        detail = {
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
                "model": job["model"],
                "ratio": job["ratio"],
                "resolution": job["resolution"],
                "duration": job["duration"],
                "node_id": job["node_id"],
                "submit_id": job["submit_id"],
                "resource_id": job["resource_id"],
                "invocation_id": job["invocation_id"],
                "request_id": job["request_id"],
                "output_mp4": job["output_mp4"],
                "final_prompt_file": job["final_prompt_file"],
                "prompt_file": job["prompt_file"],
                "contact_sheet": job["contact_sheet"],
                "error_message": job["error_message"],
                "ffprobe_json": job["ffprobe_json"],
            },
            "log_text": wb_server._read_tail_lines(job.get("log_file") or "", max_lines=200) if job.get("log_file") else "",
            "prompt_preview": wb_server._read_text_preview(job.get("final_prompt_file") or job.get("prompt_file") or "", max_chars=8000),
            "transcript_segments": segments[:120],
            "contact_sheet_data_url": _encode_contact_sheet(job.get("contact_sheet") or ""),
        }
        return _tool_result(f"已加载任务 {job_id} 详情", {"job_detail": detail})

    if name == "app_resume_job":
        job_id = str(args.get("job_id") or "").strip()
        job = db.get_job(job_id)
        if not job:
            return _tool_result("未找到任务", {"error": "未找到任务"}, is_error=True)
        if job.get("status") not in ("timeout_recoverable", "running"):
            return _tool_result("当前状态不支持续等", {"error": f"当前状态 ({job.get('status')}) 不支持安全续等"}, is_error=True)
        if not job.get("submit_id"):
            return _tool_result("缺少 submit_id", {"error": "缺少 submit_id，无法执行只读续等"}, is_error=True)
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
                [sys.executable, str(wb_server.RUNNER_SCRIPT), "resume", "--job-id", job_id],
                stdout=log_f,
                stderr=log_f,
                stdin=subprocess.DEVNULL,
                shell=False,
                close_fds=True,
                **popen_kwargs,
            )
        db.update_job(job_id, status="running", stage_detail="已发起只读续等原 submitId（绝不重复扣费）")
        snap = _snapshot()
        snap["message"] = "已开始安全续等（只读 wait，绝不重复扣费）"
        return _tool_result(snap["message"], snap)

    if name == "app_open_path":
        raw_path = str(args.get("path") or "").strip()
        mode = str(args.get("mode") or "folder").strip().lower()
        safe = db.is_safe_studio_path(raw_path)
        if not safe:
            return _tool_result(
                f"拒绝访问：仅允许打开工作台目录（{db.STUDIO_ROOT}）下的文件",
                {"error": f"Path outside {db.STUDIO_ROOT} is forbidden"},
                is_error=True,
            )
        if mode == "file":
            if not safe.is_file():
                return _tool_result("文件不存在", {"error": f"文件不存在：{safe}"}, is_error=True)
            wb_server.open_in_file_manager(safe, open_file=True)
            return _tool_result(f"已用系统默认程序打开：{safe.name}", {"opened": str(safe), "message": f"已打开 {safe.name}"})
        if safe.is_file():
            wb_server.open_in_file_manager(safe, open_file=False)
            return _tool_result(f"已在文件管理器定位：{safe.name}", {"opened": str(safe), "message": "已在文件管理器定位"})
        if safe.is_dir():
            wb_server.open_in_file_manager(safe, open_file=False)
            return _tool_result(f"已打开目录：{safe}", {"opened": str(safe), "message": "已在文件管理器打开"})
        if safe.parent.is_dir():
            wb_server.open_in_file_manager(safe, open_file=False)
            return _tool_result(f"已打开上级目录：{safe.parent}", {"opened": str(safe.parent), "message": "已在文件管理器打开"})
        return _tool_result("路径不存在", {"error": f"路径不存在：{safe}"}, is_error=True)

    return _tool_result(f"未知工具：{name}", {"error": f"未知工具：{name}"}, is_error=True)


def handle_rpc(msg: dict[str, Any]) -> dict[str, Any] | None:
    method = msg.get("method", "")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or msg_id is None:
        return None

    if method == "initialize":
        db.init_db()
        proto = params.get("protocolVersion") or "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "jimeng-studio-workbench", "version": "1.0.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "resources/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "resources": [
                    {
                        "uri": APP_URI,
                        "name": "即梦出片工作台",
                        "description": "Antigravity 内嵌版即梦多账号、多任务并行出片实时监控与画布直达工作台",
                        "mimeType": "text/html;profile=mcp-app",
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            },
        }

    if method == "resources/read":
        uri = str(params.get("uri") or "")
        if uri != APP_URI:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32002, "message": f"Resource not found: {uri}"}}
        hp = _html_path()
        if not hp.exists():
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32000, "message": f"UI bundle missing: {hp}"}}
        html = hp.read_text(encoding="utf-8")
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "contents": [
                    {
                        "uri": APP_URI,
                        "mimeType": "text/html;profile=mcp-app",
                        "text": html,
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        db.init_db()
        tname = str(params.get("name") or "")
        targs = params.get("arguments") or {}
        try:
            res = _handle_tool_call(tname, targs)
        except Exception as exc:
            res = _tool_result(f"操作失败：{exc}", {"error": str(exc)}, is_error=True)
        return {"jsonrpc": "2.0", "id": msg_id, "result": res}

    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}}


def main() -> None:
    db.init_db()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"[jimeng-wb-mcp] invalid JSON: {exc}\n")
            sys.stderr.flush()
            continue
        reply = handle_rpc(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
