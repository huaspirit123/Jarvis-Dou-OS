#!/usr/bin/env python3
"""
Jarvis-Dou OS v0.2.0 — Multi-Computer AI Staff & Personal Work OS Hub.
- Personal Calendar OS + Smart CN Schedule NLP + Drag Reschedule + Real PDF/DOCX/XLSX/PPTX Extraction + 5s Undo
- Unified Multi-Machine CLI Session Console with Real-Time SSE Streaming, Workspace Selection, Abort, Retry & Multi-Node Arena
- Interactive OPC Knowledge & Relationship Star Graph (Full CRUD + Auto Cross-Linking)
- Multi-Agent Shared Long-Term Memory Vault with Context Budget Meter & Real 4-Node Sync Receipts
- Public HTTPS Web Auth (Signed HttpOnly Cookie + Brute-Force Protection) + 100% Backwards-Compatible MCP (/mcp)
- Pure Python 3.9+ standard library (zero external pip dependencies)
"""

import base64
import hashlib
import hmac
import json
import math
import os
import queue
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, unquote, urlparse


VERSION = "0.2.0"
BIND_HOST = os.environ.get("JVD_OS_HOST", os.environ.get("AGY_HUB_HOST", "127.0.0.1"))
BIND_PORT = int(os.environ.get("JVD_OS_PORT", os.environ.get("AGY_HUB_PORT", "8765")))
DB_PATH = os.environ.get("JVD_OS_DB", os.environ.get("AGY_HUB_DB", "./data/hub.db"))
TOKEN_FILE = os.environ.get("JVD_OS_TOKEN_FILE", os.environ.get("AGY_HUB_TOKEN_FILE", ""))
WEB_PASS_FILE = os.environ.get("JVD_OS_WEB_PASS_FILE", "")
GIT_ROOT = os.environ.get("JVD_OS_GIT_ROOT", os.environ.get("AGY_HUB_GIT_ROOT", "/srv/agy-git"))
UPLOAD_DIR = os.environ.get("JVD_OS_UPLOAD_DIR", os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "uploads"))
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
REQUIRE_WEB_AUTH = os.environ.get("JVD_OS_REQUIRE_WEB_AUTH", "0") == "1"
MEMORY_MAX_BYTES = int(os.environ.get("JVD_OS_MEMORY_MAX_BYTES", "16000"))

SUPPORTED_MCP_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DB_LOCK = threading.RLock()
SESSIONS_MCP: Dict[str, str] = {}
SESSIONS_LOCK = threading.Lock()
AUTH_TOKEN = ""
WEB_PASS = ""
COOKIE_NAME = "jvd_session"

# Rate-limiting for web login
LOGIN_FAILS: Dict[str, List[float]] = {}
LOGIN_LOCK = threading.Lock()

# Real-time SSE state revision & client broker
STATE_REV = 1
SSE_CLIENTS: Set[queue.Queue] = set()
SSE_LOCK = threading.Lock()


def bump_state(kind: str = "update", extra: Optional[Dict[str, Any]] = None) -> int:
    global STATE_REV
    with SSE_LOCK:
        STATE_REV += 1
        rev = STATE_REV
    payload: Dict[str, Any] = {"rev": rev, "kind": kind}
    if extra:
        payload.update(extra)
    broadcast_sse("state_changed", payload)
    return rev


def broadcast_sse(event_name: str, data: Dict[str, Any]) -> None:
    msg = (event_name, json.dumps(data, ensure_ascii=False))
    with SSE_LOCK:
        clients = list(SSE_CLIENTS)
    for q in clients:
        try:
            q.put_nowait(msg)
        except queue.Full:
            try:
                q.get_nowait()
                q.put_nowait(msg)
            except Exception:
                pass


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


def local_now_dt() -> datetime:
    tz_offset = int(os.environ.get("JVD_OS_TZ_OFFSET", "8"))
    return datetime.now(timezone.utc) + timedelta(hours=tz_offset)


def local_today_str() -> str:
    return local_now_dt().strftime("%Y-%m-%d")


def load_token() -> str:
    env_tok = os.environ.get("JVD_OS_TOKEN", os.environ.get("AGY_HUB_TOKEN", "")).strip()
    if env_tok:
        return env_tok
    if TOKEN_FILE and os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    fallback_path = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), ".hub_token")
    os.makedirs(os.path.dirname(fallback_path), exist_ok=True)
    if os.path.exists(fallback_path):
        return open(fallback_path, "r", encoding="utf-8").read().strip()
    tok = secrets.token_hex(32)
    with open(fallback_path, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    try:
        os.chmod(fallback_path, 0o600)
    except OSError:
        pass
    sys.stderr.write(f"[Jarvis-Dou OS] Generated local auth token at {fallback_path}\n")
    return tok


def load_web_pass() -> str:
    env_p = os.environ.get("JVD_OS_WEB_PASS", "").strip()
    if env_p:
        return env_p
    if WEB_PASS_FILE and os.path.exists(WEB_PASS_FILE):
        with open(WEB_PASS_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    return ""


def make_session_cookie_value(ttl_sec: int = 30 * 86400) -> str:
    exp = int(time.time()) + ttl_sec
    sig = hmac.new(AUTH_TOKEN.encode("utf-8"), f"jvd-cookie:{exp}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_session_cookie_value(val: str) -> bool:
    if not val or "." not in val:
        return False
    parts = val.split(".", 1)
    try:
        exp = int(parts[0])
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    expected = hmac.new(AUTH_TOKEN.encode("utf-8"), f"jvd-cookie:{exp}".encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(parts[1], expected)


def parse_cookies(cookie_hdr: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for seg in (cookie_hdr or "").split(";"):
        if "=" in seg:
            k, v = seg.split("=", 1)
            out[k.strip()] = v.strip()
    return out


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


def seconds_since(iso_ts: str) -> int:
    if not iso_ts:
        return 0
    try:
        dt = datetime.strptime(iso_ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    except Exception:
        return 0


def parse_iso(iso_ts: str) -> Optional[datetime]:
    if not iso_ts:
        return None
    try:
        return datetime.strptime(iso_ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return None


# ======================== Smart CN Schedule Parser & Document Extractor ========================

_CN_NUM = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_CN_DOW = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def _cn_to_int(s: str) -> Optional[int]:
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    if s.startswith("十") and len(s) == 2 and s[1] in _CN_NUM:
        return 10 + _CN_NUM[s[1]]
    if s.endswith("十") and len(s) == 2 and s[0] in _CN_NUM:
        return _CN_NUM[s[0]] * 10
    if len(s) == 3 and s[1] == "十" and s[0] in _CN_NUM and s[2] in _CN_NUM:
        return _CN_NUM[s[0]] * 10 + _CN_NUM[s[2]]
    return None


def parse_cn_schedule(raw_title: str, fallback_date: str) -> Dict[str, Any]:
    """Extract structured date, time_slot, category, importance, location, people, and clean short title."""
    txt = (raw_title or "").strip()
    today_dt = datetime.strptime(local_today_str(), "%Y-%m-%d")
    date_str = fallback_date or local_today_str()
    clean = txt

    # 1. Explicit date: YYYY-MM-DD / YYYY年M月D日 / M月D日
    m_ymd = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})[日号]?", txt)
    m_md = re.search(r"(\d{1,2})月(\d{1,2})[日号]", txt) if not m_ymd else None
    if m_ymd:
        try:
            d = datetime(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
            date_str = d.strftime("%Y-%m-%d")
            clean = clean.replace(m_ymd.group(0), " ")
        except ValueError:
            pass
    elif m_md:
        try:
            mo, da = int(m_md.group(1)), int(m_md.group(2))
            yr = today_dt.year
            d = datetime(yr, mo, da)
            if (today_dt - d).days > 180:
                d = datetime(yr + 1, mo, da)
            date_str = d.strftime("%Y-%m-%d")
            clean = clean.replace(m_md.group(0), " ")
        except ValueError:
            pass
    elif "大后天" in txt:
        date_str = (today_dt + timedelta(days=3)).strftime("%Y-%m-%d")
    elif "后天" in txt:
        date_str = (today_dt + timedelta(days=2)).strftime("%Y-%m-%d")
    elif "明天" in txt or "明日" in txt or "明早" in txt:
        date_str = (today_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    elif "今天" in txt or "今日" in txt or "今晚" in txt:
        date_str = today_dt.strftime("%Y-%m-%d")
    else:
        m_wk = re.search(r"(下周|本周|这周|周|星期)([一二三四五六日天])", txt)
        if m_wk:
            prefix, dch = m_wk.group(1), m_wk.group(2)
            target_dow = _CN_DOW[dch]
            cur_dow = today_dt.weekday()
            if prefix == "下周":
                delta = (7 - cur_dow) + target_dow
            else:
                delta = target_dow - cur_dow
                if prefix in ("周", "星期") and delta < 0:
                    delta += 7
            date_str = (today_dt + timedelta(days=delta)).strftime("%Y-%m-%d")
            clean = clean.replace(m_wk.group(0), " ")

    # 2. Time slot extraction
    time_slot = ""
    m_hm = re.search(r"(上午|早上|清晨|中午|下午|傍晚|晚上|今晚|明早)?\s*(\d{1,2})[:：](\d{2})", txt)
    m_cn_t = re.search(r"(上午|早上|清晨|中午|下午|傍晚|晚上|今晚|明早)?\s*(\d{1,2}|[一二三四五六七八九十两]{1,3})[点時时](半|(\d{1,2})分?)?", txt) if not m_hm else None
    if m_hm:
        period = m_hm.group(1) or ""
        hh, mm = int(m_hm.group(2)), int(m_hm.group(3))
        if period in ("下午", "傍晚", "晚上", "今晚") and hh < 12:
            hh += 12
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            time_slot = f"{hh:02d}:{mm:02d}"
            clean = clean.replace(m_hm.group(0), " ")
    elif m_cn_t:
        period = m_cn_t.group(1) or ""
        hh = _cn_to_int(m_cn_t.group(2))
        if hh is not None:
            mm = 30 if m_cn_t.group(3) == "半" else (int(m_cn_t.group(4)) if m_cn_t.group(4) else 0)
            if period in ("下午", "傍晚", "晚上", "今晚") and hh < 12:
                hh += 12
            elif period == "中午" and hh < 11:
                hh += 12
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                time_slot = f"{hh:02d}:{mm:02d}"
                clean = clean.replace(m_cn_t.group(0), " ")
    else:
        for p in ("上午", "早上", "中午", "下午", "傍晚", "晚上", "今晚", "明早"):
            if p in txt:
                time_slot = "早上" if p == "明早" else ("晚上" if p == "今晚" else p)
                break

    # 3. Category & Importance
    cat = (
        "学习" if any(k in txt for k in ("学习", "研报", "读书", "论文", "课程", "调研"))
        else ("生活" if any(k in txt for k in ("生活", "体检", "家", "通讯录", "买菜", "运动", "医院")) else "工作")
    )
    important = 1 if any(k in txt for k in ("重要", "紧急", "评审", "上线", "截止", "DDL", "会议", "合同", "接待", "领导", "汇报")) else 0

    # 4. Clean short title (strip noisy leading date/time/priority prefixes)
    clean = re.sub(r"(大后天|后天|明天|明日|明早|今天|今日|今晚|上午|早上|中午|下午|傍晚|晚上)", " ", clean)
    clean = re.sub(r"^(重要|紧急|工作|学习|生活|待办|事项)\s*[:：\-—，,\s]+", "", clean.strip())
    clean = re.sub(r"^[，,、。:：\s要]+", "", clean).strip()
    clean_short = (clean or txt)[:16]
    short_title = ("★ " + clean_short) if important else clean_short

    # 5. Lightweight location & people extraction
    location = ""
    m_loc = re.search(r"(?:到|去|在)([\u4e00-\u9fffA-Za-z0-9]{2,14}(?:平台|中心|大厦|公司|局|站|院|厅|室|园|机场|酒店|会议室))", txt)
    if m_loc:
        location = m_loc.group(1)

    people: List[str] = []
    for m_p in re.finditer(r"(?:接待|拜访|约见|联系|找|给|与|跟)([\u4e00-\u9fff]{2,8}(?:总|科|处|局|经理|老师|博士|主任|领导))", txt):
        cand = m_p.group(1)
        if cand not in people:
            people.append(cand)

    return {
        "date": date_str,
        "time_slot": time_slot,
        "cat": cat,
        "important": important,
        "short_title": short_title,
        "location": location,
        "people": people[:5],
    }


def extract_document_text(file_path: str, filename: str, raw_bytes: bytes) -> str:
    """Extract clean readable text from TXT/MD/CSV/VCF/PDF/DOCX/XLSX/PPTX using stdlib + optional pdftotext."""
    ext = os.path.splitext(filename.lower())[1]

    # 1. Plain text / code / markup formats
    if ext in (".txt", ".md", ".csv", ".vcf", ".json", ".yaml", ".yml", ".py", ".js", ".ts", ".html", ".css", ".sql", ".log", ".ini", ".xml", ".sh", ".ps1"):
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return raw_bytes.decode(enc)[:16000]
            except UnicodeDecodeError:
                continue
        return raw_bytes.decode("utf-8", errors="replace")[:16000]

    # 2. PDF via system pdftotext (poppler-utils) or optional pypdf
    if ext == ".pdf":
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            try:
                p = subprocess.run([pdftotext, "-layout", file_path, "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
                if p.returncode == 0:
                    txt = p.stdout.decode("utf-8", errors="replace").strip()
                    if txt:
                        return txt[:16000]
            except Exception:
                pass
        try:
            import pypdf  # type: ignore
            reader = pypdf.PdfReader(file_path)
            pages = [(pg.extract_text() or "") for pg in reader.pages[:30]]
            txt = "\n\n".join(pages).strip()
            if txt:
                return txt[:16000]
        except Exception:
            pass
        return ""

    # 3. DOCX via pure stdlib zipfile + XML
    if ext == ".docx":
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                xml_data = zf.read("word/document.xml")
            root = ET.fromstring(xml_data)
            paras: List[str] = []
            for p_el in root.iter():
                if p_el.tag.endswith("}p"):
                    texts = [t.text for t in p_el.iter() if t.tag.endswith("}t") and t.text]
                    if texts:
                        paras.append("".join(texts))
            return "\n".join(paras)[:16000]
        except Exception:
            return ""

    # 4. XLSX via pure stdlib zipfile + XML
    if ext == ".xlsx":
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                shared: List[str] = []
                if "xl/sharedStrings.xml" in zf.namelist():
                    sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                    for si in sroot.iter():
                        if si.tag.endswith("}si"):
                            shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
                lines: List[str] = []
                sheets = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
                for sname in sheets[:5]:
                    lines.append(f"--- {os.path.basename(sname)} ---")
                    root = ET.fromstring(zf.read(sname))
                    for row in root.iter():
                        if row.tag.endswith("}row"):
                            vals = []
                            for c in row:
                                if not c.tag.endswith("}c"):
                                    continue
                                ctype = c.attrib.get("t", "")
                                v_el = next((ch for ch in c if ch.tag.endswith("}v")), None)
                                if v_el is not None and v_el.text is not None:
                                    if ctype == "s" and v_el.text.isdigit() and int(v_el.text) < len(shared):
                                        vals.append(shared[int(v_el.text)])
                                    else:
                                        vals.append(v_el.text)
                            if vals:
                                lines.append(" | ".join(vals))
                return "\n".join(lines)[:16000]
        except Exception:
            return ""

    # 5. PPTX via pure stdlib zipfile + XML
    if ext == ".pptx":
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                slides = sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
                parts: List[str] = []
                for idx, sname in enumerate(slides[:40], 1):
                    root = ET.fromstring(zf.read(sname))
                    texts = [t.text.strip() for t in root.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
                    if texts:
                        parts.append(f"[第 {idx} 页] " + " ".join(texts))
                return "\n".join(parts)[:16000]
        except Exception:
            return ""

    # Fallback: UTF-8 non-binary files
    if len(raw_bytes) < 200000 and b"\x00" not in raw_bytes[:2048]:
        return raw_bytes.decode("utf-8", errors="replace")[:8000]
    return ""


# ======================== Database Initialization & Lossless Migration ========================

def get_conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    return conn


def ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl: str) -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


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
            # v0.2 lossless schema upgrades
            ensure_column(conn, "calendar_events", "time_slot", "TEXT DEFAULT ''")
            ensure_column(conn, "calendar_events", "location", "TEXT DEFAULT ''")
            ensure_column(conn, "calendar_events", "people_json", "TEXT DEFAULT '[]'")
            ensure_column(conn, "calendar_events", "deleted_at", "TEXT DEFAULT ''")

            ensure_column(conn, "sessions", "source_kind", "TEXT DEFAULT 'staff'")
            ensure_column(conn, "sessions", "pinned", "INTEGER NOT NULL DEFAULT 0")
            ensure_column(conn, "sessions", "archived", "INTEGER NOT NULL DEFAULT 0")
            ensure_column(conn, "sessions", "deleted_at", "TEXT DEFAULT ''")
            ensure_column(conn, "sessions", "preferred_node", "TEXT DEFAULT ''")

            ensure_column(conn, "jobs", "target_node", "TEXT DEFAULT ''")
            ensure_column(conn, "jobs", "partial_text", "TEXT DEFAULT ''")
            ensure_column(conn, "jobs", "attachments_json", "TEXT DEFAULT '[]'")
            ensure_column(conn, "jobs", "started_at", "TEXT DEFAULT ''")
            ensure_column(conn, "jobs", "arena_group", "TEXT DEFAULT ''")

            ensure_column(conn, "nodes", "memories_version", "TEXT DEFAULT ''")
            ensure_column(conn, "nodes", "memories_synced_at", "TEXT DEFAULT ''")
            ensure_column(conn, "nodes", "synced_agents_json", "TEXT DEFAULT '[]'")
            ensure_column(conn, "nodes", "worker_version", "TEXT DEFAULT ''")

            ensure_column(conn, "node_engines", "quota_detail_json", "TEXT DEFAULT '{}'")

            ensure_column(conn, "memories", "pinned", "INTEGER NOT NULL DEFAULT 0")
            ensure_column(conn, "memories", "deleted_at", "TEXT DEFAULT ''")

            # Classify legacy hook sessions accurately
            conn.execute(
                "UPDATE sessions SET source_kind='hook' WHERE session_id NOT LIKE 'os-%' AND NOT EXISTS (SELECT 1 FROM session_turns t WHERE t.session_id = sessions.session_id)"
            )

            seed_initial_os_data(conn)
            conn.commit()
        finally:
            conn.close()


def seed_initial_os_data(conn: sqlite3.Connection) -> None:
    now = utc_now()
    today = local_today_str()
    g_cnt = conn.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
    if g_cnt == 0:
        initial_nodes = [
            ("opc-core", "Jarvis-Dou OS 中枢", "中枢", "个人工作 OS 核心中枢：统筹日历日程、多机 AI 幕僚军团与批准沉淀记忆。", ["多机 CLI 均衡调度", "批准即沉淀长期记忆"], "", 420, 260),
            ("opc-fleet", "多机 AI 幕僚军团", "AI会话", "由互联的多台电脑 CLI 组成，按额度与活跃度均匀接单，429 自动熔断切流。", ["Antigravity / Codex / Claude / API / Ollama"], "", 620, 170),
        ]
        for nid, label, ntype, info, links, js, x, y in initial_nodes:
            conn.execute(
                "INSERT OR IGNORE INTO graph_nodes(id, label, node_type, info, links_json, jump_session, x, y, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (nid, label, ntype, info, json.dumps(links, ensure_ascii=False), js, x, y, now),
            )
        conn.execute("INSERT OR IGNORE INTO graph_edges(src, dst, relation) VALUES('opc-core', 'opc-fleet', 'dispatches')")

        projs = conn.execute("SELECT project_id, name, summary, milestone FROM projects WHERE status != 'archived'").fetchall()
        coords = [(210, 145), (200, 360), (635, 360), (290, 250)]
        for i, p in enumerate(projs[:4]):
            gid = f"proj-{p['project_id']}"
            x, y = coords[i % len(coords)]
            conn.execute(
                "INSERT OR IGNORE INTO graph_nodes(id, label, node_type, info, links_json, jump_session, x, y, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (gid, p["name"][:18], "项目", p["summary"] or p["milestone"] or p["name"], json.dumps([f"项目 ID: {p['project_id']}"], ensure_ascii=False), "", x, y, now),
            )
            conn.execute("INSERT OR IGNORE INTO graph_edges(src, dst, relation) VALUES('opc-core', ?, 'owns')", (gid,))

    ev_cnt = conn.execute("SELECT COUNT(*) FROM calendar_events WHERE COALESCE(deleted_at,'')=''").fetchone()[0]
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
                "★ Jarvis-Dou OS v0.2",
                "体验 Jarvis-Dou OS v0.2：大日历编辑拖拽、流式多机 AI 幕僚与力导向星图",
                "点击「✦ 交给 AI 幕僚」即可选定目标电脑、代码仓库或并行会诊，产出后批准即写入全网共享记忆。",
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
    memories_version: str = "", synced_agents: Optional[List[str]] = None, worker_version: str = "",
) -> None:
    if not node:
        return
    now = utc_now()
    agents_json = json.dumps(synced_agents, ensure_ascii=False) if synced_agents is not None else ""
    if conn.execute("SELECT node FROM nodes WHERE node=?", (node,)).fetchone():
        conn.execute(
            """
            UPDATE nodes
            SET ssh_alias = CASE WHEN ? != '' THEN ? ELSE ssh_alias END,
                account = CASE WHEN ? != '' THEN ? ELSE account END,
                os_info = CASE WHEN ? != '' THEN ? ELSE os_info END,
                last_seen_at = ?,
                last_status = CASE WHEN ? != '' THEN ? ELSE last_status END,
                last_workspace = CASE WHEN ? != '' THEN ? ELSE last_workspace END,
                memories_version = CASE WHEN ? != '' THEN ? ELSE memories_version END,
                memories_synced_at = CASE WHEN ? != '' THEN ? ELSE memories_synced_at END,
                synced_agents_json = CASE WHEN ? != '' THEN ? ELSE synced_agents_json END,
                worker_version = CASE WHEN ? != '' THEN ? ELSE worker_version END
            WHERE node = ?
            """,
            (
                ssh_alias, ssh_alias, account, account, os_info, os_info, now,
                status, status, workspace, workspace,
                memories_version, memories_version,
                memories_version, now if memories_version else "",
                agents_json, agents_json,
                worker_version, worker_version,
                node,
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO nodes(
                node, ssh_alias, account, os_info, last_seen_at, last_status, last_workspace,
                memories_version, memories_synced_at, synced_agents_json, worker_version
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                node, ssh_alias or node, account, os_info, now, status or "online", workspace,
                memories_version, now if memories_version else "", agents_json or "[]", worker_version,
            ),
        )


def upsert_session(
    conn: sqlite3.Connection, session_id: str, node: str, account: str = "",
    workspace_path: str = "", project_id: str = "", model_name: str = "",
    run_state: str = "IDLE", last_user_input: str = "", last_error: str = "",
    git_branch: str = "", dirty_count: int = 0, transcript_tail: str = "",
    title_override: str = "", source_kind: str = "", preferred_node: str = "",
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

    existing = conn.execute("SELECT session_id, title, source_kind FROM sessions WHERE session_id=?", (session_id,)).fetchone()
    if existing:
        # Don't overwrite clean staff session titles with raw system prompt wrappers
        new_title = title_override.strip() if title_override else (
            title if (last_user_input and (not existing["title"] or existing["title"].startswith("新重度协同会话") or existing["title"].startswith("会话 "))) else ""
        )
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
                source_kind = CASE WHEN ? != '' THEN ? ELSE source_kind END,
                preferred_node = CASE WHEN ? != '' THEN ? ELSE preferred_node END,
                updated_at = ?
            WHERE session_id = ?
            """,
            (
                node, node, account, account,
                new_title, new_title,
                norm_path(workspace_path), norm_path(workspace_path),
                project_id, project_id, model_name, model_name, run_state,
                last_user_input[:500], last_user_input[:500], last_error[:400],
                git_branch, git_branch, int(dirty_count),
                transcript_tail[:2500], transcript_tail[:2500],
                source_kind, source_kind,
                preferred_node, preferred_node,
                now, session_id,
            ),
        )
    else:
        sk = source_kind or ("staff" if session_id.startswith("os-") else "hook")
        conn.execute(
            """
            INSERT INTO sessions(
                session_id, node, account, title, workspace_path, project_id, model_name,
                run_state, last_user_input, last_error, git_branch, dirty_count, transcript_tail,
                source_kind, preferred_node, started_at, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                session_id, node or "auto-queue", account, title, norm_path(workspace_path), project_id, model_name,
                run_state, last_user_input[:500], last_error[:400], git_branch, int(dirty_count),
                transcript_tail[:2500], sk, preferred_node, now, now,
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
    target_node: str = "",
) -> Tuple[str, str]:
    excluded = set(excluded_nodes or [])
    now_dt = datetime.now(timezone.utc)
    pref = (preferred_engine or "AUTO").strip().lower()
    tnode = (target_node or "").strip()

    node_rows = {r["node"]: dict(r) for r in conn.execute("SELECT * FROM nodes").fetchall()}
    eng_rows = [dict(r) for r in conn.execute("SELECT * FROM node_engines").fetchall()]

    candidates = []
    for er in eng_rows:
        nd = er["node"]
        if tnode and nd != tnode:
            continue
        if nd in excluded:
            continue
        ninfo = node_rows.get(nd)
        if not ninfo:
            continue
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
        return select_best_worker(conn, "AUTO", list(excluded), prefer_different_account_from, target_node=tnode)

    if not candidates and tnode:
        # Target node offline or busy; fall back to fleet unless strictly impossible
        return select_best_worker(conn, preferred_engine, list(excluded), prefer_different_account_from, target_node="")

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
    target_node: str = "",
    excluded_nodes: Optional[List[str]] = None,
    attachments: Optional[List[str]] = None,
    arena_group: str = "",
) -> Dict[str, Any]:
    now = utc_now()
    node, engine = select_best_worker(
        conn, preferred_engine=preferred_engine, excluded_nodes=excluded_nodes, target_node=target_node
    )
    jid = f"job-{uuid.uuid4().hex[:10]}"
    conn.execute(
        """
        INSERT INTO jobs(
            job_id, session_id, event_id, prompt, workspace_path, preferred_engine, target_node,
            assigned_node, assigned_engine, status, attempt, excluded_nodes_json,
            attachments_json, steps_json, arena_group, started_at, created_at, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?, 'queued', 1, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            jid, session_id, event_id, prompt, norm_path(workspace_path), preferred_engine, target_node,
            node, engine,
            json.dumps(excluded_nodes or [], ensure_ascii=False),
            json.dumps(attachments or [], ensure_ascii=False),
            json.dumps(
                [f"调度器已分配 -> {node} ({engine})" if node else "等待任意在线电脑 Worker 领单…"],
                ensure_ascii=False,
            ),
            arena_group, now, now, now,
        ),
    )
    if node:
        n_acct = (conn.execute("SELECT account FROM nodes WHERE node=?", (node,)).fetchone() or {"account": ""})["account"]
        upsert_session(
            conn, session_id=session_id, node=node, account=n_acct,
            workspace_path=workspace_path, model_name=engine, run_state="RUNNING",
            source_kind="staff", preferred_node=target_node,
        )
    else:
        upsert_session(
            conn, session_id=session_id, node="queue", run_state="RUNNING",
            workspace_path=workspace_path, source_kind="staff", preferred_node=target_node,
        )
    return {"job_id": jid, "assigned_node": node, "assigned_engine": engine}


def render_shared_memories_md(conn: sqlite3.Connection, max_bytes: int = MEMORY_MAX_BYTES) -> Tuple[str, str, Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM memories WHERE COALESCE(deleted_at,'')='' ORDER BY pinned DESC, importance DESC, updated_at DESC LIMIT 120"
    ).fetchall()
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

    injected_ids: List[str] = []
    truncated = 0
    current_bytes = len("\n".join(lines).encode("utf-8"))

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
                injected_ids.append(m["memory_id"])
            lines.append("")
        if truncated > 0:
            lines.append(f"> _另有 {truncated} 条较早记忆未内联，按需调用 `search_memories` 检索。_")

    text = "\n".join(lines).strip() + "\n"
    ver = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    budget = {
        "used_bytes": len(text.encode("utf-8")),
        "max_bytes": max_bytes,
        "injected_count": len(injected_ids),
        "total_count": len(mems),
        "truncated_count": truncated,
        "injected_ids": injected_ids,
        "version": ver,
    }
    return (text, ver, budget)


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
    {"name": "save_memory", "description": "Save or update a shared long-term memory across all connected computers and AI agents (never store secrets).", "inputSchema": {"type": "object", "properties": {"memory_id": {"type": "string"}, "category": {"type": "string"}, "scope": {"type": "string"}, "title": {"type": "string"}, "content": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}}, "importance": {"type": "integer"}, "pinned": {"type": "boolean"}, "node": {"type": "string"}, "account": {"type": "string"}}, "required": ["title", "content"]}},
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
                    "shared_memory_count": conn.execute("SELECT COUNT(*) FROM memories WHERE COALESCE(deleted_at,'')=''").fetchone()[0],
                    "recent_sessions": [dict(s) for s in conn.execute("SELECT session_id, node, account, title, project_id, run_state, updated_at FROM sessions WHERE COALESCE(deleted_at,'')='' ORDER BY updated_at DESC LIMIT 12").fetchall()],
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
                bump_state("project")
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
                bump_state("project")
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
                bump_state("project")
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
                if isinstance(tags, str):
                    tags = [t.strip() for t in re.split(r"[,，\s/]+", tags) if t.strip()]
                elif not isinstance(tags, list):
                    tags = [str(tags)]
                imp = max(1, min(int(args.get("importance", 6)), 10))
                pinned = 1 if args.get("pinned") else 0
                now = utc_now()
                if conn.execute("SELECT memory_id FROM memories WHERE memory_id=?", (mid,)).fetchone():
                    conn.execute(
                        "UPDATE memories SET category=?, scope=?, title=?, content=?, tags_json=?, importance=?, pinned=?, deleted_at='', source_node=?, source_account=?, updated_at=? WHERE memory_id=?",
                        (cat, scope, title[:200], content[:8000], json.dumps(tags[:20], ensure_ascii=False), imp, pinned, node, account, now, mid),
                    )
                else:
                    conn.execute(
                        "INSERT INTO memories(memory_id, category, scope, title, content, tags_json, importance, pinned, deleted_at, source_node, source_account, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,'',?,?,?,?)",
                        (mid, cat, scope, title[:200], content[:8000], json.dumps(tags[:20], ensure_ascii=False), imp, pinned, node, account, now, now),
                    )
                saved = conn.execute("SELECT * FROM memories WHERE memory_id=?", (mid,)).fetchone()
                conn.commit()
                bump_state("memory")
                return (False, {"saved": True, "memory": row_to_memory(saved)})

            elif name == "search_memories":
                q = (args.get("query") or "").strip().lower()
                rows = conn.execute("SELECT * FROM memories WHERE COALESCE(deleted_at,'')='' ORDER BY pinned DESC, importance DESC, updated_at DESC").fetchall()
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
                cur = conn.execute("UPDATE memories SET deleted_at=?, updated_at=? WHERE memory_id=? AND COALESCE(deleted_at,'')=''", (utc_now(), utc_now(), mid))
                conn.commit()
                if cur.rowcount > 0:
                    bump_state("memory")
                return (False, {"deleted": cur.rowcount > 0, "memory_id": mid})

            elif name == "archive_project":
                pid = slugify(args.get("project_id") or "")
                conn.execute("UPDATE projects SET status='archived', updated_at=? WHERE project_id=?", (utc_now(), pid))
                conn.commit()
                bump_state("project")
                return (False, {"archived": True, "project_id": pid})

            return (True, {"error": f"Unknown tool: {name}"})
        finally:
            conn.close()


# ======================== OS API & Worker Protocol Handlers ========================

def _demote_stale_hook_sessions(conn: sqlite3.Connection) -> None:
    """Auto-demote Hook sessions stuck in RUNNING for > 10 minutes without heartbeat (P0-1)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "UPDATE sessions SET run_state='IDLE' WHERE source_kind='hook' AND run_state='RUNNING' AND updated_at < ?",
        (cutoff,),
    )


def build_os_bootstrap() -> Dict[str, Any]:
    with DB_LOCK:
        conn = get_conn()
        try:
            _demote_stale_hook_sessions(conn)
            conn.commit()

            today = local_today_str()
            cal_rows = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM calendar_events WHERE COALESCE(deleted_at,'')='' ORDER BY date ASC, important DESC, time_slot ASC, created_at DESC"
                ).fetchall()
            ]
            for c in cal_rows:
                try:
                    c["attachments"] = json.loads(c.pop("attachments_json", "[]") or "[]")
                except Exception:
                    c["attachments"] = []
                try:
                    c["people"] = json.loads(c.pop("people_json", "[]") or "[]")
                except Exception:
                    c["people"] = []

            sess_rows = [
                dict(r) for r in conn.execute(
                    """
                    SELECT * FROM sessions
                    WHERE COALESCE(deleted_at,'')=''
                    ORDER BY pinned DESC,
                             archived ASC,
                             CASE run_state WHEN 'QUOTA_LIMIT' THEN 0 WHEN 'RUNNING' THEN 1 ELSE 2 END,
                             updated_at DESC
                    LIMIT 80
                    """
                ).fetchall()
            ]
            for s in sess_rows:
                s["age_min"] = round(minutes_since(s.get("updated_at")) or 0.0, 1)
                dm = node_display_meta(s["node"])
                s["node_label"] = dm["label"]
                turns = [dict(t) for t in conn.execute("SELECT * FROM session_turns WHERE session_id=? ORDER BY id ASC LIMIT 80", (s["session_id"],)).fetchall()]
                for t in turns:
                    try:
                        t["steps"] = json.loads(t.pop("steps_json", "[]") or "[]")
                    except Exception:
                        t["steps"] = []
                s["turns"] = turns
                active_jobs = [
                    dict(jr) for jr in conn.execute(
                        "SELECT * FROM jobs WHERE session_id=? AND status IN ('queued','running') ORDER BY created_at ASC LIMIT 5",
                        (s["session_id"],),
                    ).fetchall()
                ]
                for aj in active_jobs:
                    aj["steps"] = json.loads(aj.pop("steps_json", "[]") or "[]")
                    aj["elapsed_sec"] = seconds_since(aj.get("started_at") or aj.get("created_at"))
                s["active_jobs"] = active_jobs
                if active_jobs:
                    s["latest_job"] = active_jobs[-1]
                else:
                    jrow = conn.execute("SELECT * FROM jobs WHERE session_id=? ORDER BY created_at DESC LIMIT 1", (s["session_id"],)).fetchone()
                    if jrow:
                        jd = dict(jrow)
                        jd["steps"] = json.loads(jd.pop("steps_json", "[]") or "[]")
                        jd["elapsed_sec"] = seconds_since(jd.get("started_at") or jd.get("created_at"))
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
                try:
                    er["quota_detail"] = json.loads(er.pop("quota_detail_json", "{}") or "{}")
                except Exception:
                    er["quota_detail"] = {}
                eng_by_node.setdefault(er["node"], []).append(er)

            for n in nodes:
                dm = node_display_meta(n["node"])
                n["display_label"] = dm["label"]
                n["color"] = dm["color"]
                n["age_min"] = round(minutes_since(n.get("last_seen_at")) or 0.0, 1)
                n["engines"] = eng_by_node.get(n["node"], [])
                n["worker_online"] = any(e["worker_live"] for e in n["engines"])
                try:
                    n["synced_agents"] = json.loads(n.pop("synced_agents_json", "[]") or "[]")
                except Exception:
                    n["synced_agents"] = []
                n["mem_age_min"] = round(minutes_since(n.get("memories_synced_at")) or 0.0, 1) if n.get("memories_synced_at") else None

            memories = [
                row_to_memory(r) for r in conn.execute(
                    "SELECT * FROM memories WHERE COALESCE(deleted_at,'')='' ORDER BY pinned DESC, importance DESC, updated_at DESC LIMIT 150"
                ).fetchall()
            ]
            _, mem_ver, mem_budget = render_shared_memories_md(conn)
            injected_set = set(mem_budget["injected_ids"])
            for m in memories:
                m["injected"] = m["memory_id"] in injected_set

            projects = [row_to_project(r) for r in conn.execute("SELECT * FROM projects WHERE status != 'archived' ORDER BY updated_at DESC").fetchall()]

            # Build workspace catalog per node for AI Staff Workspace Selector
            workspaces: List[Dict[str, str]] = []
            for p in projects:
                for nd, wp in (p.get("node_paths") or {}).items():
                    if wp:
                        workspaces.append({
                            "project_id": p["project_id"],
                            "project_name": p["name"],
                            "node": nd,
                            "node_label": node_display_meta(nd)["label"],
                            "path": wp,
                        })

            g_nodes = [dict(r) for r in conn.execute("SELECT * FROM graph_nodes ORDER BY created_at ASC").fetchall()]
            for gn in g_nodes:
                gn["links"] = json.loads(gn.pop("links_json", "[]") or "[]")
            g_edges = [dict(r) for r in conn.execute("SELECT * FROM graph_edges").fetchall()]
            backup_val, backup_ts = get_meta(conn, "last_mac_backup")

            ghost_cnt = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE COALESCE(deleted_at,'')='' AND source_kind='hook' AND (title LIKE '【全网共享长期记忆参考】%' OR title LIKE '会话 %')"
            ).fetchone()[0]

            return {
                "ok": True,
                "version": VERSION,
                "state_rev": STATE_REV,
                "today": today,
                "server_time_utc": utc_now(),
                "calendar_events": cal_rows,
                "sessions": sess_rows,
                "nodes": nodes,
                "memories": memories,
                "memory_budget": mem_budget,
                "memories_version": mem_ver,
                "projects": projects,
                "workspaces": workspaces,
                "graph": {"nodes": g_nodes, "edges": g_edges},
                "backup": {"info": backup_val, "updated_at": backup_ts, "age_min": round(minutes_since(backup_ts) or 0.0, 1) if backup_ts else None},
                "ghost_session_count": ghost_cnt,
            }
        finally:
            conn.close()


def handle_worker_heartbeat(payload: Dict[str, Any]) -> Dict[str, Any]:
    node = (payload.get("node") or "").strip()
    account = (payload.get("account") or "").strip()
    os_info = (payload.get("os_info") or "").strip()
    engines = payload.get("engines") or []
    running_jids = payload.get("running_job_ids") or []
    worker_mem_ver = str(payload.get("memories_version") or "").strip()
    synced_agents = payload.get("synced_agents")
    worker_version = str(payload.get("worker_version") or "").strip()
    now = utc_now()
    now_dt = datetime.now(timezone.utc)

    with DB_LOCK:
        conn = get_conn()
        try:
            _demote_stale_hook_sessions(conn)
            if node:
                touch_node(
                    conn, node=node, account=account, os_info=os_info, status="online",
                    memories_version=worker_mem_ver,
                    synced_agents=synced_agents if isinstance(synced_agents, list) else None,
                    worker_version=worker_version,
                )

            for e in engines:
                ename = str(e.get("engine") or "").strip()
                if not ename:
                    continue
                existing = conn.execute("SELECT cooldown_until FROM node_engines WHERE node=? AND engine=?", (node, ename)).fetchone()
                cd_until = existing["cooldown_until"] if existing else ""
                cd_dt = parse_iso(cd_until)
                status = "cooldown" if (cd_dt and cd_dt > now_dt) else str(e.get("status") or "online")
                qdetail = json.dumps(e.get("quota_detail") or {}, ensure_ascii=False)
                conn.execute(
                    """
                    INSERT INTO node_engines(node, engine, display_name, status, quota_pct, active_jobs, cooldown_until, quota_detail_json, updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(node, engine) DO UPDATE SET
                      display_name=excluded.display_name,
                      status=CASE WHEN cooldown_until != '' AND cooldown_until > ? THEN 'cooldown' ELSE excluded.status END,
                      quota_pct=excluded.quota_pct,
                      active_jobs=excluded.active_jobs,
                      quota_detail_json=CASE WHEN excluded.quota_detail_json != '{}' THEN excluded.quota_detail_json ELSE quota_detail_json END,
                      updated_at=excluded.updated_at
                    """,
                    (
                        node, ename, str(e.get("display_name") or ename), status,
                        int(e.get("quota_pct", 100)), int(e.get("active_jobs", 0)), cd_until, qdetail, now, now,
                    ),
                )

            # Check if any running jobs on this node have been cancelled by the user
            cancel_job_ids: List[str] = []
            if running_jids:
                placeholders = ",".join("?" for _ in running_jids)
                crows = conn.execute(
                    f"SELECT job_id FROM jobs WHERE status='cancelled' AND job_id IN ({placeholders})",
                    tuple(running_jids),
                ).fetchall()
                cancel_job_ids = [r["job_id"] for r in crows]

            # Re-queue stale running jobs whose worker vanished (> 5 min without progress)
            stale_cutoff = (now_dt - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
            stale_jobs = conn.execute("SELECT * FROM jobs WHERE status='running' AND updated_at < ?", (stale_cutoff,)).fetchall()
            changed = False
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
                    changed = True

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
                        for pref_e in ("agy", "codex", "claude", "deepseek_api", "moonshot_api", "dashscope_api", "minimax_api", "ollama"):
                            if pref_e in my_engine_names:
                                eng_to_use = pref_e
                                break
                    if eng_to_use:
                        conn.execute(
                            "UPDATE jobs SET status='running', assigned_node=?, assigned_engine=?, started_at=CASE WHEN started_at='' THEN ? ELSE started_at END, updated_at=? WHERE job_id=?",
                            (node, eng_to_use, now, now, jrow["job_id"]),
                        )
                        upsert_session(conn, session_id=jrow["session_id"], node=node, account=account, model_name=eng_to_use, run_state="RUNNING", source_kind="staff")
                        prev_turns = [
                            {"role": t["role"], "content": t["content"][:1500]}
                            for t in conn.execute("SELECT role, content FROM session_turns WHERE session_id=? ORDER BY id DESC LIMIT 8", (jrow["session_id"],)).fetchall()
                        ][::-1]
                        claimed_job = dict(jrow)
                        claimed_job["assigned_node"] = node
                        claimed_job["assigned_engine"] = eng_to_use
                        claimed_job["history"] = prev_turns
                        try:
                            claimed_job["attachments"] = json.loads(claimed_job.get("attachments_json") or "[]")
                        except Exception:
                            claimed_job["attachments"] = []
                        changed = True

            mem_md, mem_ver, _ = render_shared_memories_md(conn)
            need_mem = (worker_mem_ver != mem_ver)
            conn.commit()
            if changed:
                bump_state("job_claimed")
            return {
                "ok": True,
                "server_time_utc": now,
                "job": claimed_job,
                "cancel_job_ids": cancel_job_ids,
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
            jrow = conn.execute("SELECT session_id, status, assigned_node, assigned_engine, started_at, created_at FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if not jrow:
                return {"ok": False, "cancelled": True}
            if jrow["status"] == "cancelled":
                return {"ok": True, "cancelled": True}
            conn.execute(
                "UPDATE jobs SET steps_json=?, partial_text=CASE WHEN ? != '' THEN ? ELSE partial_text END, output_text=CASE WHEN ? != '' THEN ? ELSE output_text END, updated_at=? WHERE job_id=?",
                (json.dumps(steps[:30], ensure_ascii=False), partial, partial[:30000], partial, partial[:30000], now, jid),
            )
            conn.commit()
            broadcast_sse("job_chunk", {
                "job_id": jid,
                "session_id": jrow["session_id"],
                "node": jrow["assigned_node"],
                "engine": jrow["assigned_engine"],
                "steps": steps[:30],
                "partial_text": partial[:30000],
                "elapsed_sec": seconds_since(jrow["started_at"] or jrow["created_at"]),
            })
            return {"ok": True, "cancelled": False}
        finally:
            conn.close()


def handle_worker_job_complete(payload: Dict[str, Any]) -> Dict[str, Any]:
    jid = str(payload.get("job_id") or "")
    node = str(payload.get("node") or "")
    engine = str(payload.get("engine") or "")
    ok = bool(payload.get("ok", False))
    cancelled = bool(payload.get("cancelled", False))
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

            if cancelled or jrow["status"] == "cancelled":
                conn.execute(
                    "UPDATE jobs SET status='cancelled', steps_json=?, output_text=?, error_text=?, updated_at=? WHERE job_id=?",
                    (json.dumps(steps[:30], ensure_ascii=False), output_text[:30000], "任务已手动终止", now, jid),
                )
                msg = f"⏹ 任务已由用户终止 ({node}/{engine})。" + (f"\n\n已生成部分内容：\n{output_text[:4000]}" if output_text else "")
                conn.execute(
                    "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, created_at) VALUES(?, 'system', ?, ?, ?, ?, ?)",
                    (sid, node, engine, json.dumps(steps[:30], ensure_ascii=False), msg, now),
                )
                rem = conn.execute("SELECT COUNT(*) FROM jobs WHERE session_id=? AND status IN ('queued','running')", (sid,)).fetchone()[0]
                if rem == 0:
                    upsert_session(conn, session_id=sid, node=node, model_name=engine, run_state="IDLE", source_kind="staff")
                if ev_id:
                    conn.execute("UPDATE calendar_events SET approval_state='NONE', updated_at=? WHERE id=? AND approval_state='RUNNING'", (now, ev_id))
                conn.commit()
                bump_state("job_cancelled", {"session_id": sid, "job_id": jid})
                return {"ok": True, "cancelled": True}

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
                        "UPDATE jobs SET status='queued', assigned_node=?, assigned_engine=?, attempt=attempt+1, excluded_nodes_json=?, error_text=?, partial_text='', updated_at=? WHERE job_id=?",
                        (nxt_node, nxt_eng, json.dumps(excl), error_text[:400], now, jid),
                    )
                    conn.execute(
                        "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, created_at) VALUES(?, 'system', ?, ?, '[]', ?, ?)",
                        (sid, nxt_node, nxt_eng, f"⚡ 自动熔断无缝切机：{node} ({engine}) 触发限额冷却 30m ➔ 已自动切换至 {nxt_node} ({nxt_eng}) 携上下文继续执行！", now),
                    )
                    conn.commit()
                    bump_state("job_failover", {"session_id": sid, "job_id": jid})
                    return {"ok": True, "requeued_to": nxt_node, "engine": nxt_eng}

            if ok:
                if not artifact_title:
                    first_line = re.sub(r"^[#*\-\s【】]+", "", (jrow["prompt"] or "").strip().splitlines()[0])[:24]
                    artifact_title = f"{first_line or 'AI幕僚'}_交付成果.md"
                conn.execute(
                    "UPDATE jobs SET status='done', steps_json=?, output_text=?, partial_text=?, artifact_title=?, updated_at=? WHERE job_id=?",
                    (json.dumps(steps[:30], ensure_ascii=False), output_text[:40000], output_text[:30000], artifact_title, now, jid),
                )
                conn.execute(
                    "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, artifact_title, artifact_approved, created_at) VALUES(?, 'agent', ?, ?, ?, ?, ?, 0, ?)",
                    (sid, node, engine, json.dumps(steps[:30], ensure_ascii=False), output_text[:35000] or "(执行完成)", artifact_title, now),
                )
                rem = conn.execute("SELECT COUNT(*) FROM jobs WHERE session_id=? AND status IN ('queued','running')", (sid,)).fetchone()[0]
                upsert_session(conn, session_id=sid, node=node, model_name=engine, run_state="RUNNING" if rem > 0 else "IDLE", transcript_tail=output_text[:2000], source_kind="staff")
                if ev_id:
                    mem_sum = " ".join(output_text.split())[:280]
                    conn.execute(
                        "UPDATE calendar_events SET approval_state='PENDING', artifact_title=?, artifact_content=?, mem_summary=?, updated_at=? WHERE id=?",
                        (artifact_title, output_text[:30000], mem_sum, now, ev_id),
                    )
            else:
                conn.execute(
                    "UPDATE jobs SET status='failed', steps_json=?, error_text=?, updated_at=? WHERE job_id=?",
                    (json.dumps(steps[:30], ensure_ascii=False), error_text[:1200], now, jid),
                )
                conn.execute(
                    "INSERT INTO session_turns(session_id, role, node, engine, steps_json, content, created_at) VALUES(?, 'system', ?, ?, ?, ?, ?)",
                    (sid, node, engine, json.dumps(steps[:30], ensure_ascii=False), f"⚠ 执行失败 ({node}/{engine}): {error_text or '未知错误'}", now),
                )
                rem = conn.execute("SELECT COUNT(*) FROM jobs WHERE session_id=? AND status IN ('queued','running')", (sid,)).fetchone()[0]
                upsert_session(conn, session_id=sid, node=node, model_name=engine, run_state="RUNNING" if rem > 0 else "ERROR", last_error=error_text[:400], source_kind="staff")
                if ev_id:
                    conn.execute("UPDATE calendar_events SET approval_state='NONE', updated_at=? WHERE id=? AND approval_state='RUNNING'", (now, ev_id))

            conn.commit()
            bump_state("job_complete", {"session_id": sid, "job_id": jid, "ok": ok})
            return {"ok": True}
        finally:
            conn.close()


# ======================== HTTP Server ========================

class JarvisThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class JarvisOSHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write(f"[{utc_now()}] {self.address_string()} - {format % args}\n")

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        return xff or self.headers.get("X-Real-IP", "") or self.client_address[0]

    def _is_https(self) -> bool:
        return self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def _check_auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        return hmac.compare_digest(auth[7:].strip(), AUTH_TOKEN)

    def _check_web_credential(self, secret: str) -> bool:
        s = (secret or "").strip()
        if not s:
            return False
        if hmac.compare_digest(s, AUTH_TOKEN):
            return True
        if WEB_PASS and hmac.compare_digest(s, WEB_PASS):
            return True
        return False

    def _check_web_auth(self, query_params: Optional[Dict[str, List[str]]] = None) -> bool:
        if not REQUIRE_WEB_AUTH:
            return True
        if self._check_auth():
            return True
        cookies = parse_cookies(self.headers.get("Cookie", ""))
        if verify_session_cookie_value(cookies.get(COOKIE_NAME, "")):
            return True
        if query_params and query_params.get("token"):
            if self._check_web_credential(query_params["token"][0]):
                return True
        return False

    def _send_json(self, status: int, data: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("X-Content-Type-Options", "nosniff")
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

    def _read_json_body(self, max_bytes: int = 22 * 1024 * 1024) -> Tuple[Optional[Any], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return (None, "Invalid Content-Length")
        if length <= 0:
            return ({}, None)
        if length > max_bytes:
            return (None, "Payload too large (max 15MB file)")
        try:
            return (json.loads(self.rfile.read(length).decode("utf-8")), None)
        except Exception as e:
            return (None, f"Invalid JSON: {e}")

    def _handle_sse_stream(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q: queue.Queue = queue.Queue(maxsize=64)
        with SSE_LOCK:
            SSE_CLIENTS.add(q)
        try:
            hello = f"event: hello\ndata: {json.dumps({'rev': STATE_REV, 'version': VERSION})}\n\n".encode("utf-8")
            self.wfile.write(hello)
            self.wfile.flush()
            while True:
                try:
                    ev_name, payload_str = q.get(timeout=20.0)
                    chunk = f"event: {ev_name}\ndata: {payload_str}\n\n".encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with SSE_LOCK:
                SSE_CLIENTS.discard(q)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/health":
            self._send_json(HTTPStatus.OK, {"ok": True, "service": "jarvis-dou-os", "version": VERSION, "rev": STATE_REV, "time": utc_now()})
            return

        if path == "/api/auth/status":
            self._send_json(HTTPStatus.OK, {
                "ok": True,
                "auth_required": REQUIRE_WEB_AUTH,
                "authenticated": self._check_web_auth(qs),
                "version": VERSION,
            })
            return

        if path in ("/", "/desk", "/dashboard"):
            idx = os.path.join(STATIC_DIR, "index.html")
            if not os.path.isfile(idx):
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "static/index.html missing"})
                return
            extra_cookie = ""
            if REQUIRE_WEB_AUTH and qs.get("token") and self._check_web_credential(qs["token"][0]):
                cval = make_session_cookie_value()
                sec = "; Secure" if self._is_https() else ""
                extra_cookie = f"{COOKIE_NAME}={cval}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000{sec}"
            raw = open(idx, "rb").read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            if extra_cookie:
                self.send_header("Set-Cookie", extra_cookie)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/os/stream":
            if not self._check_web_auth(qs):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            self._handle_sse_stream()
            return

        if path in ("/api/os/bootstrap", "/api/workbench-state"):
            if not self._check_web_auth(qs):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            self._send_json(HTTPStatus.OK, build_os_bootstrap())
            return

        if path.startswith("/api/os/graph/nodes/") and path.endswith("/related"):
            if not self._check_web_auth(qs):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            gid = unquote(path.split("/")[-2])
            self._send_json(HTTPStatus.OK, self._get_graph_node_related(gid))
            return

        if path.startswith("/api/worker/uploads/"):
            if not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            fname = os.path.basename(unquote(path[len("/api/worker/uploads/"):]))
            fpath = os.path.join(UPLOAD_DIR, fname)
            if not fname or not os.path.isfile(fpath):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found"})
                return
            raw = open(fpath, "rb").read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/memories-md":
            if not self._check_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            with DB_LOCK:
                conn = get_conn()
                try:
                    md, ver, budget = render_shared_memories_md(conn)
                finally:
                    conn.close()
            self._send_json(HTTPStatus.OK, {"ok": True, "version": ver, "markdown": md, "budget": budget})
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
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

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

        if not self._check_web_auth(qs):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        if path.startswith("/api/os/events/"):
            ev_id = unquote(path.split("/")[-1])
            now = utc_now()
            with DB_LOCK:
                conn = get_conn()
                try:
                    conn.execute("UPDATE calendar_events SET deleted_at=?, updated_at=? WHERE id=?", (now, now, ev_id))
                    conn.commit()
                finally:
                    conn.close()
            bump_state("calendar")
            self._send_json(HTTPStatus.OK, {"ok": True, "deleted": ev_id, "undoable": True})
            return

        if path.startswith("/api/os/memories/"):
            mid = unquote(path.split("/")[-1])
            now = utc_now()
            with DB_LOCK:
                conn = get_conn()
                try:
                    conn.execute("UPDATE memories SET deleted_at=?, updated_at=? WHERE memory_id=?", (now, now, mid))
                    conn.commit()
                finally:
                    conn.close()
            bump_state("memory")
            self._send_json(HTTPStatus.OK, {"ok": True, "deleted": mid, "undoable": True})
            return

        if path.startswith("/api/os/sessions/"):
            sid = unquote(path.split("/")[-1])
            now = utc_now()
            with DB_LOCK:
                conn = get_conn()
                try:
                    conn.execute("UPDATE sessions SET deleted_at=?, run_state='IDLE', updated_at=? WHERE session_id=?", (now, now, sid))
                    conn.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE session_id=? AND status IN ('queued','running')", (now, sid))
                    conn.commit()
                finally:
                    conn.close()
            bump_state("session")
            self._send_json(HTTPStatus.OK, {"ok": True, "deleted": sid, "undoable": True})
            return

        if path.startswith("/api/os/graph/nodes/"):
            gid = unquote(path.split("/")[-1])
            if gid == "opc-core":
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "核心中枢节点不可删除"})
                return
            with DB_LOCK:
                conn = get_conn()
                try:
                    conn.execute("DELETE FROM graph_edges WHERE src=? OR dst=?", (gid, gid))
                    conn.execute("DELETE FROM graph_nodes WHERE id=?", (gid,))
                    conn.commit()
                finally:
                    conn.close()
            bump_state("graph")
            self._send_json(HTTPStatus.OK, {"ok": True, "deleted": gid})
            return

        if path == "/api/os/graph/edges":
            src = (qs.get("src") or [""])[0]
            dst = (qs.get("dst") or [""])[0]
            with DB_LOCK:
                conn = get_conn()
                try:
                    conn.execute("DELETE FROM graph_edges WHERE (src=? AND dst=?) OR (src=? AND dst=?)", (src, dst, dst, src))
                    conn.commit()
                finally:
                    conn.close()
            bump_state("graph")
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._check_web_auth():
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return
        body, err = self._read_json_body()
        if err:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err})
            return
        data = body if isinstance(body, dict) else {}
        now = utc_now()

        if path.startswith("/api/os/events/"):
            ev_id = unquote(path.split("/")[-1])
            with DB_LOCK:
                conn = get_conn()
                try:
                    fields, vals = ["updated_at=?"], [now]
                    for col in ("date", "time_slot", "cat", "short_title", "title", "notes", "location", "approval_state"):
                        if col in data:
                            fields.append(f"{col}=?")
                            vals.append(str(data[col]))
                    if "people" in data and isinstance(data["people"], list):
                        fields.append("people_json=?")
                        vals.append(json.dumps(data["people"][:10], ensure_ascii=False))
                    for bcol in ("done", "important"):
                        if bcol in data:
                            fields.append(f"{bcol}=?")
                            vals.append(1 if data[bcol] else 0)
                    # Recompute short_title cleanly if title changed without explicit short_title
                    if "title" in data and "short_title" not in data:
                        imp = data.get("important")
                        if imp is None:
                            row = conn.execute("SELECT important FROM calendar_events WHERE id=?", (ev_id,)).fetchone()
                            imp = row["important"] if row else 0
                        clean_s = str(data["title"]).strip()[:16]
                        fields.append("short_title=?")
                        vals.append(("★ " + clean_s) if imp else clean_s)
                    vals.append(ev_id)
                    conn.execute(f"UPDATE calendar_events SET {', '.join(fields)} WHERE id=?", vals)
                    conn.commit()
                finally:
                    conn.close()
            bump_state("calendar")
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        if path.startswith("/api/os/sessions/"):
            sid = unquote(path.split("/")[-1])
            with DB_LOCK:
                conn = get_conn()
                try:
                    fields, vals = ["updated_at=?"], [now]
                    for col in ("title", "workspace_path", "preferred_node"):
                        if col in data:
                            fields.append(f"{col}=?")
                            vals.append(norm_path(str(data[col])) if col == "workspace_path" else str(data[col]).strip())
                    for bcol in ("pinned", "archived"):
                        if bcol in data:
                            fields.append(f"{bcol}=?")
                            vals.append(1 if data[bcol] else 0)
                    vals.append(sid)
                    conn.execute(f"UPDATE sessions SET {', '.join(fields)} WHERE session_id=?", vals)
                    conn.commit()
                finally:
                    conn.close()
            bump_state("session")
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        if path.startswith("/api/os/memories/"):
            mid = unquote(path.split("/")[-1])
            with DB_LOCK:
                conn = get_conn()
                try:
                    fields, vals = ["updated_at=?"], [now]
                    for col in ("title", "content", "category", "scope"):
                        if col in data:
                            fields.append(f"{col}=?")
                            vals.append(str(data[col]).strip())
                    if "importance" in data:
                        fields.append("importance=?")
                        vals.append(max(1, min(int(data["importance"]), 10)))
                    if "pinned" in data:
                        fields.append("pinned=?")
                        vals.append(1 if data["pinned"] else 0)
                    if "tags" in data:
                        tval = data["tags"]
                        if isinstance(tval, str):
                            tval = [x.strip() for x in re.split(r"[,，\s/]+", tval) if x.strip()]
                        fields.append("tags_json=?")
                        vals.append(json.dumps(tval[:20] if isinstance(tval, list) else [], ensure_ascii=False))
                    vals.append(mid)
                    conn.execute(f"UPDATE memories SET {', '.join(fields)} WHERE memory_id=?", vals)
                    conn.commit()
                finally:
                    conn.close()
            bump_state("memory")
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        if path.startswith("/api/os/graph/nodes/"):
            gid = unquote(path.split("/")[-1])
            with DB_LOCK:
                conn = get_conn()
                try:
                    fields, vals = [], []
                    for col in ("label", "node_type", "info", "jump_session"):
                        if col in data:
                            fields.append(f"{col}=?")
                            vals.append(str(data[col]).strip())
                    if "links" in data:
                        lval = data["links"]
                        if isinstance(lval, str):
                            lval = [x.strip() for x in lval.splitlines() if x.strip()]
                        fields.append("links_json=?")
                        vals.append(json.dumps(lval[:15] if isinstance(lval, list) else [], ensure_ascii=False))
                    for numc in ("x", "y"):
                        if numc in data and data[numc] is not None:
                            fields.append(f"{numc}=?")
                            vals.append(int(round(float(data[numc]))))
                    if fields:
                        vals.append(gid)
                        conn.execute(f"UPDATE graph_nodes SET {', '.join(fields)} WHERE id=?", vals)
                        conn.commit()
                finally:
                    conn.close()
            bump_state("graph")
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path

        # Web authentication endpoints
        if path == "/api/auth/login":
            ip = self._client_ip()
            now_ts = time.time()
            with LOGIN_LOCK:
                recent = [t for t in LOGIN_FAILS.get(ip, []) if now_ts - t < 300]
                LOGIN_FAILS[ip] = recent
                if len(recent) >= 12:
                    self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "登录尝试过于频繁，请 3 分钟后再试"})
                    return
            body, err = self._read_json_body(max_bytes=8192)
            if err or not isinstance(body, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Invalid request"})
                return
            secret = str(body.get("passcode") or body.get("token") or "").strip()
            if not self._check_web_credential(secret):
                with LOGIN_LOCK:
                    LOGIN_FAILS.setdefault(ip, []).append(now_ts)
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "访问口令或密钥不正确"})
                return
            with LOGIN_LOCK:
                LOGIN_FAILS.pop(ip, None)
            cval = make_session_cookie_value()
            sec = "; Secure" if self._is_https() else ""
            cookie_hdr = f"{COOKIE_NAME}={cval}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000{sec}"
            self._send_json(HTTPStatus.OK, {"ok": True, "authenticated": True}, {"Set-Cookie": cookie_hdr})
            return

        if path == "/api/auth/logout":
            sec = "; Secure" if self._is_https() else ""
            cookie_hdr = f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{sec}"
            self._send_json(HTTPStatus.OK, {"ok": True}, {"Set-Cookie": cookie_hdr})
            return

        # Web UI OS routes
        if path.startswith("/api/os/"):
            if not self._check_web_auth():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return
            body, err = self._read_json_body()
            if err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err})
                return
            self._handle_os_post(path, body if isinstance(body, dict) else {})
            return

        # Strict Bearer Token routes (MCP, Workers, Hooks, Backup)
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
            bump_state("backup")
            self._send_json(HTTPStatus.OK, {"ok": True, "recorded_at": utc_now()})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    # ---------------- Graph Related Cross-Link Query ----------------

    def _get_graph_node_related(self, gid: str) -> Dict[str, Any]:
        with DB_LOCK:
            conn = get_conn()
            try:
                gn = conn.execute("SELECT * FROM graph_nodes WHERE id=?", (gid,)).fetchone()
                if not gn:
                    return {"ok": False, "events": [], "sessions": [], "memories": []}
                label = (gn["label"] or "").strip()
                kw_list = [label]
                for tok in re.split(r"[\s·\-_/(),，。]+", label):
                    if len(tok) >= 2 and tok not in kw_list:
                        kw_list.append(tok)
                kw_lower = [k.lower() for k in kw_list if k]

                def match_text(t: str) -> bool:
                    tl = (t or "").lower()
                    return any(k in tl for k in kw_lower)

                events = [
                    dict(r) for r in conn.execute("SELECT id, date, time_slot, title, notes, cat, done, approval_state FROM calendar_events WHERE COALESCE(deleted_at,'')='' ORDER BY date DESC LIMIT 100").fetchall()
                    if match_text((r["title"] or "") + " " + (r["notes"] or ""))
                ][:10]
                sessions = [
                    dict(r) for r in conn.execute("SELECT session_id, title, workspace_path, node, run_state, updated_at FROM sessions WHERE COALESCE(deleted_at,'')='' ORDER BY updated_at DESC LIMIT 80").fetchall()
                    if r["session_id"] == gn["jump_session"] or match_text((r["title"] or "") + " " + (r["workspace_path"] or ""))
                ][:10]
                memories = [
                    dict(r) for r in conn.execute("SELECT memory_id, title, content, category, updated_at FROM memories WHERE COALESCE(deleted_at,'')='' ORDER BY updated_at DESC LIMIT 100").fetchall()
                    if match_text((r["title"] or "") + " " + (r["content"] or ""))
                ][:10]
                return {
                    "ok": True,
                    "events": [{k: e[k] for k in ("id", "date", "time_slot", "title", "cat", "done", "approval_state")} for e in events],
                    "sessions": [{k: s[k] for k in ("session_id", "title", "node", "run_state", "updated_at")} for s in sessions],
                    "memories": [{k: m[k] for k in ("memory_id", "title", "category", "updated_at")} for m in memories],
                }
            finally:
                conn.close()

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
                    fallback_date = (data.get("date") or local_today_str()).strip()
                    parsed = parse_cn_schedule(raw_title, fallback_date) if data.get("auto_parse", True) else {
                        "date": fallback_date,
                        "time_slot": str(data.get("time_slot") or ""),
                        "cat": str(data.get("cat") or "工作"),
                        "important": 1 if data.get("important") else 0,
                        "short_title": ("★ " if data.get("important") else "") + raw_title[:16],
                        "location": str(data.get("location") or ""),
                        "people": data.get("people") or [],
                    }
                    date_str = parsed["date"]
                    time_slot = str(data.get("time_slot") or parsed["time_slot"]).strip()
                    cat = (data.get("cat") or parsed["cat"]).strip()
                    important = 1 if (data.get("important") or parsed["important"]) else 0
                    short_title = (data.get("short_title") or parsed["short_title"]).strip()
                    location = str(data.get("location") or parsed.get("location") or "").strip()
                    people = data.get("people") if isinstance(data.get("people"), list) else parsed.get("people") or []
                    ev_id = f"ev-{uuid.uuid4().hex[:8]}"
                    atts = data.get("attachments") or []
                    conn.execute(
                        """
                        INSERT INTO calendar_events(
                            id, date, time_slot, cat, important, done, short_title, title, notes,
                            location, people_json, attachments_json, session_id, approval_state,
                            deleted_at, created_at, updated_at
                        ) VALUES(?,?,?,?,?,0,?,?,?,?,?,?,'','NONE','',?,?)
                        """,
                        (
                            ev_id, date_str, time_slot, cat, important, short_title, raw_title,
                            (data.get("notes") or "").strip(), location,
                            json.dumps(people, ensure_ascii=False),
                            json.dumps(atts, ensure_ascii=False), now, now,
                        ),
                    )
                    conn.commit()
                    bump_state("calendar")
                    self._send_json(HTTPStatus.OK, {
                        "ok": True, "id": ev_id, "date": date_str,
                        "time_slot": time_slot, "short_title": short_title,
                        "location": location, "people": people,
                    })
                    return

                if path.startswith("/api/os/events/") and path.endswith("/restore"):
                    ev_id = unquote(path.split("/")[-2])
                    conn.execute("UPDATE calendar_events SET deleted_at='', updated_at=? WHERE id=?", (now, ev_id))
                    conn.commit()
                    bump_state("calendar")
                    self._send_json(HTTPStatus.OK, {"ok": True, "restored": ev_id})
                    return

                if path.startswith("/api/os/memories/") and path.endswith("/restore"):
                    mid = unquote(path.split("/")[-2])
                    conn.execute("UPDATE memories SET deleted_at='', updated_at=? WHERE memory_id=?", (now, mid))
                    conn.commit()
                    bump_state("memory")
                    self._send_json(HTTPStatus.OK, {"ok": True, "restored": mid})
                    return

                if path.startswith("/api/os/sessions/") and path.endswith("/restore"):
                    sid = unquote(path.split("/")[-2])
                    conn.execute("UPDATE sessions SET deleted_at='', updated_at=? WHERE session_id=?", (now, sid))
                    conn.commit()
                    bump_state("session")
                    self._send_json(HTTPStatus.OK, {"ok": True, "restored": sid})
                    return

                if path == "/api/os/sessions/cleanup-ghosts":
                    cur = conn.execute(
                        "UPDATE sessions SET deleted_at=?, run_state='IDLE', updated_at=? WHERE COALESCE(deleted_at,'')='' AND source_kind='hook' AND (title LIKE '【全网共享长期记忆参考】%' OR title LIKE '会话 %')",
                        (now, now),
                    )
                    conn.commit()
                    bump_state("session")
                    self._send_json(HTTPStatus.OK, {"ok": True, "cleaned": cur.rowcount})
                    return

                if path == "/api/os/upload-material":
                    orig_name = str(data.get("filename") or "material.txt")
                    fname = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff._-]", "_", orig_name)[:100]
                    content_b64 = str(data.get("content_base64") or "")
                    text_preview = str(data.get("text_preview") or "")
                    date_str = (data.get("date") or local_today_str()).strip()
                    saved_name = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{fname}"
                    saved_path = os.path.join(UPLOAD_DIR, saved_name)
                    raw_bytes = b""
                    if content_b64:
                        raw_bytes = base64.b64decode(content_b64)
                        with open(saved_path, "wb") as f:
                            f.write(raw_bytes)
                        if not text_preview:
                            text_preview = extract_document_text(saved_path, fname, raw_bytes)
                    ev_id = f"ev-{uuid.uuid4().hex[:8]}"
                    title = f"消化资料《{orig_name[:48]}》并提炼要点与行动清单"
                    size_kb = round(len(raw_bytes) / 1024.0, 1) if raw_bytes else 0
                    parsed_note = f"已解析正文 {len(text_preview)} 字（原文件 {size_kb} KB 可由远程电脑自动下载）" if text_preview else f"原文件 {size_kb} KB 已上传（派单时远程 AI 电脑可直接拉取原文件读取）"
                    notes = f"附件：{saved_name} · {parsed_note}" + (f"\n\n【提取正文预览】\n{text_preview[:6000]}" if text_preview else "")
                    conn.execute(
                        """
                        INSERT INTO calendar_events(
                            id, date, time_slot, cat, important, done, short_title, title, notes,
                            attachments_json, session_id, approval_state, deleted_at, created_at, updated_at
                        ) VALUES(?, ?, '', '工作', 1, 0, ?, ?, ?, ?, '', 'NONE', '', ?, ?)
                        """,
                        (ev_id, date_str, f"★ 资料:{orig_name[:10]}", title, notes, json.dumps([saved_name], ensure_ascii=False), now, now),
                    )
                    conn.commit()
                    bump_state("calendar")
                    self._send_json(HTTPStatus.OK, {
                        "ok": True, "event_id": ev_id, "saved_file": saved_name,
                        "extracted_chars": len(text_preview),
                    })
                    return

                if path.startswith("/api/os/events/") and path.endswith("/delegate"):
                    ev_id = unquote(path.split("/")[-2])
                    ev = conn.execute("SELECT * FROM calendar_events WHERE id=?", (ev_id,)).fetchone()
                    if not ev:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Event not found"})
                        return
                    pref_engine = str(data.get("preferred_engine") or "AUTO")
                    target_node = str(data.get("target_node") or "").strip()
                    workspace_path = str(data.get("workspace_path") or "").strip()
                    extra_instr = str(data.get("extra_instruction") or "").strip()
                    sid = ev["session_id"] or f"os-{uuid.uuid4().hex[:10]}"
                    try:
                        atts = json.loads(ev["attachments_json"] or "[]")
                    except Exception:
                        atts = []

                    clean_title = (ev["short_title"] or ev["title"] or "日历派单").lstrip("★ ").strip()[:36]
                    prompt_lines = [
                        f"任务目标：{ev['title']}",
                        f"日程日期：{ev['date']}" + (f" {ev['time_slot']}" if ev["time_slot"] else "") + f" · 分类：{ev['cat']}",
                    ]
                    if ev["location"]:
                        prompt_lines.append(f"地点：{ev['location']}")
                    if ev["notes"]:
                        prompt_lines.append(f"补充材料与备注：\n{ev['notes']}")
                    if extra_instr:
                        prompt_lines.append(f"用户补充要求：{extra_instr}")
                    prompt_lines.append("请直接输出高质量可交付成果（结构化 Markdown），并在最后附一段 100 字以内可供沉淀入长期记忆的核心结论。")
                    prompt = "\n\n".join(prompt_lines)

                    upsert_session(
                        conn, session_id=sid, node=target_node, title_override=clean_title,
                        workspace_path=workspace_path, run_state="RUNNING",
                        source_kind="staff", preferred_node=target_node,
                    )
                    conn.execute("INSERT INTO session_turns(session_id, role, content, created_at) VALUES(?, 'user', ?, ?)", (sid, prompt, now))
                    job_info = enqueue_staff_job(
                        conn, session_id=sid, prompt=prompt, preferred_engine=pref_engine,
                        event_id=ev_id, workspace_path=workspace_path, target_node=target_node, attachments=atts,
                    )
                    conn.execute("UPDATE calendar_events SET session_id=?, approval_state='RUNNING', updated_at=? WHERE id=?", (sid, now, ev_id))
                    conn.commit()
                    bump_state("delegate")
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "job": job_info})
                    return

                if path == "/api/os/sessions":
                    title = (data.get("title") or "新重度协同会话").strip()
                    pref = (data.get("preferred_engine") or "AUTO").strip()
                    target_node = (data.get("target_node") or "").strip()
                    workspace_path = norm_path(data.get("workspace_path") or "")
                    sid = f"os-{uuid.uuid4().hex[:10]}"
                    node, engine = select_best_worker(conn, preferred_engine=pref, target_node=target_node)
                    acct = ""
                    if node:
                        row = conn.execute("SELECT account FROM nodes WHERE node=?", (node,)).fetchone()
                        acct = row["account"] if row else ""
                    upsert_session(
                        conn, session_id=sid, node=node or "auto-queue", account=acct,
                        workspace_path=workspace_path, model_name=engine or pref,
                        title_override=title, run_state="IDLE", source_kind="staff", preferred_node=target_node,
                    )
                    ws_hint = f" · 工作区 `{workspace_path}`" if workspace_path else ""
                    welcome = f"✦ 多机均衡调度器已就绪：{f'首选 {node} ({engine})' if node else '等待在线 Worker 接入'}{ws_hint}。支持流式输出、实时中止与 429 自动无感切机。"
                    conn.execute("INSERT INTO session_turns(session_id, role, node, engine, content, created_at) VALUES(?, 'system', ?, ?, ?, ?)", (sid, node, engine, welcome, now))
                    conn.commit()
                    bump_state("session")
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "node": node, "engine": engine})
                    return

                if path.startswith("/api/os/sessions/") and path.endswith("/messages"):
                    sid = unquote(path.split("/")[-2])
                    prompt = (data.get("prompt") or "").strip()
                    pref = (data.get("preferred_engine") or "AUTO").strip()
                    target_node = (data.get("target_node") or "").strip()
                    workspace_path = norm_path(data.get("workspace_path") or "")
                    if not prompt:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "prompt required"})
                        return
                    srow = conn.execute("SELECT * FROM sessions WHERE session_id=?", (sid,)).fetchone()
                    if not srow:
                        upsert_session(
                            conn, session_id=sid, node=target_node or "auto-queue",
                            title_override=prompt.splitlines()[0][:36],
                            workspace_path=workspace_path, run_state="RUNNING", source_kind="staff",
                        )
                    else:
                        if not workspace_path:
                            workspace_path = srow["workspace_path"] or ""
                        if not target_node:
                            target_node = srow["preferred_node"] or ""
                        if (srow["title"] or "").startswith("新重度协同会话"):
                            conn.execute("UPDATE sessions SET title=? WHERE session_id=?", (prompt.splitlines()[0][:36], sid))
                    conn.execute("INSERT INTO session_turns(session_id, role, content, created_at) VALUES(?, 'user', ?, ?)", (sid, prompt, now))
                    job_info = enqueue_staff_job(
                        conn, session_id=sid, prompt=prompt, preferred_engine=pref,
                        workspace_path=workspace_path, target_node=target_node,
                    )
                    conn.commit()
                    bump_state("message")
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "job": job_info})
                    return

                if path.startswith("/api/os/sessions/") and path.endswith("/retry"):
                    sid = unquote(path.split("/")[-2])
                    pref = (data.get("preferred_engine") or "AUTO").strip()
                    target_node = (data.get("target_node") or "").strip()
                    exclude_last = bool(data.get("exclude_last_node", False))
                    srow = conn.execute("SELECT * FROM sessions WHERE session_id=?", (sid,)).fetchone()
                    if not srow:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Session not found"})
                        return
                    last_job = conn.execute("SELECT * FROM jobs WHERE session_id=? ORDER BY created_at DESC LIMIT 1", (sid,)).fetchone()
                    last_user = conn.execute("SELECT content FROM session_turns WHERE session_id=? AND role='user' ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
                    prompt = (last_job["prompt"] if last_job else "") or (last_user["content"] if last_user else "")
                    if not prompt:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "没有可重跑的历史指令"})
                        return
                    excl = [last_job["assigned_node"]] if (exclude_last and last_job and last_job["assigned_node"] and not target_node) else []
                    atts = json.loads(last_job["attachments_json"] or "[]") if last_job else []
                    job_info = enqueue_staff_job(
                        conn, session_id=sid, prompt=prompt, preferred_engine=pref,
                        event_id=(last_job["event_id"] if last_job else ""),
                        workspace_path=srow["workspace_path"] or "",
                        target_node=target_node, excluded_nodes=excl, attachments=atts,
                    )
                    conn.execute(
                        "INSERT INTO session_turns(session_id, role, node, engine, content, created_at) VALUES(?, 'system', ?, ?, ?, ?)",
                        (sid, job_info["assigned_node"], job_info["assigned_engine"], f"↻ 已重新派发至 {job_info['assigned_node'] or '排队中'} ({job_info['assigned_engine'] or pref}) 执行…", now),
                    )
                    conn.commit()
                    bump_state("retry")
                    self._send_json(HTTPStatus.OK, {"ok": True, "job": job_info})
                    return

                if path.startswith("/api/os/sessions/") and path.endswith("/arena"):
                    sid = unquote(path.split("/")[-2])
                    prompt = (data.get("prompt") or "").strip()
                    engines = data.get("engines") or ["agy", "deepseek_api"]
                    if not prompt:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "prompt required"})
                        return
                    srow = conn.execute("SELECT * FROM sessions WHERE session_id=?", (sid,)).fetchone()
                    ws = norm_path(data.get("workspace_path") or (srow["workspace_path"] if srow else ""))
                    if not srow:
                        upsert_session(conn, session_id=sid, node="arena", title_override="⚔ 会诊：" + prompt.splitlines()[0][:28], workspace_path=ws, run_state="RUNNING", source_kind="staff")
                    elif (srow["title"] or "").startswith("新重度协同会话"):
                        conn.execute("UPDATE sessions SET title=? WHERE session_id=?", ("⚔ 会诊：" + prompt.splitlines()[0][:28], sid))
                    conn.execute("INSERT INTO session_turns(session_id, role, content, created_at) VALUES(?, 'user', ?, ?)", (sid, prompt, now))
                    grp = f"arena-{uuid.uuid4().hex[:6]}"
                    dispatched = []
                    used_nodes: List[str] = []
                    for eng in engines[:3]:
                        jinfo = enqueue_staff_job(
                            conn, session_id=sid, prompt=prompt, preferred_engine=str(eng),
                            workspace_path=ws, excluded_nodes=used_nodes if str(eng) == "AUTO" else None, arena_group=grp,
                        )
                        if jinfo["assigned_node"]:
                            used_nodes.append(jinfo["assigned_node"])
                        dispatched.append(jinfo)
                    summary_txt = "⚔ 已发起多机并行会诊：" + " · ".join(f"{d['assigned_node'] or '排队'}({d['assigned_engine'] or '?'})" for d in dispatched)
                    conn.execute("INSERT INTO session_turns(session_id, role, node, engine, content, created_at) VALUES(?, 'system', 'arena', 'multi', ?, ?)", (sid, summary_txt, now))
                    conn.commit()
                    bump_state("arena")
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "jobs": dispatched})
                    return

                if path.startswith("/api/os/jobs/") and path.endswith("/cancel"):
                    jid = unquote(path.split("/")[-2])
                    jrow = conn.execute("SELECT session_id, status FROM jobs WHERE job_id=?", (jid,)).fetchone()
                    if not jrow:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found"})
                        return
                    conn.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE job_id=? AND status IN ('queued','running')", (now, jid))
                    rem = conn.execute("SELECT COUNT(*) FROM jobs WHERE session_id=? AND status IN ('queued','running')", (jrow["session_id"],)).fetchone()[0]
                    if rem == 0:
                        conn.execute("UPDATE sessions SET run_state='IDLE', updated_at=? WHERE session_id=?", (now, jrow["session_id"]))
                    conn.commit()
                    bump_state("job_cancel", {"job_id": jid, "session_id": jrow["session_id"]})
                    self._send_json(HTTPStatus.OK, {"ok": True, "cancelled": jid})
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
                        "INSERT INTO memories(memory_id, category, scope, title, content, tags_json, importance, pinned, deleted_at, source_node, source_account, created_at, updated_at) VALUES(?, ?, 'global', ?, ?, ?, 9, 1, '', 'Jarvis-Dou-OS', 'approved', ?, ?)",
                        (mid, category, title[:200], (summary or title)[:8000], json.dumps(["已批准沉淀", "四机共享"], ensure_ascii=False), now, now),
                    )
                    if ev_id:
                        conn.execute("UPDATE calendar_events SET approval_state='APPROVED', done=1, updated_at=? WHERE id=?", (now, ev_id))
                    if turn_id:
                        conn.execute("UPDATE session_turns SET artifact_approved=1 WHERE id=?", (int(turn_id),))
                    if add_graph:
                        g_cnt = conn.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
                        ang = g_cnt * 1.15
                        gx = int(420 + math.cos(ang) * 230)
                        gy = int(260 + math.sin(ang) * 150)
                        gid = f"asset-{uuid.uuid4().hex[:6]}"
                        conn.execute(
                            "INSERT OR IGNORE INTO graph_nodes(id, label, node_type, info, links_json, jump_session, x, y, created_at) VALUES(?, ?, '批准资产', ?, ?, ?, ?, ?, ?)",
                            (gid, title[:18], summary[:600], json.dumps(["经人工批准沉淀", "已同步四机全 Agent"], ensure_ascii=False), str(data.get("session_id") or ""), gx, gy, now),
                        )
                        conn.execute("INSERT OR IGNORE INTO graph_edges(src, dst, relation) VALUES('opc-core', ?, 'approved')", (gid,))
                    conn.commit()
                    bump_state("approve")
                    self._send_json(HTTPStatus.OK, {"ok": True, "memory_id": mid})
                    return

                if path == "/api/os/memories":
                    is_err, res = execute_tool("save_memory", data, "Jarvis-Dou-OS", "manual")
                    self._send_json(HTTPStatus.BAD_REQUEST if is_err else HTTPStatus.OK, res)
                    return

                if path == "/api/os/graph/nodes":
                    label = (data.get("label") or "").strip()
                    if not label:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "label required"})
                        return
                    ntype = (data.get("node_type") or "项目").strip()
                    info = (data.get("info") or "").strip()
                    links = data.get("links") or []
                    if isinstance(links, str):
                        links = [x.strip() for x in links.splitlines() if x.strip()]
                    gid = f"gn-{uuid.uuid4().hex[:8]}"
                    g_cnt = conn.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
                    ang = g_cnt * 1.15
                    gx = int(data.get("x") if data.get("x") is not None else (420 + math.cos(ang) * 220))
                    gy = int(data.get("y") if data.get("y") is not None else (260 + math.sin(ang) * 150))
                    conn.execute(
                        "INSERT INTO graph_nodes(id, label, node_type, info, links_json, jump_session, x, y, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                        (gid, label[:28], ntype, info[:1000], json.dumps(links[:15], ensure_ascii=False), str(data.get("jump_session") or ""), gx, gy, now),
                    )
                    connect_to = (data.get("connect_to") or "opc-core").strip()
                    if connect_to:
                        conn.execute(
                            "INSERT OR IGNORE INTO graph_edges(src, dst, relation) VALUES(?,?,?)",
                            (connect_to, gid, (data.get("relation") or "linked").strip()[:30]),
                        )
                    conn.commit()
                    bump_state("graph")
                    self._send_json(HTTPStatus.OK, {"ok": True, "id": gid})
                    return

                if path == "/api/os/graph/edges":
                    src = (data.get("src") or "").strip()
                    dst = (data.get("dst") or "").strip()
                    rel = (data.get("relation") or "关联").strip()[:30]
                    if not src or not dst or src == dst:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "src and dst required"})
                        return
                    conn.execute("INSERT OR REPLACE INTO graph_edges(src, dst, relation) VALUES(?,?,?)", (src, dst, rel))
                    conn.commit()
                    bump_state("graph")
                    self._send_json(HTTPStatus.OK, {"ok": True})
                    return

                if path == "/api/os/reset-cooldowns":
                    conn.execute("UPDATE node_engines SET status='online', cooldown_until='', quota_pct=100, last_error='', updated_at=?", (now,))
                    conn.commit()
                    bump_state("pool")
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
                    upsert_session(conn, session_id=session_id, node=node, account=account, workspace_path=workspace_path, project_id=matched_pid, model_name=model_name, run_state="IDLE", git_branch=git_branch, source_kind="hook")
                takeovers = [row_to_project(r) for r in conn.execute("SELECT * FROM projects WHERE status='needs_takeover' ORDER BY updated_at DESC LIMIT 6").fetchall()]
                mem_md, mem_ver, _ = render_shared_memories_md(conn)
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
        last_in = str(payload.get("last_user_input") or "")
        # Extra server-side shield against legacy worker ghost sessions
        if last_in.lstrip().startswith("【全网共享长期记忆参考】"):
            return {"ok": True, "ignored": "worker_subprocess"}
        with DB_LOCK:
            conn = get_conn()
            try:
                if node:
                    touch_node(conn, node=node, account=account, status="online", workspace=wp)
                matched = find_project_by_workspace(conn, node, wp, payload.get("git_remote", ""))
                pid = matched["project_id"] if matched else ""
                if sid and node:
                    upsert_session(conn, session_id=sid, node=node, account=account, workspace_path=wp, project_id=pid, model_name=payload.get("model_name", ""), run_state=payload.get("run_state", "RUNNING"), last_user_input=last_in, source_kind="hook")
                conn.commit()
                bump_state("hook")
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
        last_in = str(payload.get("last_user_input") or "")
        if last_in.lstrip().startswith("【全网共享长期记忆参考】"):
            return {"ok": True, "ignored": "worker_subprocess"}
        now = utc_now()
        with DB_LOCK:
            conn = get_conn()
            try:
                touch_node(conn, node=node, account=account, status="quota_limited" if is_int else "online", workspace=wp)
                matched = find_project_by_workspace(conn, node, wp, payload.get("git_remote", ""))
                pid = matched["project_id"] if matched else ""
                if sid:
                    upsert_session(conn, session_id=sid, node=node, account=account, workspace_path=wp, project_id=pid, model_name=payload.get("model_name", ""), run_state="QUOTA_LIMIT" if is_int else "IDLE", last_user_input=last_in, last_error=f"{term}: {err_t}" if is_int else "", git_branch=payload.get("git_branch", ""), dirty_count=len(payload.get("dirty_files") or []), transcript_tail=payload.get("transcript_tail", ""), source_kind="hook")
                if matched and is_int:
                    conn.execute("UPDATE projects SET status='needs_takeover', owner_node=?, owner_account=?, takeover_reason=?, dirty_files=?, updated_at=? WHERE project_id=?", (node, account, f"{term}: {err_t[:250]}", json.dumps(payload.get("dirty_files") or [], ensure_ascii=False), now, pid))
                    log_event(conn, pid, "quota_handoff", node, account, f"AUTO-HANDOFF ({node}): {term}", err_t[:400])
                conn.commit()
                bump_state("hook")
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
    global AUTH_TOKEN, WEB_PASS
    AUTH_TOKEN = load_token()
    WEB_PASS = load_web_pass()
    init_db()
    server = JarvisThreadingHTTPServer((BIND_HOST, BIND_PORT), JarvisOSHandler)
    sys.stderr.write(
        f"[{utc_now()}] Jarvis-Dou OS v{VERSION} listening on http://{BIND_HOST}:{BIND_PORT} "
        f"(db={DB_PATH}, web_auth={REQUIRE_WEB_AUTH})\n"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
