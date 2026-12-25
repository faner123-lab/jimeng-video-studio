# -*- coding: utf-8 -*-
"""Shared SQLite WAL registry for Jimeng Studio multi-task runner & live workbench.

Strictly stores only public identifiers (projectId, nodeId, submitId, resourceId,
invocationId, requestId) and local artifact paths. NEVER stores credentials,
access tokens, signed URLs, or creditConfirmationToken.
"""
from __future__ import annotations

import ctypes
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

def _resolve_studio_root() -> Path:
    env_root = os.getenv("JIMENG_STUDIO_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


STUDIO_ROOT = _resolve_studio_root()
RUNTIME_DIR = STUDIO_ROOT / "runtime"
DB_PATH = RUNTIME_DIR / "dreamina_jobs.db"

ACTIVE_PREP_STATUSES = ("queued", "uploading", "saving_draft", "quoting", "submitting")
RUNNING_STATUSES = ("running", "downloading", "postprocessing")
LOCAL_STAGE_STATUSES = ("uploading", "saving_draft", "quoting", "submitting", "downloading", "postprocessing")
ATTENTION_STATUSES = ("blocked_over_budget", "timeout_recoverable", "failed")
TERMINAL_STATUSES = ("succeeded", "blocked_over_budget", "failed", "dry_run_ok")

_LAST_RECONCILE_TS = 0.0

JOB_COLUMNS = (
    "job_id",
    "batch_id",
    "project_name",
    "act_label",
    "title",
    "version",
    "profile",
    "project_id",
    "canvas_url",
    "model",
    "mode",
    "ratio",
    "resolution",
    "duration",
    "credit_ceiling",
    "quoted_credits",
    "actual_credits",
    "node_id",
    "submit_id",
    "resource_id",
    "status",
    "stage_detail",
    "prompt_file",
    "final_prompt_file",
    "output_mp4",
    "contact_sheet",
    "whisper_json",
    "report_md",
    "log_file",
    "error_message",
    "invocation_id",
    "request_id",
    "ffprobe_json",
    "runner_pid",
    "created_at",
    "started_at",
    "finished_at",
    "updated_at",
)

ALLOWED_JOB_UPDATE_FIELDS = set(JOB_COLUMNS) - {"job_id", "created_at"}


def _connect() -> sqlite3.Connection:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    conn = _connect()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS canvases (
                project_id TEXT PRIMARY KEY,
                canvas_name TEXT DEFAULT '',
                project_name TEXT DEFAULT '',
                profile TEXT DEFAULT 'default',
                web_url TEXT DEFAULT '',
                project_dir TEXT DEFAULT '',
                source TEXT DEFAULT 'runner',
                created_at REAL,
                updated_at REAL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                batch_id TEXT DEFAULT '',
                project_name TEXT DEFAULT '',
                act_label TEXT DEFAULT '',
                title TEXT DEFAULT '',
                version TEXT DEFAULT 'v1',
                profile TEXT DEFAULT 'default',
                project_id TEXT DEFAULT '',
                canvas_url TEXT DEFAULT '',
                model TEXT DEFAULT 'dreamina_happywan',
                mode TEXT DEFAULT 'm2v',
                ratio TEXT DEFAULT '16:9',
                resolution TEXT DEFAULT '480P',
                duration INTEGER DEFAULT 0,
                credit_ceiling INTEGER DEFAULT 0,
                quoted_credits INTEGER,
                actual_credits INTEGER,
                node_id TEXT DEFAULT '',
                submit_id TEXT DEFAULT '',
                resource_id TEXT DEFAULT '',
                status TEXT DEFAULT 'queued',
                stage_detail TEXT DEFAULT '',
                prompt_file TEXT DEFAULT '',
                final_prompt_file TEXT DEFAULT '',
                output_mp4 TEXT DEFAULT '',
                contact_sheet TEXT DEFAULT '',
                whisper_json TEXT DEFAULT '',
                report_md TEXT DEFAULT '',
                log_file TEXT DEFAULT '',
                error_message TEXT DEFAULT '',
                invocation_id TEXT DEFAULT '',
                request_id TEXT DEFAULT '',
                ffprobe_json TEXT DEFAULT '',
                runner_pid INTEGER,
                created_at REAL,
                started_at REAL,
                finished_at REAL,
                updated_at REAL
            );
            """
        )
        # Safe additive schema migration for existing DBs
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "runner_pid" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN runner_pid INTEGER;")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_jobs_created_at
            ON jobs (created_at DESC);
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_jobs_status
            ON jobs (status);
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts_cache (
                profile TEXT PRIMARY KEY,
                display_name TEXT DEFAULT '',
                available_credits TEXT DEFAULT '',
                is_vip INTEGER DEFAULT 0,
                vip_level TEXT DEFAULT '',
                expires_at TEXT DEFAULT '',
                updated_at REAL
            );
            """
        )
    finally:
        conn.close()


def upsert_canvas(
    project_id: str,
    canvas_name: str = "",
    project_name: str = "",
    profile: str = "default",
    web_url: str = "",
    project_dir: str = "",
    source: str = "runner",
    updated_at: float | None = None,
) -> None:
    if not project_id:
        return
    init_db()
    now = time.time()
    upd = updated_at if updated_at is not None else now
    url = web_url or f"https://jimeng.jianying.com/ai-tool/ai-canvas/{project_id}"
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO canvases (
                project_id, canvas_name, project_name, profile, web_url,
                project_dir, source, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET
                canvas_name = CASE WHEN excluded.canvas_name != '' THEN excluded.canvas_name ELSE canvases.canvas_name END,
                project_name = CASE WHEN excluded.project_name != '' THEN excluded.project_name ELSE canvases.project_name END,
                profile = CASE WHEN excluded.profile != '' THEN excluded.profile ELSE canvases.profile END,
                web_url = CASE WHEN excluded.web_url != '' THEN excluded.web_url ELSE canvases.web_url END,
                project_dir = CASE WHEN excluded.project_dir != '' THEN excluded.project_dir ELSE canvases.project_dir END,
                source = CASE WHEN canvases.source = 'runner' THEN 'runner' ELSE excluded.source END,
                updated_at = MAX(COALESCE(canvases.updated_at, 0), excluded.updated_at);
            """,
            (project_id, canvas_name, project_name, profile, url, project_dir, source, now, upd),
        )
    finally:
        conn.close()


def create_job(record: dict[str, Any]) -> dict[str, Any]:
    init_db()
    now = time.time()
    row = {col: record.get(col) for col in JOB_COLUMNS}
    if not row["job_id"]:
        raise ValueError("job_id is required")
    row["created_at"] = row["created_at"] if row["created_at"] is not None else now
    row["updated_at"] = now
    row["status"] = row["status"] or "queued"
    row["version"] = row["version"] or "v1"
    row["profile"] = row["profile"] or "default"
    row["model"] = row["model"] or "dreamina_happywan"
    row["mode"] = row["mode"] or "m2v"
    row["ratio"] = row["ratio"] or "16:9"
    row["resolution"] = row["resolution"] or "480P"
    for text_col in (
        "batch_id",
        "project_name",
        "act_label",
        "title",
        "project_id",
        "canvas_url",
        "node_id",
        "submit_id",
        "resource_id",
        "stage_detail",
        "prompt_file",
        "final_prompt_file",
        "output_mp4",
        "contact_sheet",
        "whisper_json",
        "report_md",
        "log_file",
        "error_message",
        "invocation_id",
        "request_id",
        "ffprobe_json",
    ):
        if row[text_col] is None:
            row[text_col] = ""

    placeholders = ", ".join("?" for _ in JOB_COLUMNS)
    cols_sql = ", ".join(JOB_COLUMNS)
    conn = _connect()
    try:
        conn.execute(
            f"INSERT INTO jobs ({cols_sql}) VALUES ({placeholders})",
            tuple(row[c] for c in JOB_COLUMNS),
        )
    finally:
        conn.close()
    return row


def update_job(job_id: str, **fields: Any) -> None:
    if not job_id or not fields:
        return
    clean: dict[str, Any] = {}
    for k, v in fields.items():
        if k in ALLOWED_JOB_UPDATE_FIELDS:
            clean[k] = v
    if not clean:
        return
    clean["updated_at"] = time.time()
    set_sql = ", ".join(f"{k} = ?" for k in clean.keys())
    values = list(clean.values()) + [job_id]
    conn = _connect()
    try:
        conn.execute(f"UPDATE jobs SET {set_sql} WHERE job_id = ?", values)
    finally:
        conn.close()


def get_job(job_id: str) -> dict[str, Any] | None:
    init_db()
    conn = _connect()
    try:
        cur = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _is_pid_alive(pid: int) -> bool:
    """Check whether a Windows process ID is still running (STILL_ACTIVE == 259)."""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            # Access denied (error 5) means the process exists under another token
            err = ctypes.GetLastError()
            return err == 5
        try:
            exit_code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            if not ok:
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def reconcile_stale_jobs(force: bool = False) -> int:
    """Detect local-stage jobs whose runner process exited abnormally and stop runaway timers."""
    global _LAST_RECONCILE_TS
    now = time.time()
    if not force and (now - _LAST_RECONCILE_TS) < 10.0:
        return 0
    _LAST_RECONCILE_TS = now
    init_db()
    ph = ",".join("?" for _ in LOCAL_STAGE_STATUSES)
    conn = _connect()
    fixed = 0
    try:
        rows = conn.execute(
            f"SELECT job_id, status, output_mp4, runner_pid, updated_at FROM jobs WHERE status IN ({ph})",
            LOCAL_STAGE_STATUSES,
        ).fetchall()
        for r in rows:
            pid = r["runner_pid"]
            upd = float(r["updated_at"] or now)
            is_stale = False
            if pid is not None and int(pid) > 0:
                is_stale = not _is_pid_alive(int(pid))
            elif (now - upd) > 900.0:
                is_stale = True
            if not is_stale:
                continue
            mp4 = str(r["output_mp4"] or "")
            if r["status"] == "postprocessing" and mp4 and Path(mp4).is_file():
                detail = "本地后处理进程已中断（原片已下载，可运行 postprocess 补齐拼图与转写）"
                err_msg = "后台处理进程意外退出，原片已完整保存在本地"
            else:
                detail = "后台执行进程已中断"
                err_msg = "检测到后台调度进程已退出（未正常收尾）"
            conn.execute(
                """
                UPDATE jobs
                SET status = 'failed',
                    stage_detail = ?,
                    error_message = ?,
                    finished_at = COALESCE(finished_at, updated_at, ?),
                    updated_at = ?
                WHERE job_id = ?
                """,
                (detail, err_msg, now, now, r["job_id"]),
            )
            fixed += 1
    finally:
        conn.close()
    return fixed


def list_jobs(
    limit: int = 200,
    status: str | None = None,
    profile: str | None = None,
    query: str | None = None,
    batch_id: str | None = None,
    project_name: str | None = None,
) -> list[dict[str, Any]]:
    init_db()
    reconcile_stale_jobs()
    clauses: list[str] = []
    params: list[Any] = []

    if status:
        if status == "group_running":
            ph = ",".join("?" for _ in RUNNING_STATUSES)
            clauses.append(f"status IN ({ph})")
            params.extend(RUNNING_STATUSES)
        elif status == "group_prep":
            ph = ",".join("?" for _ in ACTIVE_PREP_STATUSES)
            clauses.append(f"status IN ({ph})")
            params.extend(ACTIVE_PREP_STATUSES)
        elif status == "group_attention":
            ph = ",".join("?" for _ in ATTENTION_STATUSES)
            clauses.append(f"status IN ({ph})")
            params.extend(ATTENTION_STATUSES)
        else:
            clauses.append("status = ?")
            params.append(status)

    if profile:
        clauses.append("profile = ?")
        params.append(profile)

    if batch_id:
        clauses.append("batch_id = ?")
        params.append(batch_id)

    if project_name:
        clauses.append("project_name = ?")
        params.append(project_name)

    if query:
        like = f"%{query.strip()}%"
        clauses.append(
            "(project_name LIKE ? OR act_label LIKE ? OR title LIKE ? OR node_id LIKE ? OR submit_id LIKE ? OR project_id LIKE ?)"
        )
        params.extend([like, like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(int(limit), 500)))

    conn = _connect()
    try:
        cur = conn.execute(
            f"SELECT * FROM jobs {where_sql} ORDER BY created_at DESC, updated_at DESC LIMIT ?",
            params,
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def list_canvases(limit: int = 50) -> list[dict[str, Any]]:
    init_db()
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT * FROM canvases ORDER BY updated_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def upsert_account(
    profile: str,
    display_name: str = "",
    available_credits: str = "",
    is_vip: bool = False,
    vip_level: str = "",
    expires_at: str = "",
) -> None:
    if not profile:
        return
    init_db()
    now = time.time()
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO accounts_cache (
                profile, display_name, available_credits, is_vip, vip_level, expires_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile) DO UPDATE SET
                display_name = excluded.display_name,
                available_credits = excluded.available_credits,
                is_vip = excluded.is_vip,
                vip_level = excluded.vip_level,
                expires_at = excluded.expires_at,
                updated_at = excluded.updated_at;
            """,
            (profile, display_name, str(available_credits), 1 if is_vip else 0, vip_level, expires_at, now),
        )
    finally:
        conn.close()


def list_accounts() -> list[dict[str, Any]]:
    init_db()
    conn = _connect()
    try:
        cur = conn.execute("SELECT * FROM accounts_cache ORDER BY CASE profile WHEN 'default' THEN 0 ELSE 1 END, profile ASC")
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def list_known_profiles() -> list[str]:
    init_db()
    profiles = ["default"]
    conn = _connect()
    try:
        for tbl in ("jobs", "canvases", "accounts_cache"):
            cur = conn.execute(f"SELECT DISTINCT profile FROM {tbl} WHERE profile IS NOT NULL AND profile != ''")
            for row in cur.fetchall():
                p = row[0]
                if p and p not in profiles:
                    profiles.append(p)
    finally:
        conn.close()
    return profiles


def get_summary_counts() -> dict[str, int]:
    init_db()
    reconcile_stale_jobs()
    conn = _connect()
    try:
        cur = conn.execute("SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status")
        by_status = {r["status"]: r["cnt"] for r in cur.fetchall()}
    finally:
        conn.close()
    return {
        "total": sum(by_status.values()),
        "running": sum(by_status.get(s, 0) for s in RUNNING_STATUSES),
        "prep": sum(by_status.get(s, 0) for s in ACTIVE_PREP_STATUSES),
        "succeeded": by_status.get("succeeded", 0),
        "attention": sum(by_status.get(s, 0) for s in ATTENTION_STATUSES),
        "dry_run_ok": by_status.get("dry_run_ok", 0),
    }


def is_safe_studio_path(raw_path: str | Path) -> Path | None:
    """Ensure a file path resolves strictly inside STUDIO_ROOT."""
    if not raw_path:
        return None
    try:
        root = STUDIO_ROOT.resolve()
        candidate = Path(str(raw_path)).resolve()
        candidate.relative_to(root)
        return candidate
    except Exception:
        return None
