#!/usr/bin/env python3
"""
Jarvis-Dou OS v0.1 — Multi-Computer AI Staff & Personal Work OS Hub.
- Personal Calendar OS + Daily Agenda + Material Dropzone + Approval-to-Memory Pipeline
- Unified Multi-Machine CLI Session Console with Weighted Load Balancing & Auto Quota Failover
- OPC Knowledge & Relationship Star Graph
- Multi-Agent Shared Long-Term Memory Vault (Antigravity / Claude Code / Codex / WorkBuddy)
- Full backwards compatibility with agy-sync-hub MCP Streamable HTTP (/mcp) & Lifecycle Hooks
- Pure Python 3.9+ standard library (zero external dependencies)
"""

import base64
import hashlib
import hmac
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse


VERSION = "0.1.0"
BIND_HOST = os.environ.get("JVD_OS_HOST", os.environ.get("AGY_HUB_HOST", "127.0.0.1"))
BIND_PORT = int(os.environ.get("JVD_OS_PORT", os.environ.get("AGY_HUB_PORT", "8765")))
DB_PATH = os.environ.get("JVD_OS_DB", os.environ.get("AGY_HUB_DB", "./data/hub.db"))
TOKEN_FILE = os.environ.get("JVD_OS_TOKEN_FILE", os.environ.get("AGY_HUB_TOKEN_FILE", ""))
GIT_ROOT = os.environ.get("JVD_OS_GIT_ROOT", os.environ.get("AGY_HUB_GIT_ROOT", "/srv/agy-git"))
UPLOAD_DIR = os.environ.get("JVD_OS_UPLOAD_DIR", os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "uploads"))
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
REQUIRE_WEB_AUTH = os.environ.get("JVD_OS_REQUIRE_WEB_AUTH", "0") == "1"

SUPPORTED_MCP_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DB_LOCK = threading.RLock()
SESSIONS_MCP: Dict[str, str] = {}
SESSIONS_LOCK = threading.Lock()
AUTH_TOKEN = ""

def _load_node_labels() -> Dict[str, Dict[str, str]]:
    raw = os.environ.get("JVD_OS_NODE_LABELS_JSON", "").strip()
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


DEFAULT_NODE_LABELS = _load_node_labels()
_NODE_PALETTE = ("#3b82f6", "#10b981", "#a855f7", "#f59e0b", "#06b6d4", "#ec4899")


def node_display_meta(node_name: str) -> Dict[str, str]:
    if node_name in DEFAULT_NODE_LABELS:
        return DEFAULT_NODE_LABELS[node_name]
    idx = sum(ord(c) for c in (node_name or "")) % len(_NODE_PALETTE)
    return {"label": node_name or "node", "color": _NODE_PALETTE[idx]}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_today_str() -> str:
    # Default display date in UTC+8 (or server local date)
    tz_offset = int(os.environ.get("JVD_OS_TZ_OFFSET", "8"))
    dt = datetime.now(timezone.utc) + timedelta(hours=tz_offset)
    return dt.strftime("%Y-%m-%d")


def load_token() -> str:
    env_tok = os.environ.get("JVD_OS_TOKEN", os.environ.get("AGY_HUB_TOKEN", "")).strip()
    if env_tok:
        return env_tok
    if TOKEN_FILE and os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    # Auto-generate local dev token if running standalone without a token file
    fallback_path = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), ".hub_token")
    os.makedirs(os.path.dirname(fallback_path), exist_ok=True)
    if os.path.exists(fallback_path):
        return open(fallback_path, "r", encoding="utf-8").read().strip()
    import secrets
    tok = secrets.token_hex(32)
    with open(fallback_path, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    try:
        os.chmod(fallback_path, 0o600)
    except OSError:
        pass
    sys.stderr.write(f"[Jarvis-Dou OS] Generated local auth token at {fallback_path}\n")
    return tok


def slugify(text: str) -> str:
    s = (text or "").strip().lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff._-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-._")
    return s or f"item-{uuid.uuid4().hex[:8]}"


def norm_path(p: str) -> str:
    if not p:
        return ""
    p = p.strip().replace("\\", "/")
    return p.rstrip("/") if len(p) > 1 and p.endswith("/") else p


def minutes_since(iso_ts: str) -> Optional[float]:
    if not iso_ts:
        return None
    try:
        dt = datetime.strptime(iso_ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 60.0
    except Exception:
        return None


def parse_iso(iso_ts: str) -> Optional[datetime]:
    if not iso_ts:
        return None
    try:
        return datetime.strptime(iso_ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return None


def get_conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    return conn


def init_db() -> None:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with DB_LOCK:
        conn = get_conn()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    owner_node TEXT DEFAULT '',
                    owner_account TEXT DEFAULT '',
                    git_remote TEXT DEFAULT '',
                    git_branch TEXT DEFAULT '',
                    last_commit TEXT DEFAULT '',
                    milestone TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    in_progress TEXT DEFAULT '',
                    next_steps TEXT DEFAULT '',
                    blockers TEXT DEFAULT '',
                    takeover_reason TEXT DEFAULT '',
                    dirty_files TEXT DEFAULT '[]',
                    last_transcript_tail TEXT DEFAULT '',
                    node_paths_json TEXT DEFAULT '{}',
                    last_heartbeat_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    node TEXT NOT NULL,
                    account TEXT DEFAULT '',
                    title TEXT DEFAULT '',
                    workspace_path TEXT DEFAULT '',
                    project_id TEXT DEFAULT '',
                    model_name TEXT DEFAULT '',
                    run_state TEXT NOT NULL DEFAULT 'IDLE',
                    last_user_input TEXT DEFAULT '',
                    last_error TEXT DEFAULT '',
                    git_branch TEXT DEFAULT '',
                    dirty_count INTEGER NOT NULL DEFAULT 0,
                    transcript_tail TEXT DEFAULT '',
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at DESC);

                CREATE TABLE IF NOT EXISTS session_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    node TEXT DEFAULT '',
                    engine TEXT DEFAULT '',
                    steps_json TEXT DEFAULT '[]',
                    content TEXT NOT NULL,
                    artifact_title TEXT DEFAULT '',
                    artifact_approved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_turns_session ON session_turns(session_id, id ASC);

                CREATE TABLE IF NOT EXISTS calendar_events (
                    id TEXT PRIMARY KEY,
                    date TEXT NOT NULL,
                    cat TEXT NOT NULL DEFAULT '工作',
                    important INTEGER NOT NULL DEFAULT 0,
                    done INTEGER NOT NULL DEFAULT 0,
                    short_title TEXT NOT NULL,
                    title TEXT NOT NULL,
                    notes TEXT DEFAULT '',
                    attachments_json TEXT DEFAULT '[]',
                    session_id TEXT DEFAULT '',
                    approval_state TEXT NOT NULL DEFAULT 'NONE',
                    artifact_title TEXT DEFAULT '',
                    artifact_content TEXT DEFAULT '',
                    mem_summary TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_cal_date ON calendar_events(date ASC, important DESC, created_at DESC);

                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    event_id TEXT DEFAULT '',
                    prompt TEXT NOT NULL,
                    workspace_path TEXT DEFAULT '',
                    preferred_engine TEXT DEFAULT 'AUTO',
                    assigned_node TEXT DEFAULT '',
                    assigned_engine TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'queued',
                    attempt INTEGER NOT NULL DEFAULT 1,
                    excluded_nodes_json TEXT DEFAULT '[]',
                    steps_json TEXT DEFAULT '[]',
                    output_text TEXT DEFAULT '',
                    artifact_title TEXT DEFAULT '',
                    error_text TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, created_at ASC);

                CREATE TABLE IF NOT EXISTS node_engines (
                    node TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    display_name TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'online',
                    quota_pct INTEGER NOT NULL DEFAULT 100,
                    active_jobs INTEGER NOT NULL DEFAULT 0,
                    cooldown_until TEXT DEFAULT '',
                    last_error TEXT DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (node, engine)
                );

                CREATE TABLE IF NOT EXISTS graph_nodes (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    node_type TEXT NOT NULL DEFAULT '项目',
                    info TEXT DEFAULT '',
                    links_json TEXT DEFAULT '[]',
                    jump_session TEXT DEFAULT '',
                    x INTEGER NOT NULL DEFAULT 380,
                    y INTEGER NOT NULL DEFAULT 180,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS graph_edges (
                    src TEXT NOT NULL,
                    dst TEXT NOT NULL,
                    relation TEXT DEFAULT '',
                    PRIMARY KEY (src, dst)
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    node TEXT DEFAULT '',
                    account TEXT DEFAULT '',
                    title TEXT DEFAULT '',
                    details TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_proj ON events(project_id, id DESC);

                CREATE TABLE IF NOT EXISTS memories (
                    memory_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL DEFAULT 'general',
                    scope TEXT NOT NULL DEFAULT 'global',
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags_json TEXT DEFAULT '[]',
                    importance INTEGER NOT NULL DEFAULT 5,
                    source_node TEXT DEFAULT '',
                    source_account TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope, importance DESC, updated_at DESC);

                CREATE TABLE IF NOT EXISTS nodes (
                    node TEXT PRIMARY KEY,
                    ssh_alias TEXT DEFAULT '',
                    account TEXT DEFAULT '',
                    os_info TEXT DEFAULT '',
                    last_seen_at TEXT NOT NULL,
                    last_status TEXT DEFAULT 'online',
                    last_workspace TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            seed_initial_os_data(conn)
            conn.commit()
        finally:
            conn.close()


def seed_initial_os_data(conn: sqlite3.Connection) -> None:
    """Seed OPC Star Graph root & initial calendar milestone only if tables are completely empty."""
    now = utc_now()
    today = local_today_str()
    g_cnt = conn.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
    if g_cnt == 0:
        initial_nodes = [
            ("opc-core", "Jarvis-Dou OS 中枢", "中枢", "个人工作 OS 核心中枢：统筹日历日程、多机 AI 幕僚军团与批准沉淀记忆。", ["多机 CLI 均衡调度", "批准即沉淀长期记忆"], "", 380, 180),
            ("opc-fleet", "多机 AI 幕僚军团", "AI会话", "由 Tailscale 互联的多台电脑 CLI 组成，按额度与活跃度均匀接单，429 自动熔断切流。", ["Antigravity / Codex / Claude / API / Ollama"], "", 550, 110),
        ]
        for nid, label, ntype, info, links, js, x, y in initial_nodes:
            conn.execute(
                "INSERT OR IGNORE INTO graph_nodes(id, label, node_type, info, links_json, jump_session, x, y, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (nid, label, ntype, info, json.dumps(links, ensure_ascii=False), js, x, y, now),
            )
        conn.execute("INSERT OR IGNORE INTO graph_edges(src, dst, relation) VALUES('opc-core', 'opc-fleet', 'dispatches')")

        # Auto-mirror existing shared projects into Star Graph!
        projs = conn.execute("SELECT project_id, name, summary, milestone FROM projects WHERE status != 'archived'").fetchall()
        coords = [(185, 95), (175, 265), (565, 260), (260, 180)]
        for i, p in enumerate(projs[:4]):
            gid = f"proj-{p['project_id']}"
            x, y = coords[i % len(coords)]
            conn.execute(
                "INSERT OR IGNORE INTO graph_nodes(id, label, node_type, info, links_json, jump_session, x, y, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (gid, p["name"][:14], "项目", p["summary"] or p["milestone"] or p["name"], json.dumps([f"项目 ID: {p['project_id']}"], ensure_ascii=False), "", x, y, now),
            )
            conn.execute("INSERT OR IGNORE INTO graph_edges(src, dst, relation) VALUES('opc-core', ?, 'owns')", (gid,))

    ev_cnt = conn.execute("SELECT COUNT(*) FROM calendar_events").fetchone()[0]
    if ev_cnt == 0:
        conn.execute(
            """
            INSERT INTO calendar_events(
                id, date, cat, important, done, short_title, title, notes,
                attachments_json, session_id, approval_state, created_at, updated_at
            ) VALUES(?, ?, '工作', 1, 0, ?, ?, ?, '[]', '', 'NONE', ?, ?)
            """,
            (
                "ev-welcome",
                today,
                "★ Jarvis-Dou OS v0.1 上线",
                "验收 Jarvis-Dou OS v0.1：体验大日历记事、一键派给四机 AI 幕僚与批准沉淀记忆",
                "点击右侧「✦ 交给 AI 幕僚」即可实际调动你在线的电脑 CLI 执行任务，产出后点击批准即可永久写入全部记忆与星图。",
                now,
                now,
            ),
        )


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    now = utc_now()
    conn.execute(
        "INSERT INTO meta(key, value, updated_at) VALUES(?, ?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, now),
    )


def get_meta(conn: sqlite3.Connection, key: str) -> Tuple[str, str]:
    row = conn.execute("SELECT value, updated_at FROM meta WHERE key=?", (key,)).fetchone()
    return (row["value"], row["updated_at"]) if row else ("", "")


def touch_node(
    conn: sqlite3.Connection, node: str, account: str = "", ssh_alias: str = "",
    os_info: str = "", status: str = "online", workspace: str = "",
) -> None:
    if not node:
        return
    now = utc_now()
    if conn.execute("SELECT node FROM nodes WHERE node=?", (node,)).fetchone():
        conn.execute(
            """
            UPDATE nodes
            SET ssh_alias = CASE WHEN ? != '' THEN ? ELSE ssh_alias END,
                account = CASE WHEN ? != '' THEN ? ELSE account END,
                os_info = CASE WHEN ? != '' THEN ? ELSE os_info END,
                last_seen_at = ?,
                last_status = CASE WHEN ? != '' THEN ? ELSE last_status END,
                last_workspace = CASE WHEN ? != '' THEN ? ELSE last_workspace END
            WHERE node = ?
            """,
            (ssh_alias, ssh_alias, account, account, os_info, os_info, now, status, status, workspace, workspace, node),
        )
    else:
        conn.execute(
            "INSERT INTO nodes(node, ssh_alias, account, os_info, last_seen_at, last_status, last_workspace) VALUES(?,?,?,?,?,?,?)",
            (node, ssh_alias or node, account, os_info, now, status or "online", workspace),
        )


def upsert_session(
    conn: sqlite3.Connection, session_id: str, node: str, account: str = "",
    workspace_path: str = "", project_id: str = "", model_name: str = "",
    run_state: str = "IDLE", last_user_input: str = "", last_error: str = "",
    git_branch: str = "", dirty_count: int = 0, transcript_tail: str = "", title_override: str = "",
) -> None:
    if not session_id:
        return
    now = utc_now()
    title = title_override.strip() if title_override else ""
    if not title and last_user_input:
        title = " ".join(last_user_input.strip().split())[:80]
    elif not title and workspace_path:
        title = f"工作区: {norm_path(workspace_path).split('/')[-1]}"
    elif not title:
        title = f"会话 {session_id[:8]}"

    if conn.execute("SELECT session_id FROM sessions WHERE session_id=?", (session_id,)).fetchone():
        conn.execute(
            """
            UPDATE sessions
            SET node = CASE WHEN ? != '' THEN ? ELSE node END,
                account = CASE WHEN ? != '' THEN ? ELSE account END,
                title = CASE WHEN ? != '' THEN ? ELSE title END,
                workspace_path = CASE WHEN ? != '' THEN ? ELSE workspace_path END,
                project_id = CASE WHEN ? != '' THEN ? ELSE project_id END,
                model_name = CASE WHEN ? != '' THEN ? ELSE model_name END,
                run_state = ?,
                last_user_input = CASE WHEN ? != '' THEN ? ELSE last_user_input END,
                last_error = ?,
                git_branch = CASE WHEN ? != '' THEN ? ELSE git_branch END,
                dirty_count = ?,
                transcript_tail = CASE WHEN ? != '' THEN ? ELSE transcript_tail END,
                updated_at = ?
            WHERE session_id = ?
            """,
            (
                node, node, account, account,
                title if (title_override or last_user_input) else "",
                title if (title_override or last_user_input) else "",
                norm_path(workspace_path), norm_path(workspace_path),
                project_id, project_id, model_name, model_name, run_state,
                last_user_input[:500], last_user_input[:500], last_error[:400],
                git_branch, git_branch, int(dirty_count),
                transcript_tail[:2500], transcript_tail[:2500], now, session_id,
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO sessions(
                session_id, node, account, title, workspace_path, project_id, model_name,
                run_state, last_user_input, last_error, git_branch, dirty_count, transcript_tail,
                started_at, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                session_id, node or "auto-queue", account, title, norm_path(workspace_path), project_id, model_name,
                run_state, last_user_input[:500], last_error[:400], git_branch, int(dirty_count),
                transcript_tail[:2500], now, now,
            ),
        )


def log_event(conn: sqlite3.Connection, project_id: str, event_type: str, node: str, account: str, title: str, details: str = "") -> None:
    conn.execute(
        "INSERT INTO events(project_id, event_type, node, account, title, details, created_at) VALUES(?,?,?,?,?,?,?)",
        (project_id, event_type, node or "", account or "", (title or "")[:300], (details or "")[:4000], utc_now()),
    )


def row_to_project(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["node_paths"] = json.loads(d.pop("node_paths_json", "{}") or "{}")
    except Exception:
        d["node_paths"] = {}
    try:
        d["dirty_files"] = json.loads(d.get("dirty_files") or "[]")
    except Exception:
        d["dirty_files"] = []
    return d


def row_to_memory(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
    except Exception:
        d["tags"] = []
    return d


def find_project_by_workspace(conn: sqlite3.Connection, node: str, workspace_path: str = "", git_remote: str = "") -> Optional[sqlite3.Row]:
    wp = norm_path(workspace_path)
    wp_lower = wp.lower()
    gr = (git_remote or "").strip().lower()
    rows = conn.execute("SELECT * FROM projects WHERE status != 'archived' ORDER BY updated_at DESC").fetchall()
    if wp:
        for r in rows:
            paths = json.loads(r["node_paths_json"] or "{}")
            if node and norm_path(paths.get(node, "")).lower() == wp_lower:
                return r
        for r in rows:
            paths = json.loads(r["node_paths_json"] or "{}")
            np = norm_path(paths.get(node, "")).lower()
            if np and (wp_lower == np or wp_lower.startswith(np + "/")):
                return r
    if gr:
        for r in rows:
            if (r["git_remote"] or "").strip().lower() == gr:
                return r
    if wp:
        base = slugify(wp.split("/")[-1])
        for r in rows:
            if r["project_id"] == base:
                return r
    return None


def upsert_project_path(existing_json: str, node: str, local_path: str) -> str:
    try:
        mapping = json.loads(existing_json or "{}")
    except Exception:
        mapping = {}
    if node and local_path:
        mapping[node] = norm_path(local_path)
    return json.dumps(mapping, ensure_ascii=False)


# ======================== Balanced Multi-Computer CLI Dispatcher ========================

def select_best_worker(
    conn: sqlite3.Connection,
    preferred_engine: str = "AUTO",
    excluded_nodes: Optional[List[str]] = None,
    prefer_different_account_from: str = "",
) -> Tuple[str, str]:
    """
    Choose the healthiest (node, engine) pair across the 4-computer CLI fleet based on:
    - online worker heartbeat (< 3 minutes fresh)
    - not in cooldown_until
    - highest remaining quota_pct minus active_jobs load penalty
    - bonus for matching preferred_engine or using an independent account bucket on failover
    """
    excluded = set(excluded_nodes or [])
    now_dt = datetime.now(timezone.utc)
    pref = (preferred_engine or "AUTO").strip().lower()

    node_rows = {r["node"]: dict(r) for r in conn.execute("SELECT * FROM nodes").fetchall()}
    eng_rows = [dict(r) for r in conn.execute("SELECT * FROM node_engines").fetchall()]

    candidates = []
    for er in eng_rows:
        nd = er["node"]
        if nd in excluded:
            continue
        ninfo = node_rows.get(nd)
        if not ninfo:
            continue
        # Require a recent worker heartbeat (within 5 min) to consider this engine actively dispatchable
        eng_age = minutes_since(er.get("updated_at"))
        if eng_age is None or eng_age > 5.0:
            continue
        if er.get("status") != "online":
            continue
        cd = parse_iso(er.get("cooldown_until", ""))
        if cd and cd > now_dt:
            continue

        eng_name = (er["engine"] or "").lower()
        if pref not in ("", "auto", "auto_balanced") and pref not in eng_name:
            continue

        score = int(er.get("quota_pct", 100)) - int(er.get("active_jobs", 0)) * 25
        # Slight preference order for general tasks: agy > codex > claude > deepseek_api > moonshot_api > dashscope_api > ollama
        tier_bonus = {
            "agy": 22,
            "codex": 18,
            "claude": 16,
            "deepseek_api": 14,
            "moonshot_api": 12,
            "dashscope_api": 10,
            "minimax_api": 8,
            "ollama": 4,
        }.get(eng_name, 5)
        score += tier_bonus
        if prefer_different_account_from and ninfo.get("account") != prefer_different_account_from:
            score += 40
        candidates.append((score, nd, er["engine"]))

    if not candidates and pref not in ("", "auto", "auto_balanced"):
        # Fallback to any healthy engine if preferred engine unavailable
        return select_best_worker(conn, "AUTO", list(excluded), prefer_different_account_from)

    if not candidates:
        return ("", "")

    candidates.sort(key=lambda x: x[0], reverse=True)
    return (candidates[0][1], candidates[0][2])


def enqueue_staff_job(
    conn: sqlite3.Connection,
    session_id: str,
    prompt: str,
    preferred_engine: str = "AUTO",
    event_id: str = "",
    workspace_path: str = "",
) -> Dict[str, Any]:
    now = utc_now()
    node, engine = select_best_worker(conn, preferred_engine=preferred_engine)
    jid = f"job-{uuid.uuid4().hex[:10]}"
    conn.execute(
        """
        INSERT INTO jobs(
            job_id, session_id, event_id, prompt, workspace_path, preferred_engine,
            assigned_node, assigned_engine, status, attempt, excluded_nodes_json,
            steps_json, created_at, updated_at
        ) VALUES(?,?,?,?,?,?,?,?, 'queued', 1, '[]', ?, ?, ?)
        """,
        (
            jid, session_id, event_id, prompt, workspace_path, preferred_engine,
            node, engine,
            json.dumps(
                [f"调度器已均衡分配 -> {node} ({engine})" if node else "等待任意在线电脑 Worker 领单…"],
                ensure_ascii=False,
            ),
            now, now,
        ),
    )
    if node:
        n_acct = (conn.execute("SELECT account FROM nodes WHERE node=?", (node,)).fetchone() or {"account": ""})["account"]
        upsert_session(
            conn, session_id=session_id, node=node, account=n_acct,
            workspace_path=workspace_path, model_name=engine, run_state="RUNNING", last_user_input=prompt,
        )
    else:
        upsert_session(
            conn, session_id=session_id, node="queue", run_state="RUNNING", last_user_input=prompt,
        )
    return {"job_id": jid, "assigned_node": node, "assigned_engine": engine}


def render_shared_memories_md(conn: sqlite3.Connection, max_bytes: int = 16000) -> Tuple[str, str]:
    rows = conn.execute("SELECT * FROM memories ORDER BY importance DESC, updated_at DESC LIMIT 80").fetchall()
    mems = [row_to_memory(r) for r in rows]

    lines = [
        "---",
        "trigger: always_on",
        'description: "Jarvis-Dou OS 全网多机自动同步共享长期记忆（由中枢自动生成，请经审批或 MCP save_memory 更新）"',
        "---",
        "",
        "# Jarvis-Dou OS · 全网共享长期记忆（自动同步 · 勿手工编辑）",
        "",
        "> 本文件由 Jarvis-Dou OS 中枢自动下发至全部接入电脑的 Antigravity / Claude Code / Codex / WorkBuddy。",
        "> 仅收纳经人工批准的有效文件摘要或显式写入的高信噪比长期记忆。",
        "",
    ]

    if not mems:
        lines.append("_（尚无共享记忆）_")
    else:
        cat_labels = {
            "approved_file": "已批准有效文件沉淀",
            "user_pref": "用户偏好与习惯",
            "company": "公司与业务知识",
            "infra": "基础设施与服务器资产",
            "workflow": "工作流与协同约定",
            "project": "项目关键上下文",
            "contact": "人脉与合作关系",
            "decision": "重要架构与产品决策",
            "pitfall": "避坑与排障经验",
            "general": "其他共享记忆",
        }
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for m in mems:
            grouped.setdefault(m.get("category") or "general", []).append(m)

        cat_order = ["approved_file", "user_pref", "company", "infra", "workflow", "project", "contact", "decision", "pitfall", "general"]
        ordered_cats = [c for c in cat_order if c in grouped] + [c for c in grouped if c not in cat_order]
        current_bytes = len("\n".join(lines).encode("utf-8"))
        truncated = 0

        for cat in ordered_cats:
            hdr = f"\n## {cat_labels.get(cat, cat)}\n"
            hb = len(hdr.encode("utf-8"))
            if current_bytes + hb > max_bytes - 400:
                truncated += len(grouped[cat])
                continue
            lines.append(hdr.strip())
            current_bytes += hb
            for m in grouped[cat]:
                tags_str = f" _({'/'.join(m['tags'])})_" if m.get("tags") else ""
                entry = f"- **{m['title']}** (`{m['memory_id']}` · {m.get('source_node') or '-'}): {m['content']}{tags_str}"
                eb = len((entry + "\n").encode("utf-8"))
                if current_bytes + eb > max_bytes - 300:
                    truncated += 1
                    continue
                lines.append(entry)
                current_bytes += eb
            lines.append("")
        if truncated > 0:
            lines.append(f"> _另有 {truncated} 条较早记忆未内联，按需调用 `search_memories` 检索。_")

    text = "\n".join(lines).strip() + "\n"
    return (text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:12])


def build_brain_bundle() -> Dict[str, Any]:
    bare = os.path.join(GIT_ROOT, "agy-shared-brain.git")
    if not os.path.isdir(bare):
        return {"ok": False, "error": "agy-shared-brain.git not found"}
    rev = subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
    if rev.returncode != 0:
        return {"ok": False, "error": "main branch empty"}
    ls = subprocess.run(["git", "--git-dir", bare, "ls-tree", "-r", "--name-only", "-z", "main"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
    if ls.returncode != 0:
        return {"ok": False, "error": "ls-tree failed"}
    files: Dict[str, str] = {}
    for raw_name in ls.stdout.split(b"\x00"):
        if not raw_name:
            continue
        rel = raw_name.decode("utf-8", errors="replace")
        if rel.startswith(".") or "/." in rel:
            continue
        blob = subprocess.run(["git", "--git-dir", bare, "show", f"main:{rel}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
        if blob.returncode == 0 and len(blob.stdout) < 512 * 1024:
            files[rel] = base64.b64encode(blob.stdout).decode("ascii")
    return {"ok": True, "commit": rev.stdout.strip()[:12], "files": files}


# ======================== MCP Tool Implementations (100% Backwards-Compatible) ========================

MCP_TOOLS = [
    {"name": "list_projects", "description": "List all shared projects, active sessions, and nodes.", "inputSchema": {"type": "object", "properties": {"status": {"type": "string"}, "include_nodes": {"type": "boolean"}}}},
    {"name": "get_project_state", "description": "Get full project state, recent events, linked sessions, and memories.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "event_limit": {"type": "integer"}}, "required": ["project_id"]}},
    {"name": "claim_or_takeover", "description": "Claim or take over a project across computers/accounts.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "name": {"type": "string"}, "local_path": {"type": "string"}, "git_remote": {"type": "string"}, "git_branch": {"type": "string"}, "reason": {"type": "string"}, "force": {"type": "boolean"}, "node": {"type": "string"}, "account": {"type": "string"}}, "required": ["project_id"]}},
    {"name": "update_progress", "description": "Update shared progress for a project.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "name": {"type": "string"}, "status": {"type": "string"}, "milestone": {"type": "string"}, "summary": {"type": "string"}, "in_progress": {"type": "string"}, "next_steps": {"type": "string"}, "blockers": {"type": "string"}, "git_remote": {"type": "string"}, "git_branch": {"type": "string"}, "last_commit": {"type": "string"}, "local_path": {"type": "string"}, "dirty_files": {"type": "array", "items": {"type": "string"}}, "note": {"type": "string"}, "node": {"type": "string"}, "account": {"type": "string"}}, "required": ["project_id"]}},
    {"name": "report_quota_or_handoff", "description": "Mark a project as needs_takeover on quota limit or handoff.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "reason": {"type": "string"}, "completed_just_now": {"type": "string"}, "next_steps": {"type": "string"}, "git_branch": {"type": "string"}, "last_commit": {"type": "string"}, "pushed_to_remote": {"type": "boolean"}, "dirty_files": {"type": "array", "items": {"type": "string"}}, "local_path": {"type": "string"}, "node": {"type": "string"}, "account": {"type": "string"}}, "required": ["project_id", "reason", "next_steps"]}},
    {"name": "add_handoff_note", "description": "Append a note to a project timeline.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "category": {"type": "string"}, "title": {"type": "string"}, "details": {"type": "string"}, "node": {"type": "string"}, "account": {"type": "string"}}, "required": ["project_id", "title"]}},
    {"name": "save_memory", "description": "Save or update a shared long-term memory across all connected computers and AI agents (never store secrets).", "inputSchema": {"type": "object", "properties": {"memory_id": {"type": "string"}, "category": {"type": "string"}, "scope": {"type": "string"}, "title": {"type": "string"}, "content": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}}, "importance": {"type": "integer"}, "node": {"type": "string"}, "account": {"type": "string"}}, "required": ["title", "content"]}},
    {"name": "search_memories", "description": "Search shared long-term memories across all computers.", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "category": {"type": "string"}, "scope": {"type": "string"}, "limit": {"type": "integer"}}}},
    {"name": "delete_memory", "description": "Delete a shared memory by memory_id.", "inputSchema": {"type": "object", "properties": {"memory_id": {"type": "string"}}, "required": ["memory_id"]}},
    {"name": "archive_project", "description": "Archive a completed or obsolete project.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "reason": {"type": "string"}, "node": {"type": "string"}, "account": {"type": "string"}}, "required": ["project_id"]}},
]


def execute_tool(name: str, args: Dict[str, Any], default_node: str, default_account: str) -> Tuple[bool, Any]:
    args = args or {}
    node = (args.get("node") or default_node or "unknown-node").strip()
    account = (args.get("account") or default_account or "").strip()

    with DB_LOCK:
        conn = get_conn()
        try:
            if node and node != "unknown-node":
                touch_node(conn, node=node, account=account)

            if name == "list_projects":
                sf = (args.get("status") or "").strip().lower()
                if sf == "all":
                    rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
                elif sf:
                    rows = conn.execute("SELECT * FROM projects WHERE status=? ORDER BY updated_at DESC", (sf,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM projects WHERE status != 'archived' ORDER BY updated_at DESC").fetchall()
                projs = [row_to_project(r) for r in rows]
                res: Dict[str, Any] = {
                    "server_time_utc": utc_now(),
                    "version": VERSION,
                    "projects": projs,
                    "shared_memory_count": conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0],
                    "recent_sessions": [dict(s) for s in conn.execute("SELECT session_id, node, account, title, project_id, run_state, updated_at FROM sessions ORDER BY updated_at DESC LIMIT 12").fetchall()],
                }
                if args.get("include_nodes", True):
                    res["nodes"] = [dict(nr) for nr in conn.execute("SELECT * FROM nodes ORDER BY node ASC").fetchall()]
                conn.commit()
                return (False, res)

            elif name == "get_project_state":
                q = (args.get("project_id") or "").strip()
                row = conn.execute("SELECT * FROM projects WHERE project_id=?", (slugify(q),)).fetchone() or conn.execute("SELECT * FROM projects WHERE project_id=?", (q,)).fetchone()
                if not row:
                    return (True, {"error": f"Project not found: {q}"})
                p = row_to_project(row)
                p["recent_events"] = [dict(e) for e in conn.execute("SELECT * FROM events WHERE project_id=? ORDER BY id DESC LIMIT ?", (p["project_id"], min(int(args.get("event_limit", 15)), 50))).fetchall()]
                conn.commit()
                return (False, p)

            elif name == "claim_or_takeover":
                pid = slugify(args.get("project_id", ""))
                now = utc_now()
                lp = norm_path(args.get("local_path", ""))
                row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
                if row:
                    age = minutes_since(row["last_heartbeat_at"] or row["updated_at"])
                    if row["owner_node"] and row["owner_node"] != node and row["status"] == "active" and age is not None and age < 20.0 and not args.get("force", False):
                        return (False, {"taken_over": False, "warning": f"Active on {row['owner_node']} {round(age,1)}m ago; pass force=true to override.", "project": row_to_project(row)})
                    npaths = upsert_project_path(row["node_paths_json"], node, lp)
                    conn.execute(
                        "UPDATE projects SET status='active', owner_node=?, owner_account=?, takeover_reason='', node_paths_json=?, last_heartbeat_at=?, updated_at=? WHERE project_id=?",
                        (node, account, npaths, now, now, pid),
                    )
                    log_event(conn, pid, "takeover" if row["owner_node"] != node else "claim", node, account, f"Claim/Takeover -> {node}", args.get("reason", ""))
                else:
                    npaths = upsert_project_path("{}", node, lp)
                    conn.execute(
                        "INSERT INTO projects(project_id, name, status, owner_node, owner_account, git_remote, git_branch, node_paths_json, last_heartbeat_at, created_at, updated_at) VALUES(?,?,'active',?,?,?,?,?,?,?,?)",
                        (pid, args.get("name") or pid, node, account, args.get("git_remote", ""), args.get("git_branch", ""), npaths, now, now, now),
                    )
                    log_event(conn, pid, "claim", node, account, f"Created & claimed by {node}", args.get("reason", ""))
                updated = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
                conn.commit()
                return (False, {"taken_over": True, "project": row_to_project(updated)})

            elif name == "update_progress":
                pid = slugify(args.get("project_id", ""))
                now = utc_now()
                lp = norm_path(args.get("local_path", ""))
                row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
                if not row:
                    conn.execute(
                        "INSERT INTO projects(project_id, name, status, owner_node, owner_account, milestone, summary, in_progress, next_steps, node_paths_json, last_heartbeat_at, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (pid, args.get("name") or pid, args.get("status") or "active", node, account, args.get("milestone", ""), args.get("summary", ""), args.get("in_progress", ""), args.get("next_steps", ""), upsert_project_path("{}", node, lp), now, now, now),
                    )
                else:
                    fields = ["owner_node=?", "owner_account=?", "last_heartbeat_at=?", "updated_at=?"]
                    vals: List[Any] = [node, account, now, now]
                    for col in ("name", "status", "git_remote", "git_branch", "last_commit", "milestone", "summary", "in_progress", "next_steps", "blockers"):
                        if col in args and args[col] is not None:
                            fields.append(f"{col}=?")
                            vals.append(str(args[col]).strip())
                    if lp:
                        fields.append("node_paths_json=?")
                        vals.append(upsert_project_path(row["node_paths_json"], node, lp))
                    vals.append(pid)
                    conn.execute(f"UPDATE projects SET {', '.join(fields)} WHERE project_id=?", vals)
                log_event(conn, pid, "progress", node, account, args.get("note") or args.get("milestone") or "Progress updated", args.get("summary", ""))
                updated = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
                conn.commit()
                return (False, {"updated": True, "project": row_to_project(updated)})

            elif name == "report_quota_or_handoff":
                pid = slugify(args.get("project_id", ""))
                now = utc_now()
                reason = args.get("reason") or "Quota/handoff"
                conn.execute(
                    "UPDATE projects SET status='needs_takeover', owner_node=?, owner_account=?, takeover_reason=?, next_steps=?, updated_at=? WHERE project_id=?",
                    (node, account, reason, args.get("next_steps", ""), now, pid),
                )
                touch_node(conn, node=node, account=account, status="quota_limited")
                log_event(conn, pid, "quota_handoff", node, account, f"NEEDS TAKEOVER ({node}): {reason}", args.get("next_steps", ""))
                rec_node, rec_eng = select_best_worker(conn, excluded_nodes=[node], prefer_different_account_from=account)
                conn.commit()
                return (False, {"marked_needs_takeover": True, "recommended_node": rec_node, "recommended_engine": rec_eng})

            elif name == "add_handoff_note":
                pid = slugify(args.get("project_id", ""))
                log_event(conn, pid, args.get("category") or "note", node, account, args.get("title", ""), args.get("details", ""))
                conn.commit()
                return (False, {"logged": True})

            elif name == "save_memory":
                title = (args.get("title") or "").strip()
                content = (args.get("content") or "").strip()
                if not title or not content:
                    return (True, {"error": "title and content required"})
                mid = slugify(args.get("memory_id") or title)
                cat = (args.get("category") or "general").strip().lower()
                scope = (args.get("scope") or "global").strip()
                tags = args.get("tags") or []
                if not isinstance(tags, list):
                    tags = [str(tags)]
                imp = max(1, min(int(args.get("importance", 6)), 10))
                now = utc_now()
                if conn.execute("SELECT memory_id FROM memories WHERE memory_id=?", (mid,)).fetchone():
                    conn.execute(
                        "UPDATE memories SET category=?, scope=?, title=?, content=?, tags_json=?, importance=?, source_node=?, source_account=?, updated_at=? WHERE memory_id=?",
                        (cat, scope, title[:200], content[:4000], json.dumps(tags[:20], ensure_ascii=False), imp, node, account, now, mid),
                    )
                else:
                    conn.execute(
                        "INSERT INTO memories(memory_id, category, scope, title, content, tags_json, importance, source_node, source_account, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (mid, cat, scope, title[:200], content[:4000], json.dumps(tags[:20], ensure_ascii=False), imp, node, account, now, now),
                    )
                saved = conn.execute("SELECT * FROM memories WHERE memory_id=?", (mid,)).fetchone()
                conn.commit()
                return (False, {"saved": True, "memory": row_to_memory(saved)})

            elif name == "search_memories":
                q = (args.get("query") or "").strip().lower()
                rows = conn.execute("SELECT * FROM memories ORDER BY importance DESC, updated_at DESC").fetchall()
                out = []
                for r in rows:
                    m = row_to_memory(r)
                    if args.get("category") and m["category"] != args["category"]:
                        continue
                    if args.get("scope") and m["scope"] != args["scope"]:
                        continue
                    if q and q not in f"{m['memory_id']} {m['title']} {m['content']} {' '.join(m['tags'])}".lower():
                        continue
                    out.append(m)
                    if len(out) >= int(args.get("limit", 30)):
                        break
                return (False, {"count": len(out), "memories": out})

            elif name == "delete_memory":
                mid = slugify(args.get("memory_id") or "")
                cur = conn.execute("DELETE FROM memories WHERE memory_id=?", (mid,))
                conn.commit()
                return (False, {"deleted": cur.rowcount > 0, "memory_id": mid})

            elif name == "archive_project":
                pid = slugify(args.get("project_id") or "")
                conn.execute("UPDATE projects SET status='archived', updated_at=? WHERE project_id=?", (utc_now(), pid))
                conn.commit()
                return (False, {"archived": True, "project_id": pid})

            return (True, {"error": f"Unknown tool: {name}"})
        finally:
            conn.close()


# ======================== OS API & Worker Protocol Handlers ========================

def build_os_bootstrap() -> Dict[str, Any]:
    with DB_LOCK:
        conn = get_conn()
        try:
            today = local_today_str()
            cal_rows = [dict(r) for r in conn.execute("SELECT * FROM calendar_events ORDER BY date ASC, important DESC, created_at DESC").fetchall()]
            for c in cal_rows:
                try:
                    c["attachments"] = json.loads(c.pop("attachments_json", "[]") or "[]")
                except Exception:
                    c["attachments"] = []

            sess_rows = [dict(r) for r in conn.execute("SELECT * FROM sessions ORDER BY CASE run_state WHEN 'QUOTA_LIMIT' THEN 0 WHEN 'RUNNING' THEN 1 ELSE 2 END, updated_at DESC LIMIT 60").fetchall()]
            for s in sess_rows:
                s["age_min"] = round(minutes_since(s.get("updated_at")) or 0.0, 1)
                dm = node_display_meta(s["node"])
                s["node_label"] = dm["label"]
                turns = [dict(t) for t in conn.execute("SELECT * FROM session_turns WHERE session_id=? ORDER BY id ASC LIMIT 60", (s["session_id"],)).fetchall()]
                for t in turns:
                    try:
                        t["steps"] = json.loads(t.pop("steps_json", "[]") or "[]")
                    except Exception:
                        t["steps"] = []
                s["turns"] = turns
                # Latest job steps if running
                jrow = conn.execute("SELECT * FROM jobs WHERE session_id=? ORDER BY created_at DESC LIMIT 1", (s["session_id"],)).fetchone()
                if jrow:
                    jd = dict(jrow)
                    jd["steps"] = json.loads(jd.pop("steps_json", "[]") or "[]")
                    s["latest_job"] = jd

            nodes = [dict(r) for r in conn.execute("SELECT * FROM nodes ORDER BY node ASC").fetchall()]
            eng_rows = [dict(r) for r in conn.execute("SELECT * FROM node_engines ORDER BY node ASC, engine ASC").fetchall()]
            eng_by_node: Dict[str, List[Dict[str, Any]]] = {}
            now_dt = datetime.now(timezone.utc)
            for er in eng_rows:
                cd = parse_iso(er.get("cooldown_until", ""))
                age = minutes_since(er.get("updated_at"))
                er["worker_live"] = (age is not None and age <= 5.0)
                er["in_cooldown"] = bool(cd and cd > now_dt)
                eng_by_node.setdefault(er["node"], []).append(er)

            for n in nodes:
                dm = node_display_meta(n["node"])
                n["display_label"] = dm["label"]
                n["color"] = dm["color"]
                n["age_min"] = round(minutes_since(n.get("last_seen_at")) or 0.0, 1)
                n["engines"] = eng_by_node.get(n["node"], [])
                n["worker_online"] = any(e["worker_live"] for e in n["engines"])

            memories = [row_to_memory(r) for r in conn.execute("SELECT * FROM memories ORDER BY importance DESC, updated_at DESC LIMIT 120").fetchall()]
            projects = [row_to_project(r) for r in conn.execute("SELECT * FROM projects WHERE status != 'archived' ORDER BY updated_at DESC").fetchall()]

            g_nodes = [dict(r) for r in conn.execute("SELECT * FROM graph_nodes ORDER BY created_at ASC").fetchall()]
            for gn in g_nodes:
                gn["links"] = json.loads(gn.pop("links_json", "[]") or "[]")
            g_edges = [dict(r) for r in conn.execute("SELECT * FROM graph_edges").fetchall()]
            backup_val, backup_ts = get_meta(conn, "last_mac_backup")

            return {
                "ok": True,
                "version": VERSION,
                "today": today,
                "server_time_utc": utc_now(),
                "calendar_events": cal_rows,
                "sessions": sess_rows,
                "nodes": nodes,
                "memories": memories,
                "projects": projects,
                "graph": {"nodes": g_nodes, "edges": g_edges},
                "backup": {"info": backup_val, "updated_at": backup_ts},
            }
        finally:
            conn.close()


def handle_worker_heartbeat(payload: Dict[str, Any]) -> Dict[str, Any]:
    node = (payload.get("node") or "").strip()
    account = (payload.get("account") or "").strip()
    os_info = (payload.get("os_info") or "").strip()
    engines = payload.get("engines") or []
    now = utc_now()
    now_dt = datetime.now(timezone.utc)

    with DB_LOCK:
        conn = get_conn()
        try:
            if node:
                touch_node(conn, node=node, account=account, os_info=os_info, status="online")

            # Upsert engine health & quota without erasing active cooldown_until
            for e in engines:
                ename = str(e.get("engine") or "").strip()
                if not ename:
                    continue
                existing = conn.execute("SELECT cooldown_until FROM node_engines WHERE node=? AND engine=?", (node, ename)).fetchone()
                cd_until = existing["cooldown_until"] if existing else ""
                cd_dt = parse_iso(cd_until)
                status = "cooldown" if (cd_dt and cd_dt > now_dt) else str(e.get("status") or "online")
                conn.execute(
                    """
                    INSERT INTO node_engines(node, engine, display_name, status, quota_pct, active_jobs, cooldown_until, updated_at)
                    VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(node, engine) DO UPDATE SET
                      display_name=excluded.display_name,
                      status=CASE WHEN cooldown_until != '' AND cooldown_until > ? THEN 'cooldown' ELSE excluded.status END,
                      quota_pct=excluded.quota_pct,
                      active_jobs=excluded.active_jobs,
                      updated_at=excluded.updated_at
                    """,
                    (
                        node, ename, str(e.get("display_name") or ename), status,
                        int(e.get("quota_pct", 100)), int(e.get("active_jobs", 0)), cd_until, now, now,
                    ),
                )

            # Re-queue stale running jobs whose worker vanished (> 4 min without progress)
            stale_cutoff = (now_dt - timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
            stale_jobs = conn.execute("SELECT * FROM jobs WHERE status='running' AND updated_at < ?", (stale_cutoff,)).fetchall()
            for sj in stale_jobs:
                excl = json.loads(sj["excluded_nodes_json"] or "[]")
                if sj["assigned_node"] and sj["assigned_node"] not in excl:
                    excl.append(sj["assigned_node"])
                nxt_node, nxt_eng = select_best_worker(conn, preferred_engine=sj["preferred_engine"], excluded_nodes=excl)
                if nxt_node and sj["attempt"] < 4:
                    conn.execute(
                        "UPDATE jobs SET status='queued', assigned_node=?, assigned_engine=?, attempt=attempt+1, excluded_nodes_json=?, updated_at=? WHERE job_id=?",
                        (nxt_node, nxt_eng, json.dumps(excl), now, sj["job_id"]),
                    )
                    conn.execute(
                        "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, created_at) VALUES(?, 'system', ?, ?, '[]', ?, ?)",
                        (sj["session_id"], nxt_node, nxt_eng, f"⚡ 节点 {sj['assigned_node']} 超时失联，已自动无感漂移至 {nxt_node} ({nxt_eng}) 续跑。", now),
                    )

            # Claim a queued job assigned to this node OR unassigned
            claimed_job = None
            my_engine_names = {str(e.get("engine") or "") for e in engines}
            can_take = payload.get("accept_jobs", True)
            if can_take and node and my_engine_names:
                jrow = conn.execute(
                    "SELECT * FROM jobs WHERE status='queued' AND (assigned_node=? OR assigned_node='') ORDER BY created_at ASC LIMIT 1",
                    (node,),
                ).fetchone()
                if jrow:
                    eng_to_use = jrow["assigned_engine"]
                    if not eng_to_use or eng_to_use not in my_engine_names:
                        # Pick best matching available engine on this worker
                        for pref_e in ("agy", "codex", "claude", "deepseek_api", "moonshot_api", "dashscope_api", "minimax_api", "ollama"):
                            if pref_e in my_engine_names:
                                eng_to_use = pref_e
                                break
                    if eng_to_use:
                        conn.execute(
                            "UPDATE jobs SET status='running', assigned_node=?, assigned_engine=?, updated_at=? WHERE job_id=?",
                            (node, eng_to_use, now, jrow["job_id"]),
                        )
                        upsert_session(conn, session_id=jrow["session_id"], node=node, account=account, model_name=eng_to_use, run_state="RUNNING")
                        # Fetch recent session turns as conversation context for seamless failover!
                        prev_turns = [
                            {"role": t["role"], "content": t["content"][:1500]}
                            for t in conn.execute("SELECT role, content FROM session_turns WHERE session_id=? ORDER BY id DESC LIMIT 8", (jrow["session_id"],)).fetchall()
                        ][::-1]
                        claimed_job = dict(jrow)
                        claimed_job["assigned_node"] = node
                        claimed_job["assigned_engine"] = eng_to_use
                        claimed_job["history"] = prev_turns

            mem_md, mem_ver = render_shared_memories_md(conn)
            need_mem = (payload.get("memories_version") != mem_ver)
            conn.commit()
            return {
                "ok": True,
                "server_time_utc": now,
                "job": claimed_job,
                "memories_version": mem_ver,
                "memories_md": mem_md if need_mem else "",
            }
        finally:
            conn.close()


def handle_worker_job_progress(payload: Dict[str, Any]) -> Dict[str, Any]:
    jid = str(payload.get("job_id") or "")
    steps = payload.get("steps") or []
    partial = str(payload.get("partial_text") or "")
    now = utc_now()
    with DB_LOCK:
        conn = get_conn()
        try:
            conn.execute(
                "UPDATE jobs SET steps_json=?, output_text=CASE WHEN ? != '' THEN ? ELSE output_text END, updated_at=? WHERE job_id=?",
                (json.dumps(steps[:30], ensure_ascii=False), partial, partial[:20000], now, jid),
            )
            conn.commit()
            return {"ok": True}
        finally:
            conn.close()


def handle_worker_job_complete(payload: Dict[str, Any]) -> Dict[str, Any]:
    jid = str(payload.get("job_id") or "")
    node = str(payload.get("node") or "")
    engine = str(payload.get("engine") or "")
    ok = bool(payload.get("ok", False))
    quota_limited = bool(payload.get("quota_limited", False))
    output_text = str(payload.get("output_text") or "").strip()
    error_text = str(payload.get("error_text") or "").strip()
    steps = payload.get("steps") or []
    artifact_title = str(payload.get("artifact_title") or "").strip()
    now = utc_now()

    with DB_LOCK:
        conn = get_conn()
        try:
            jrow = conn.execute("SELECT * FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if not jrow:
                return {"ok": False, "error": "job not found"}
            sid = jrow["session_id"]
            ev_id = jrow["event_id"]

            # Automatic quota circuit-breaker & cross-node failover!
            if (not ok) and (quota_limited or any(k in error_text.lower() for k in ("429", "quota", "rate limit", "exhausted", "capacity"))):
                cd_until = (datetime.now(timezone.utc) + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
                conn.execute(
                    "UPDATE node_engines SET status='cooldown', quota_pct=0, cooldown_until=?, last_error=?, updated_at=? WHERE node=? AND engine=?",
                    (cd_until, error_text[:300], now, node, engine),
                )
                excl = json.loads(jrow["excluded_nodes_json"] or "[]")
                if node and node not in excl:
                    excl.append(node)
                prev_acct = (conn.execute("SELECT account FROM nodes WHERE node=?", (node,)).fetchone() or {"account": ""})["account"]
                nxt_node, nxt_eng = select_best_worker(conn, preferred_engine="AUTO", excluded_nodes=excl, prefer_different_account_from=prev_acct)

                if nxt_node and jrow["attempt"] < 4:
                    conn.execute(
                        "UPDATE jobs SET status='queued', assigned_node=?, assigned_engine=?, attempt=attempt+1, excluded_nodes_json=?, error_text=?, updated_at=? WHERE job_id=?",
                        (nxt_node, nxt_eng, json.dumps(excl), error_text[:400], now, jid),
                    )
                    conn.execute(
                        "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, created_at) VALUES(?, 'system', ?, ?, '[]', ?, ?)",
                        (sid, nxt_node, nxt_eng, f"⚡ 自动熔断无缝切机：{node} ({engine}) 触发限额冷却 30m ➔ 已自动切换至 {nxt_node} ({nxt_eng}) 携上下文继续执行！", now),
                    )
                    conn.commit()
                    return {"ok": True, "requeued_to": nxt_node, "engine": nxt_eng}

            if ok:
                if not artifact_title:
                    artifact_title = f"{jrow['prompt'].strip().splitlines()[0][:24]}_交付成果.md"
                conn.execute(
                    "UPDATE jobs SET status='done', steps_json=?, output_text=?, artifact_title=?, updated_at=? WHERE job_id=?",
                    (json.dumps(steps[:30], ensure_ascii=False), output_text[:40000], artifact_title, now, jid),
                )
                conn.execute(
                    "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, artifact_title, artifact_approved, created_at) VALUES(?, 'agent', ?, ?, ?, ?, ?, 0, ?)",
                    (sid, node, engine, json.dumps(steps[:30], ensure_ascii=False), output_text[:30000] or "(执行完成)", artifact_title, now),
                )
                upsert_session(conn, session_id=sid, node=node, model_name=engine, run_state="IDLE", transcript_tail=output_text[:2000])
                if ev_id:
                    mem_sum = " ".join(output_text.split())[:260]
                    conn.execute(
                        "UPDATE calendar_events SET approval_state='PENDING', artifact_title=?, artifact_content=?, mem_summary=?, updated_at=? WHERE id=?",
                        (artifact_title, output_text[:25000], mem_sum, now, ev_id),
                    )
            else:
                conn.execute(
                    "UPDATE jobs SET status='failed', steps_json=?, error_text=?, updated_at=? WHERE job_id=?",
                    (json.dumps(steps[:30], ensure_ascii=False), error_text[:1000], now, jid),
                )
                conn.execute(
                    "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, created_at) VALUES(?, 'system', ?, ?, ?, ?, ?)",
                    (sid, node, engine, json.dumps(steps[:30], ensure_ascii=False), f"⚠ 执行失败 ({node}/{engine}): {error_text or '未知错误'}", now),
                )
                upsert_session(conn, session_id=sid, node=node, model_name=engine, run_state="ERROR", last_error=error_text[:400])

            conn.commit()
            return {"ok": True}
        finally:
            conn.close()


# ======================== HTTP Server ========================

class JarvisOSHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write(f"[{utc_now()}] {self.address_string()} - {format % args}\n")

    def _check_auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        return hmac.compare_digest(auth[7:].strip(), AUTH_TOKEN)

    def _send_json(self, status: int, data: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()

    def _read_json_body(self, max_bytes: int = 6 * 1024 * 1024) -> Tuple[Optional[Any], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return (None, "Invalid Content-Length")
        if length <= 0:
            return ({}, None)
        if length > max_bytes:
            return (None, "Payload too large")
        try:
            return (json.loads(self.rfile.read(length).decode("utf-8")), None)
        except Exception as e:
            return (None, f"Invalid JSON: {e}")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/health":
            self._send_json(HTTPStatus.OK, {"ok": True, "service": "jarvis-dou-os", "version": VERSION, "time": utc_now()})
            return

        if path in ("/", "/desk", "/dashboard"):
            idx = os.path.join(STATIC_DIR, "index.html")
            if not os.path.isfile(idx):
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "static/index.html missing"})
                return
            raw = open(idx, "rb").read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path in ("/api/os/bootstrap", "/api/workbench-state"):
            if REQUIRE_WEB_AUTH and not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            self._send_json(HTTPStatus.OK, build_os_bootstrap())
            return

        if path == "/api/memories-md":
            if not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            with DB_LOCK:
                conn = get_conn()
                try:
                    md, ver = render_shared_memories_md(conn)
                finally:
                    conn.close()
            self._send_json(HTTPStatus.OK, {"ok": True, "version": ver, "markdown": md})
            return

        if path == "/api/brain-bundle":
            if not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            self._send_json(HTTPStatus.OK, build_brain_bundle())
            return

        if path in ("/mcp", "/mcp/"):
            self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
            self.send_header("Allow", "POST, DELETE")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if path in ("/mcp", "/mcp/"):
            if not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            sid = self.headers.get("Mcp-Session-Id", "")
            if sid:
                with SESSIONS_LOCK:
                    SESSIONS_MCP.pop(sid, None)
            self._send_empty(HTTPStatus.OK)
            return

        if path.startswith("/api/os/events/"):
            if REQUIRE_WEB_AUTH and not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            ev_id = path.split("/")[-1]
            with DB_LOCK:
                conn = get_conn()
                try:
                    conn.execute("DELETE FROM calendar_events WHERE id=?", (ev_id,))
                    conn.commit()
                finally:
                    conn.close()
            self._send_json(HTTPStatus.OK, {"ok": True, "deleted": ev_id})
            return

        if path.startswith("/api/os/memories/"):
            if REQUIRE_WEB_AUTH and not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            mid = path.split("/")[-1]
            with DB_LOCK:
                conn = get_conn()
                try:
                    conn.execute("DELETE FROM memories WHERE memory_id=?", (mid,))
                    conn.commit()
                finally:
                    conn.close()
            self._send_json(HTTPStatus.OK, {"ok": True, "deleted": mid})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path
        if REQUIRE_WEB_AUTH and not self._check_auth():
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return
        body, err = self._read_json_body()
        if err:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err})
            return
        if path.startswith("/api/os/events/"):
            ev_id = path.split("/")[-1]
            data = body if isinstance(body, dict) else {}
            with DB_LOCK:
                conn = get_conn()
                try:
                    fields, vals = ["updated_at=?"], [utc_now()]
                    for col in ("date", "cat", "short_title", "title", "notes", "approval_state"):
                        if col in data:
                            fields.append(f"{col}=?")
                            vals.append(str(data[col]))
                    for bcol in ("done", "important"):
                        if bcol in data:
                            fields.append(f"{bcol}=?")
                            vals.append(1 if data[bcol] else 0)
                    vals.append(ev_id)
                    conn.execute(f"UPDATE calendar_events SET {', '.join(fields)} WHERE id=?", vals)
                    conn.commit()
                finally:
                    conn.close()
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path

        # Web UI OS routes (accessible on private Tailscale LAN by default, or guarded by JVD_OS_REQUIRE_WEB_AUTH=1)
        if path.startswith("/api/os/"):
            if REQUIRE_WEB_AUTH and not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            body, err = self._read_json_body()
            if err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err})
                return
            self._handle_os_post(path, body if isinstance(body, dict) else {})
            return

        # All other POST endpoints (/mcp, /api/worker/*, /api/session-*, /api/auto-checkpoint, /api/backup-ack) require strict Bearer token!
        if not self._check_auth():
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        body, err = self._read_json_body()
        if err:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err})
            return
        data = body if isinstance(body, dict) else {}

        if path in ("/mcp", "/mcp/"):
            self._handle_mcp(body)
            return
        if path == "/api/worker/heartbeat":
            self._send_json(HTTPStatus.OK, handle_worker_heartbeat(data))
            return
        if path == "/api/worker/job-progress":
            self._send_json(HTTPStatus.OK, handle_worker_job_progress(data))
            return
        if path == "/api/worker/job-complete":
            self._send_json(HTTPStatus.OK, handle_worker_job_complete(data))
            return
        if path == "/api/session-brief":
            self._send_json(HTTPStatus.OK, self._handle_hook_session_brief(data))
            return
        if path == "/api/session-event":
            self._send_json(HTTPStatus.OK, self._handle_hook_session_event(data))
            return
        if path == "/api/auto-checkpoint":
            self._send_json(HTTPStatus.OK, self._handle_hook_auto_checkpoint(data))
            return
        if path == "/api/register-project":
            is_err, res = execute_tool("claim_or_takeover", data, self.headers.get("X-AGY-Node", ""), self.headers.get("X-AGY-Account", ""))
            if not is_err and any(k in data for k in ("milestone", "summary", "in_progress", "next_steps")):
                execute_tool("update_progress", data, self.headers.get("X-AGY-Node", ""), self.headers.get("X-AGY-Account", ""))
            self._send_json(HTTPStatus.BAD_REQUEST if is_err else HTTPStatus.OK, res)
            return
        if path == "/api/save-memory":
            is_err, res = execute_tool("save_memory", data, self.headers.get("X-AGY-Node", ""), self.headers.get("X-AGY-Account", ""))
            self._send_json(HTTPStatus.BAD_REQUEST if is_err else HTTPStatus.OK, res)
            return
        if path == "/api/backup-ack":
            with DB_LOCK:
                conn = get_conn()
                try:
                    set_meta(conn, "last_mac_backup", str(data.get("info") or "OK")[:300])
                    conn.commit()
                finally:
                    conn.close()
            self._send_json(HTTPStatus.OK, {"ok": True, "recorded_at": utc_now()})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    # ---------------- Web OS Action Handlers ----------------

    def _handle_os_post(self, path: str, data: Dict[str, Any]) -> None:
        now = utc_now()
        with DB_LOCK:
            conn = get_conn()
            try:
                if path == "/api/os/events":
                    raw_title = (data.get("title") or "").strip()
                    if not raw_title:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "title required"})
                        return
                    date_str = (data.get("date") or local_today_str()).strip()
                    # Natural language relative date inference if not explicitly forced
                    if data.get("auto_parse", True):
                        base_dt = datetime.strptime(local_today_str(), "%Y-%m-%d")
                        if "后天" in raw_title:
                            date_str = (base_dt + timedelta(days=2)).strftime("%Y-%m-%d")
                        elif "明天" in raw_title:
                            date_str = (base_dt + timedelta(days=1)).strftime("%Y-%m-%d")
                    cat = (data.get("cat") or "").strip()
                    if not cat:
                        cat = "学习" if any(k in raw_title for k in ("学习", "研报", "读书", "论文")) else ("生活" if any(k in raw_title for k in ("生活", "体检", "家", "通讯录")) else "工作")
                    important = 1 if (data.get("important") or any(k in raw_title for k in ("重要", "评审", "上线", "截止", "会议", "合同"))) else 0
                    clean_short = re.sub(r"^(今天|明天|后天)[，,\s]*", "", raw_title)[:14]
                    short_title = ("★ " + clean_short) if important else clean_short
                    ev_id = f"ev-{uuid.uuid4().hex[:8]}"
                    atts = data.get("attachments") or []
                    conn.execute(
                        """
                        INSERT INTO calendar_events(
                            id, date, cat, important, done, short_title, title, notes,
                            attachments_json, session_id, approval_state, created_at, updated_at
                        ) VALUES(?,?,?,?,0,?,?,?,?, '', 'NONE', ?, ?)
                        """,
                        (ev_id, date_str, cat, important, short_title, raw_title, (data.get("notes") or "").strip(), json.dumps(atts, ensure_ascii=False), now, now),
                    )
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "id": ev_id, "date": date_str, "short_title": short_title})
                    return

                if path == "/api/os/upload-material":
                    fname = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff._-]", "_", str(data.get("filename") or "material.txt"))[:100]
                    content_b64 = str(data.get("content_base64") or "")
                    text_preview = str(data.get("text_preview") or "")
                    date_str = (data.get("date") or local_today_str()).strip()
                    saved_name = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{fname}"
                    saved_path = os.path.join(UPLOAD_DIR, saved_name)
                    if content_b64:
                        raw_bytes = base64.b64decode(content_b64)
                        with open(saved_path, "wb") as f:
                            f.write(raw_bytes)
                        if not text_preview and len(raw_bytes) < 120000 and b"\x00" not in raw_bytes[:2048]:
                            text_preview = raw_bytes.decode("utf-8", errors="replace")[:4000]
                    ev_id = f"ev-{uuid.uuid4().hex[:8]}"
                    title = f"消化资料《{fname}》并提炼要点与行动清单"
                    notes = f"已上传至中枢 uploads/{saved_name}" + (f"\n内容预览：\n{text_preview[:800]}" if text_preview else "")
                    conn.execute(
                        """
                        INSERT INTO calendar_events(
                            id, date, cat, important, done, short_title, title, notes,
                            attachments_json, session_id, approval_state, created_at, updated_at
                        ) VALUES(?, ?, '工作', 1, 0, ?, ?, ?, ?, '', 'NONE', ?, ?)
                        """,
                        (ev_id, date_str, f"★ 消化 {fname[:10]}", title, notes, json.dumps([saved_name], ensure_ascii=False), now, now),
                    )
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "event_id": ev_id, "saved_file": saved_name})
                    return

                if path.startswith("/api/os/events/") and path.endswith("/delegate"):
                    ev_id = path.split("/")[-2]
                    ev = conn.execute("SELECT * FROM calendar_events WHERE id=?", (ev_id,)).fetchone()
                    if not ev:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Event not found"})
                        return
                    pref_engine = str(data.get("preferred_engine") or "AUTO")
                    sid = ev["session_id"] or f"os-{uuid.uuid4().hex[:10]}"
                    prompt = f"【来自日历事项 {ev['date']} · {ev['cat']}】\n任务：{ev['title']}\n补充材料与备注：{ev['notes'] or '无'}\n请直接输出高质量可交付成果（结构化 Markdown），并在最后给出一段 100 字以内可供沉淀入长期记忆的核心结论。"
                    upsert_session(conn, session_id=sid, node="", title_override=ev["title"][:40], run_state="RUNNING", last_user_input=ev["title"])
                    conn.execute("INSERT INTO session_turns(session_id, role, content, created_at) VALUES(?, 'user', ?, ?)", (sid, prompt, now))
                    job_info = enqueue_staff_job(conn, session_id=sid, prompt=prompt, preferred_engine=pref_engine, event_id=ev_id)
                    conn.execute("UPDATE calendar_events SET session_id=?, approval_state='RUNNING', updated_at=? WHERE id=?", (sid, now, ev_id))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "job": job_info})
                    return

                if path == "/api/os/sessions":
                    title = (data.get("title") or "新重度协同会话").strip()
                    pref = (data.get("preferred_engine") or "AUTO").strip()
                    sid = f"os-{uuid.uuid4().hex[:10]}"
                    node, engine = select_best_worker(conn, preferred_engine=pref)
                    acct = ""
                    if node:
                        row = conn.execute("SELECT account FROM nodes WHERE node=?", (node,)).fetchone()
                        acct = row["account"] if row else ""
                    upsert_session(conn, session_id=sid, node=node or "auto-queue", account=acct, model_name=engine or pref, title_override=title, run_state="IDLE")
                    welcome = f"✦ 均衡调度器已就绪：{f'当前首选 {node} ({engine})' if node else '等待任意在线电脑 Worker 接入'}。像在本地桌面端一样直接发指令，429 限额时将自动无感切机。"
                    conn.execute("INSERT INTO session_turns(session_id, role, node, engine, content, created_at) VALUES(?, 'system', ?, ?, ?, ?)", (sid, node, engine, welcome, now))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "node": node, "engine": engine})
                    return

                if path.startswith("/api/os/sessions/") and path.endswith("/messages"):
                    sid = path.split("/")[-2]
                    prompt = (data.get("prompt") or "").strip()
                    pref = (data.get("preferred_engine") or "AUTO").strip()
                    if not prompt:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "prompt required"})
                        return
                    srow = conn.execute("SELECT * FROM sessions WHERE session_id=?", (sid,)).fetchone()
                    if not srow:
                        upsert_session(conn, session_id=sid, node="auto-queue", title_override=prompt[:40], run_state="RUNNING", last_user_input=prompt)
                    elif srow["title"].startswith("新重度协同会话"):
                        conn.execute("UPDATE sessions SET title=? WHERE session_id=?", (prompt[:40], sid))
                    conn.execute("INSERT INTO session_turns(session_id, role, content, created_at) VALUES(?, 'user', ?, ?)", (sid, prompt, now))
                    job_info = enqueue_staff_job(conn, session_id=sid, prompt=prompt, preferred_engine=pref, workspace_path=(srow["workspace_path"] if srow else ""))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "job": job_info})
                    return

                if path == "/api/os/approve":
                    title = (data.get("title") or "已批准交付文档").strip()
                    summary = (data.get("summary") or "").strip()
                    category = (data.get("category") or "approved_file").strip()
                    ev_id = (data.get("event_id") or "").strip()
                    turn_id = data.get("turn_id")
                    add_graph = bool(data.get("add_to_graph", True))

                    mid = slugify(f"approved-{title[:32]}-{uuid.uuid4().hex[:4]}")
                    conn.execute(
                        "INSERT INTO memories(memory_id, category, scope, title, content, tags_json, importance, source_node, source_account, created_at, updated_at) VALUES(?, ?, 'global', ?, ?, ?, 9, 'Jarvis-Dou-OS', 'approved', ?, ?)",
                        (mid, category, title[:200], (summary or title)[:4000], json.dumps(["已批准沉淀", "四机共享"], ensure_ascii=False), now, now),
                    )
                    if ev_id:
                        conn.execute("UPDATE calendar_events SET approval_state='APPROVED', done=1, updated_at=? WHERE id=?", (now, ev_id))
                    if turn_id:
                        conn.execute("UPDATE session_turns SET artifact_approved=1 WHERE id=?", (int(turn_id),))
                    if add_graph:
                        g_cnt = conn.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
                        import math
                        ang = g_cnt * 1.25
                        gx = max(85, min(675, int(380 + math.cos(ang) * 225)))
                        gy = max(55, min(305, int(180 + math.sin(ang) * 115)))
                        gid = f"asset-{uuid.uuid4().hex[:6]}"
                        conn.execute(
                            "INSERT OR IGNORE INTO graph_nodes(id, label, node_type, info, links_json, jump_session, x, y, created_at) VALUES(?, ?, '批准资产', ?, ?, ?, ?, ?, ?)",
                            (gid, title[:13], summary[:500], json.dumps(["经人工批准沉淀", "已同步四机全 Agent"], ensure_ascii=False), str(data.get("session_id") or ""), gx, gy, now),
                        )
                        conn.execute("INSERT OR IGNORE INTO graph_edges(src, dst, relation) VALUES('opc-core', ?, 'approved')", (gid,))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "memory_id": mid})
                    return

                if path == "/api/os/memories":
                    is_err, res = execute_tool("save_memory", data, "Jarvis-Dou-OS", "manual")
                    self._send_json(HTTPStatus.BAD_REQUEST if is_err else HTTPStatus.OK, res)
                    return

                if path == "/api/os/reset-cooldowns":
                    conn.execute("UPDATE node_engines SET status='online', cooldown_until='', quota_pct=100, last_error='', updated_at=?", (now,))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown OS endpoint"})
            finally:
                conn.close()

    # ---------------- Legacy/Hook Handlers ----------------

    def _handle_hook_session_brief(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        node = (payload.get("node") or "").strip()
        account = (payload.get("account") or "").strip()
        workspace_path = norm_path(payload.get("workspace_path") or "")
        git_remote = (payload.get("git_remote") or "").strip()
        git_branch = (payload.get("git_branch") or "").strip()
        session_id = (payload.get("conversation_id") or "").strip()
        model_name = (payload.get("model_name") or "").strip()

        with DB_LOCK:
            conn = get_conn()
            try:
                if node:
                    touch_node(conn, node=node, account=account, ssh_alias=payload.get("ssh_alias", node), os_info=payload.get("os_info", ""), status="online", workspace=workspace_path)
                matched_row = find_project_by_workspace(conn, node, workspace_path, git_remote)
                matched_pid = matched_row["project_id"] if matched_row else ""
                if session_id and node:
                    upsert_session(conn, session_id=session_id, node=node, account=account, workspace_path=workspace_path, project_id=matched_pid, model_name=model_name, run_state="IDLE", git_branch=git_branch)
                takeovers = [row_to_project(r) for r in conn.execute("SELECT * FROM projects WHERE status='needs_takeover' ORDER BY updated_at DESC LIMIT 6").fetchall()]
                mem_md, mem_ver = render_shared_memories_md(conn)
                conn.commit()
                lines = []
                if takeovers:
                    lines.append("【跨机待接管告警 NEEDS_TAKEOVER】")
                    for p in takeovers:
                        lines.append(f"- `{p['project_id']}` (原节点 {p['owner_node']}): {p.get('takeover_reason') or '异常中断'} | 下一步: {p.get('next_steps') or '-'}")
                if matched_row:
                    mp = row_to_project(matched_row)
                    lines.append(f"【当前工作区项目 `{mp['project_id']}`】阶段={mp.get('milestone') or '-'} | 下一步={mp.get('next_steps') or '-'}")
                return {"ok": True, "brief_text": "\n".join(lines), "memories_version": mem_ver, "memories_md": mem_md if payload.get("include_memories_md") else ""}
            finally:
                conn.close()

    def _handle_hook_session_event(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        node = (payload.get("node") or "").strip()
        account = (payload.get("account") or "").strip()
        sid = (payload.get("conversation_id") or "").strip()
        wp = norm_path(payload.get("workspace_path") or "")
        with DB_LOCK:
            conn = get_conn()
            try:
                if node:
                    touch_node(conn, node=node, account=account, status="online", workspace=wp)
                matched = find_project_by_workspace(conn, node, wp, payload.get("git_remote", ""))
                pid = matched["project_id"] if matched else ""
                if sid and node:
                    upsert_session(conn, session_id=sid, node=node, account=account, workspace_path=wp, project_id=pid, model_name=payload.get("model_name", ""), run_state=payload.get("run_state", "RUNNING"), last_user_input=payload.get("last_user_input", ""))
                conn.commit()
                return {"ok": True}
            finally:
                conn.close()

    def _handle_hook_auto_checkpoint(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        node = (payload.get("node") or "unknown").strip()
        account = (payload.get("account") or "").strip()
        sid = (payload.get("conversation_id") or "").strip()
        wp = norm_path(payload.get("workspace_path") or "")
        is_int = bool(payload.get("is_interrupted", False))
        term = str(payload.get("termination_reason") or "")
        err_t = str(payload.get("error") or "")
        now = utc_now()
        with DB_LOCK:
            conn = get_conn()
            try:
                touch_node(conn, node=node, account=account, status="quota_limited" if is_int else "online", workspace=wp)
                matched = find_project_by_workspace(conn, node, wp, payload.get("git_remote", ""))
                pid = matched["project_id"] if matched else ""
                if sid:
                    upsert_session(conn, session_id=sid, node=node, account=account, workspace_path=wp, project_id=pid, model_name=payload.get("model_name", ""), run_state="QUOTA_LIMIT" if is_int else "IDLE", last_user_input=payload.get("last_user_input", ""), last_error=f"{term}: {err_t}" if is_int else "", git_branch=payload.get("git_branch", ""), dirty_count=len(payload.get("dirty_files") or []), transcript_tail=payload.get("transcript_tail", ""))
                if matched and is_int:
                    conn.execute("UPDATE projects SET status='needs_takeover', owner_node=?, owner_account=?, takeover_reason=?, dirty_files=?, updated_at=? WHERE project_id=?", (node, account, f"{term}: {err_t[:250]}", json.dumps(payload.get("dirty_files") or [], ensure_ascii=False), now, pid))
                    log_event(conn, pid, "quota_handoff", node, account, f"AUTO-HANDOFF ({node}): {term}", err_t[:400])
                conn.commit()
                return {"ok": True}
            finally:
                conn.close()

    def _handle_mcp(self, body: Any) -> None:
        default_node = self.headers.get("X-AGY-Node", "").strip()
        default_account = self.headers.get("X-AGY-Account", "").strip()
        session_id = self.headers.get("Mcp-Session-Id", "").strip()

        def process_one(msg: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                return ({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}, None)
            method = msg.get("method", "")
            req_id = msg.get("id", None)
            params = msg.get("params") or {}
            if method == "initialize":
                req_ver = params.get("protocolVersion", "2025-03-26")
                neg = req_ver if req_ver in SUPPORTED_MCP_VERSIONS else "2025-03-26"
                new_sid = uuid.uuid4().hex
                with SESSIONS_LOCK:
                    SESSIONS_MCP[new_sid] = neg
                return ({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": neg, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": "jarvis-dou-os", "version": VERSION}, "instructions": "Jarvis-Dou OS shared multi-computer project, session, and long-term memory hub."}}, new_sid)
            if method in ("notifications/initialized", "notifications/cancelled") or "id" not in msg:
                return (None, None)
            if method == "ping":
                return ({"jsonrpc": "2.0", "id": req_id, "result": {}}, None)
            if method == "tools/list":
                return ({"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}, None)
            if method == "tools/call":
                try:
                    is_err, res = execute_tool(params.get("name", ""), params.get("arguments") or {}, default_node, default_account)
                    return ({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": is_err}}, None)
                except Exception as exc:
                    return ({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": f"Tool error: {exc}"}], "isError": True}}, None)
            return ({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}, None)

        if isinstance(body, list):
            resps, new_sid = [], None
            for item in body:
                r, s = process_one(item)
                if s:
                    new_sid = s
                if r is not None:
                    resps.append(r)
            extra = {"Mcp-Session-Id": new_sid or session_id} if (new_sid or session_id) else {}
            self._send_empty(HTTPStatus.ACCEPTED, extra) if not resps else self._send_json(HTTPStatus.OK, resps, extra)
            return

        r, new_sid = process_one(body)
        extra = {"Mcp-Session-Id": new_sid or session_id} if (new_sid or session_id) else {}
        self._send_empty(HTTPStatus.ACCEPTED, extra) if r is None else self._send_json(HTTPStatus.OK, r, extra)


def main() -> None:
    global AUTH_TOKEN
    AUTH_TOKEN = load_token()
    init_db()
    server = ThreadingHTTPServer((BIND_HOST, BIND_PORT), JarvisOSHandler)
    sys.stderr.write(f"[{utc_now()}] Jarvis-Dou OS v{VERSION} listening on http://{BIND_HOST}:{BIND_PORT} (db={DB_PATH})\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
