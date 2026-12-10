#!/usr/bin/env python3
"""
Jarvis-Dou OS v0.2 — Cross-Platform Node Worker Agent (worker/node_agent.py).
Runs silently on each connected computer (Windows / macOS / Linux):
1. Auto-discovers installed AI CLIs (agy, codex, claude, ollama) & local API keys (DeepSeek/Moonshot/DashScope)
   - API keys NEVER leave the local machine.
2. Periodically checks real Antigravity quota via `agy usage --json` (including 5h / weekly buckets & reset times).
3. Polls the hub for assigned jobs, downloads job attachments when needed, injects JVD_WORKER_SUBPROCESS=1
   to prevent ghost Hook sessions, streams live partial output every ~450ms, supports remote Abort cancellation,
   and flags 429/quota errors so the hub seamlessly fails over to another computer/account.
4. Automatically syncs approved long-term memories into Antigravity, Claude Code (CLAUDE.md), and Codex (AGENTS.md)
   and reports real sync receipts back to the hub.
"""

import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CFG = os.path.join(SCRIPT_DIR, "client.json")
MEM_VER_FILE = os.path.join(SCRIPT_DIR, ".worker_mem_ver")
LOG_FILE = os.path.join(SCRIPT_DIR, "worker.log")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WORKER_VERSION = "0.2.0"

QUOTA_PATTERNS = (
    "429", "quota", "rate limit", "rate_limit", "resource_exhausted",
    "too many requests", "capacity", "limit reached", "usage limit", "exhausted",
)

START_MARKER = "<!-- JARVIS-DOU-OS-MEMORY:START -->"
END_MARKER = "<!-- JARVIS-DOU-OS-MEMORY:END -->"


def log_msg(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n"
    try:
        if os.path.isfile(LOG_FILE) and os.path.getsize(LOG_FILE) > 1024 * 1024:
            with open(LOG_FILE, "w", encoding="utf-8") as f:
                f.write("")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    try:
        if sys.stderr is not None:
            sys.stderr.write(line)
            sys.stderr.flush()
    except Exception:
        pass


def get_env_with_win_registry(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val or os.name != "nt":
        return val
    try:
        import winreg
        for root, subkey in (
            (winreg.HKEY_CURRENT_USER, r"Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(root, subkey) as k:
                    v, _ = winreg.QueryValueEx(k, name)
                    if isinstance(v, str) and v.strip():
                        return v.strip()
            except OSError:
                continue
    except Exception:
        pass
    return ""


def load_config(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_search_path() -> str:
    home = os.path.expanduser("~")
    extras: List[str] = []
    if os.name == "nt":
        la = os.environ.get("LOCALAPPDATA", "")
        ra = os.environ.get("APPDATA", "")
        extras = [
            os.path.join(la, "agy", "bin"),
            os.path.join(home, ".local", "bin"),
            os.path.join(ra, "npm"),
            os.path.join(la, "Microsoft", "WindowsApps"),
            r"D:\codex",
            r"G:\ollama\app",
            r"C:\Program Files\nodejs",
        ]
        for pat in (
            os.path.join(ra, "Claude", "claude-code", "*", "*", "claude.exe"),
            os.path.join(la, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude", "claude-code", "*", "*", "claude.exe"),
        ):
            for m in glob.glob(pat)[:2]:
                extras.append(os.path.dirname(m))
    else:
        extras = [
            os.path.join(home, ".local", "bin"),
            os.path.join(home, ".npm-global", "bin"),
            "/opt/homebrew/bin",
            "/usr/local/bin",
        ]
        for nvm in glob.glob(os.path.join(home, ".nvm", "versions", "node", "*", "bin")):
            extras.append(nvm)
    return os.pathsep.join([d for d in extras if os.path.isdir(d)] + [os.environ.get("PATH", "")])


def discover_engines(search_path: str) -> Dict[str, Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}

    agy_bin = shutil.which("agy", path=search_path)
    if agy_bin:
        found["agy"] = {"engine": "agy", "display_name": "Antigravity CLI (agy)", "bin": agy_bin, "kind": "cli"}

    codex_bin = shutil.which("codex", path=search_path)
    if codex_bin:
        found["codex"] = {"engine": "codex", "display_name": "Codex CLI", "bin": codex_bin, "kind": "cli"}

    claude_bin = shutil.which("claude", path=search_path)
    if claude_bin:
        found["claude"] = {"engine": "claude", "display_name": "Claude Code CLI", "bin": claude_bin, "kind": "cli"}

    api_specs = [
        ("deepseek_api", "DeepSeek API", ("DEEPSEEK_API_KEY", "BBX_DEEPSEEK_API_KEY"), "https://api.deepseek.com/chat/completions", "deepseek-chat"),
        ("moonshot_api", "Moonshot / Kimi API", ("MOONSHOT_API_KEY", "BBX_MOONSHOT_API_KEY"), "https://api.moonshot.cn/v1/chat/completions", "moonshot-v1-8k"),
        ("dashscope_api", "通义千问 DashScope API", ("DASHSCOPE_API_KEY", "BBX_DASHSCOPE_API_KEY"), "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions", "qwen-plus"),
    ]
    for eng_id, dname, env_vars, url, model in api_specs:
        key_val = ""
        for ev in env_vars:
            v = get_env_with_win_registry(ev)
            if v:
                key_val = v
                break
        if key_val:
            found[eng_id] = {"engine": eng_id, "display_name": dname, "kind": "api", "url": url, "model": model, "api_key": key_val}

    ollama_bin = shutil.which("ollama", path=search_path)
    if ollama_bin:
        found["ollama"] = {"engine": "ollama", "display_name": "Ollama Local LLM", "bin": ollama_bin, "kind": "ollama"}

    return found


def probe_agy_quota(agy_bin: str) -> Tuple[int, str, Dict[str, Any]]:
    """Probe real remaining Antigravity quota via `agy usage --json`."""
    try:
        env = dict(os.environ)
        env["JVD_WORKER_SUBPROCESS"] = "1"
        kw: Dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "timeout": 15,
            "env": env,
        }
        if os.name == "nt" and CREATE_NO_WINDOW:
            kw["creationflags"] = CREATE_NO_WINDOW
        p = subprocess.run([agy_bin, "usage", "--json"], **kw)
        if p.returncode != 0:
            return (90, "Antigravity CLI (agy)", {})
        txt = p.stdout.decode("utf-8", errors="replace").strip()
        data = json.loads(txt)
        groups = (((data.get("command") or {}).get("data") or {}).get("groups")) or []
        gemini_vals: List[int] = []
        gemini_5h: Optional[int] = None
        tp_5h: Optional[int] = None
        all_vals: List[int] = []
        buckets_summary: List[Dict[str, Any]] = []
        for g in groups:
            gname = str(g.get("name") or "")
            glower = gname.lower()
            for b in (g.get("buckets") or []):
                rf = b.get("remaining_fraction")
                if rf is None:
                    continue
                pct = max(0, min(100, int(round(float(rf) * 100))))
                all_vals.append(pct)
                win = str(b.get("window") or "")
                reset_at = str(b.get("reset_time") or b.get("resets_at") or b.get("reset_at") or "")
                buckets_summary.append({
                    "group": gname,
                    "window": win,
                    "pct": pct,
                    "reset_at": reset_at,
                })
                if "gemini" in glower:
                    gemini_vals.append(pct)
                    if win.lower() == "5h":
                        gemini_5h = pct
                elif "claude" in glower or "gpt" in glower:
                    if win.lower() == "5h":
                        tp_5h = pct
        detail = {"buckets": buckets_summary[:12]}
        if gemini_vals:
            eff = min(gemini_vals)
            parts = [f"Gemini {eff}%"]
            if gemini_5h is not None and gemini_5h != eff:
                parts.append(f"5h {gemini_5h}%")
            if tp_5h is not None:
                parts.append(f"3P {tp_5h}%")
            return (eff, f"Antigravity CLI ({' · '.join(parts)})", detail)
        if all_vals:
            eff = min(all_vals)
            return (eff, f"Antigravity CLI ({eff}%)", detail)
        return (90, "Antigravity CLI (agy)", detail)
    except Exception:
        return (90, "Antigravity CLI (agy)", {})


def detect_local_synced_agents() -> List[str]:
    home = os.path.expanduser("~")
    agents: List[str] = []
    if os.path.isfile(os.path.join(home, ".gemini", "config", "rules", "shared-memory-auto.md")):
        agents.append("Antigravity")
    if os.path.isfile(os.path.join(home, ".claude", "CLAUDE.md")):
        agents.append("Claude Code")
    if os.path.isfile(os.path.join(home, ".codex", "AGENTS.md")):
        agents.append("Codex")
    return agents


def sync_memories_to_all_local_agents(mem_ver: str, mem_md: str) -> List[str]:
    if not mem_ver or not mem_md:
        return detect_local_synced_agents()
    home = os.path.expanduser("~")
    normalized = mem_md.replace("\r\n", "\n")
    synced: List[str] = []

    # 1. Antigravity global always-on rule
    agy_rule = os.path.join(home, ".gemini", "config", "rules", "shared-memory-auto.md")
    try:
        os.makedirs(os.path.dirname(agy_rule), exist_ok=True)
        tmp = agy_rule + ".tmp"
        with open(tmp, "wb") as f:
            f.write(normalized.encode("utf-8"))
        os.replace(tmp, agy_rule)
        synced.append("Antigravity")
    except Exception:
        pass

    # Strip YAML frontmatter for Claude Code / Codex markdown injection
    body_only = re.sub(r"^---\n.*?\n---\n*", "", normalized, flags=re.S).strip()
    block = f"{START_MARKER}\n{body_only}\n{END_MARKER}\n"

    def upsert_managed_block(target_path: str, label: str) -> None:
        parent = os.path.dirname(target_path)
        if not os.path.isdir(parent):
            return
        try:
            existing = open(target_path, "r", encoding="utf-8", errors="replace").read() if os.path.isfile(target_path) else ""
            if START_MARKER in existing and END_MARKER in existing:
                updated = re.sub(f"{re.escape(START_MARKER)}.*?{re.escape(END_MARKER)}\\n?", block, existing, flags=re.S)
            else:
                sep = "\n\n" if existing.strip() else ""
                updated = existing.rstrip() + sep + block
            tmp = target_path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(updated.replace("\r\n", "\n").encode("utf-8"))
            os.replace(tmp, target_path)
            synced.append(label)
        except Exception:
            pass

    upsert_managed_block(os.path.join(home, ".claude", "CLAUDE.md"), "Claude Code")
    upsert_managed_block(os.path.join(home, ".codex", "AGENTS.md"), "Codex")

    try:
        with open(MEM_VER_FILE, "w", encoding="utf-8") as f:
            f.write(mem_ver)
    except Exception:
        pass
    return synced or detect_local_synced_agents()


def hub_post(cfg: Dict[str, Any], path: str, payload: Dict[str, Any], timeout: float = 10.0) -> Dict[str, Any]:
    urls = [cfg["hub_url"].rstrip("/")]
    fb = (cfg.get("fallback_hub_url") or "").rstrip("/")
    if fb and fb not in urls:
        urls.append(fb)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {cfg['token']}",
        "X-AGY-Node": cfg.get("node_name", ""),
        "X-AGY-Account": cfg.get("account_label", ""),
    }
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last_err: Optional[Exception] = None
    for base in urls:
        try:
            req = urllib.request.Request(f"{base}{path}", data=body, method="POST", headers=headers)
            with opener.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
    if last_err:
        raise last_err
    return {}


def download_job_attachments(cfg: Dict[str, Any], attachments: List[str]) -> Tuple[Optional[str], List[str]]:
    """Download job attachment files from hub to a temporary directory for local CLI inspection."""
    if not attachments:
        return (None, [])
    tmp_dir = tempfile.mkdtemp(prefix="jvd_att_")
    local_paths: List[str] = []
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = cfg["hub_url"].rstrip("/")
    headers = {
        "Authorization": f"Bearer {cfg['token']}",
        "X-AGY-Node": cfg.get("node_name", ""),
        "X-AGY-Account": cfg.get("account_label", ""),
    }
    for name in attachments[:6]:
        safe = os.path.basename(str(name))
        if not safe:
            continue
        try:
            url = f"{base}/api/worker/uploads/{urllib.parse.quote(safe)}"
            req = urllib.request.Request(url, method="GET", headers=headers)
            with opener.open(req, timeout=20) as r:
                raw = r.read()
            dst = os.path.join(tmp_dir, safe)
            with open(dst, "wb") as f:
                f.write(raw)
            local_paths.append(dst)
        except Exception as exc:
            log_msg(f"attachment download failed ({safe}): {exc}")
    if not local_paths:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return (None, [])
    return (tmp_dir, local_paths)


def read_local_memory_snippet() -> str:
    p = os.path.join(os.path.expanduser("~"), ".gemini", "config", "rules", "shared-memory-auto.md")
    if os.path.isfile(p):
        txt = open(p, "r", encoding="utf-8", errors="replace").read()
        txt = re.sub(r"^---\n.*?\n---\n*", "", txt, flags=re.S).strip()
        return txt[:3000]
    return ""


def call_openai_compat_stream(
    spec: Dict[str, Any],
    system_ctx: str,
    prompt: str,
    history: List[Dict[str, str]],
    on_chunk: Callable[[str], bool],
) -> Tuple[bool, str, bool, bool]:
    """Stream OpenAI-compatible API responses, returning (ok, text, is_quota, cancelled)."""
    msgs = [{"role": "system", "content": "你是 Jarvis-Dou OS 的幕后 AI 幕僚，始终用简洁专业中文与结构化 Markdown 回复。\n\n" + system_ctx}]
    for h in history[-6:]:
        r = "assistant" if h.get("role") == "agent" else ("user" if h.get("role") == "user" else "system")
        if r in ("user", "assistant"):
            msgs.append({"role": r, "content": h.get("content", "")[:1500]})
    if not msgs or msgs[-1].get("role") != "user" or msgs[-1].get("content") != prompt:
        msgs.append({"role": "user", "content": prompt})

    body = json.dumps({"model": spec["model"], "messages": msgs, "temperature": 0.4, "stream": True}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        spec["url"],
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {spec['api_key']}",
        },
    )
    chunks: List[str] = []
    last_push = 0.0
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/event-stream" not in ctype:
                data = json.loads(resp.read().decode("utf-8"))
                text = data["choices"][0]["message"]["content"]
                return (True, text, False, False)
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    obj = json.loads(payload)
                    delta = ((obj.get("choices") or [{}])[0].get("delta") or {}).get("content")
                    if delta:
                        chunks.append(delta)
                        now = time.time()
                        if now - last_push >= 0.45:
                            last_push = now
                            if on_chunk("".join(chunks)):
                                return (False, "".join(chunks), False, True)
                except Exception:
                    continue
        full = "".join(chunks).strip()
        if full:
            on_chunk(full)
            return (True, full, False, False)
        return (False, "Empty streaming response from API", False, False)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")[:400]
        is_q = (e.code == 429) or any(k in err_body.lower() for k in QUOTA_PATTERNS)
        return (False, f"HTTP {e.code}: {err_body}", is_q, False)
    except Exception as e:
        return (False, str(e), False, False)


def call_ollama_stream(
    spec: Dict[str, Any],
    system_ctx: str,
    prompt: str,
    on_chunk: Callable[[str], bool],
) -> Tuple[bool, str, bool, bool]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=4) as r:
            tags = json.loads(r.read().decode("utf-8")).get("models") or []
        if not tags:
            return (False, "No local Ollama models installed", False, False)
        model = tags[0]["name"]
        body = json.dumps({"model": model, "system": system_ctx, "prompt": prompt, "stream": True}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body, method="POST", headers={"Content-Type": "application/json"})
        chunks: List[str] = []
        last_push = 0.0
        with urllib.request.urlopen(req, timeout=180) as r:
            for raw_line in r:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    part = obj.get("response") or ""
                    if part:
                        chunks.append(part)
                        now = time.time()
                        if now - last_push >= 0.45:
                            last_push = now
                            if on_chunk("".join(chunks)):
                                return (False, "".join(chunks), False, True)
                    if obj.get("done"):
                        break
                except Exception:
                    continue
        full = "".join(chunks).strip()
        return (True, full, False, False)
    except Exception as e:
        return (False, f"Ollama error: {e}", False, False)


def _terminate_proc(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
    except Exception:
        pass


def call_cli_engine(
    spec: Dict[str, Any],
    system_ctx: str,
    prompt: str,
    history: List[Dict[str, str]],
    cwd: str,
    local_att_paths: List[str],
    cancel_evt: threading.Event,
    on_chunk: Callable[[str], bool],
) -> Tuple[bool, str, bool, bool]:
    """Run local CLI engine with full permission bypass (configurable), live stdout streaming, and abort support."""
    eng = spec["engine"]
    bin_path = spec["bin"]

    hist_str = ""
    if len(history) > 1:
        parts = [f"[{h['role']}] {h['content'][:600]}" for h in history[:-1][-4:]]
        hist_str = "\n\n【本会话历史上下文】\n" + "\n".join(parts)

    att_str = ""
    if local_att_paths:
        att_str = "\n\n【已下载至本机的任务附件路径（可直接读取分析）】\n" + "\n".join(f"- {p}" for p in local_att_paths)

    full_prompt = (
        "【全网共享长期记忆参考】\n" + system_ctx[:2000]
        + hist_str
        + att_str
        + "\n\n【当前任务指令（请用中文与清晰 Markdown 直接给出高质量可落地交付结果）】\n" + prompt
    )

    work_dir = cwd if (cwd and os.path.isdir(cwd)) else os.path.expanduser("~")
    perm_mode = os.environ.get("JVD_AGY_PERMISSION_MODE", "auto").strip().lower()

    stdin_data: Optional[bytes] = None
    if eng == "agy":
        cmd = [bin_path, "-p", full_prompt, "--output-format", "text", "--print-timeout", "240s"]
        if perm_mode == "plan":
            cmd.extend(["--mode", "plan"])
        else:
            cmd.append("--dangerously-skip-permissions")
        if cwd and os.path.isdir(cwd):
            cmd.extend(["--add-dir", cwd])
    elif eng == "claude":
        cmd = [bin_path, "-p", full_prompt, "--output-format", "text"]
        if perm_mode != "plan":
            cmd.append("--dangerously-skip-permissions")
    elif eng == "codex":
        if perm_mode != "plan":
            cmd = [bin_path, "exec", "--dangerously-bypass-approvals-and-sandbox", "-"]
        else:
            cmd = [bin_path, "exec", "-"]
        stdin_data = full_prompt.encode("utf-8")
    else:
        return (False, f"Unsupported CLI engine: {eng}", False, False)

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    # P0-1: Critical guard so local Antigravity Hook skips worker-spawned subprocesses!
    env["JVD_WORKER_SUBPROCESS"] = "1"

    try:
        popen_kwargs: Dict[str, Any] = {
            "cwd": work_dir,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "stdin": subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
            "env": env,
        }
        if os.name == "nt" and CREATE_NO_WINDOW:
            popen_kwargs["creationflags"] = CREATE_NO_WINDOW

        proc = subprocess.Popen(cmd, **popen_kwargs)
        if stdin_data is not None and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_data)
                proc.stdin.close()
            except Exception:
                pass

        out_buf: List[str] = []
        err_buf: List[str] = []
        buf_lock = threading.Lock()

        def _reader(stream, target: List[str]) -> None:
            try:
                while True:
                    chunk = stream.read(512)
                    if not chunk:
                        break
                    text = chunk.decode("utf-8", errors="replace")
                    with buf_lock:
                        target.append(text)
            except Exception:
                pass

        t_out = threading.Thread(target=_reader, args=(proc.stdout, out_buf), daemon=True)
        t_err = threading.Thread(target=_reader, args=(proc.stderr, err_buf), daemon=True)
        t_out.start()
        t_err.start()

        deadline = time.time() + 260.0
        last_sent_len = 0
        last_push = time.time()
        cancelled = False

        while proc.poll() is None:
            if cancel_evt.is_set():
                cancelled = True
                _terminate_proc(proc)
                break
            if time.time() > deadline:
                _terminate_proc(proc)
                t_out.join(timeout=2)
                t_err.join(timeout=2)
                return (False, f"{eng} execution timed out (260s)", False, False)
            now = time.time()
            if now - last_push >= 0.5:
                last_push = now
                with buf_lock:
                    cur = "".join(out_buf)
                if len(cur) > last_sent_len or (now - last_push == 0):
                    last_sent_len = len(cur)
                    if on_chunk(cur):
                        cancelled = True
                        cancel_evt.set()
                        _terminate_proc(proc)
                        break
            time.sleep(0.15)

        t_out.join(timeout=3)
        t_err.join(timeout=3)
        stdout = "".join(out_buf).strip()
        stderr = "".join(err_buf).strip()

        if cancelled:
            return (False, stdout, False, True)

        combined_lower = (stdout + "\n" + stderr).lower()
        is_quota = any(k in combined_lower for k in QUOTA_PATTERNS)
        if proc.returncode == 0 and stdout and not (is_quota and len(stdout) < 300):
            return (True, stdout, False, False)
        return (False, (stderr or stdout or f"exit code {proc.returncode}")[:1200], is_quota, False)
    except Exception as e:
        return (False, str(e), False, False)


class NodeWorker:
    def __init__(self, cfg_path: str):
        self.cfg_path = cfg_path
        self.cfg = load_config(cfg_path)
        self.node = self.cfg["node_name"]
        self.account = self.cfg.get("account_label", "")
        self.search_path = build_search_path()
        self.engines = discover_engines(self.search_path)
        self.active_jobs = 0
        self.active_lock = threading.Lock()
        self.cancel_events: Dict[str, threading.Event] = {}
        self.agy_quota_cache = 92
        self.agy_display_cache = "Antigravity CLI (agy)"
        self.agy_detail_cache: Dict[str, Any] = {}
        self.last_quota_probe = 0.0
        self.mem_ver = open(MEM_VER_FILE, "r", encoding="utf-8").read().strip() if os.path.isfile(MEM_VER_FILE) else ""
        self.synced_agents = detect_local_synced_agents()

    def refresh_capabilities(self) -> List[Dict[str, Any]]:
        now = time.time()
        if "agy" in self.engines and (now - self.last_quota_probe > 120):
            self.agy_quota_cache, self.agy_display_cache, self.agy_detail_cache = probe_agy_quota(self.engines["agy"]["bin"])
            self.last_quota_probe = now

        out = []
        with self.active_lock:
            aj = self.active_jobs
        for eid, spec in self.engines.items():
            q = self.agy_quota_cache if eid == "agy" else (100 if eid in ("ollama", "deepseek_api") else 90)
            dname = self.agy_display_cache if eid == "agy" else spec["display_name"]
            detail = self.agy_detail_cache if eid == "agy" else {}
            out.append({
                "engine": eid,
                "display_name": dname,
                "status": "online",
                "quota_pct": q,
                "quota_detail": detail,
                "active_jobs": aj,
            })
        return out

    def run_job_thread(self, job: Dict[str, Any]) -> None:
        jid = job["job_id"]
        eng_id = job.get("assigned_engine", "")
        spec = self.engines.get(eng_id)
        cancel_evt = threading.Event()
        with self.active_lock:
            self.cancel_events[jid] = cancel_evt

        steps = [f"节点 [{self.node}] 已领单 -> 启用引擎 {eng_id}", "已注入全网最新共享记忆与上下文"]
        tmp_att_dir: Optional[str] = None

        def report_progress(partial_text: str = "") -> bool:
            try:
                res = hub_post(self.cfg, "/api/worker/job-progress", {
                    "job_id": jid,
                    "steps": steps,
                    "partial_text": partial_text[:30000],
                }, timeout=6.0)
                if res.get("cancelled"):
                    cancel_evt.set()
                    return True
            except Exception:
                pass
            return cancel_evt.is_set()

        try:
            if report_progress():
                return
            if not spec:
                hub_post(self.cfg, "/api/worker/job-complete", {
                    "job_id": jid, "node": self.node, "engine": eng_id,
                    "ok": False, "quota_limited": False, "error_text": f"Engine '{eng_id}' not found on {self.node}", "steps": steps,
                })
                return

            sys_ctx = read_local_memory_snippet()
            history = job.get("history") or []
            prompt = job.get("prompt") or ""
            cwd = job.get("workspace_path") or ""
            attachments = job.get("attachments") or []

            local_att_paths: List[str] = []
            if attachments:
                steps.append(f"正在拉取 {len(attachments)} 个任务附件至本机分析…")
                report_progress()
                tmp_att_dir, local_att_paths = download_job_attachments(self.cfg, attachments)

            if cwd:
                steps.append(f"锁定目标工作区：{cwd}")
            steps.append(f"正在调用 {spec['display_name']} 流式执行任务…")
            if report_progress():
                return

            if spec["kind"] == "api":
                ok, out_txt, is_quota, cancelled = call_openai_compat_stream(spec, sys_ctx, prompt, history, report_progress)
            elif spec["kind"] == "ollama":
                ok, out_txt, is_quota, cancelled = call_ollama_stream(spec, sys_ctx, prompt, report_progress)
            else:
                ok, out_txt, is_quota, cancelled = call_cli_engine(
                    spec, sys_ctx, prompt, history, cwd, local_att_paths, cancel_evt, report_progress
                )

            if cancelled:
                steps.append("已按用户指令安全终止任务")
                hub_post(self.cfg, "/api/worker/job-complete", {
                    "job_id": jid, "node": self.node, "engine": eng_id,
                    "ok": False, "cancelled": True, "quota_limited": False,
                    "output_text": out_txt, "error_text": "任务已由用户手动终止", "steps": steps,
                })
                return

            steps.append("执行完成，已回传可审批交付结果" if ok else f"执行中断：{'触发限额熔断' if is_quota else '返回错误'}")
            hub_post(self.cfg, "/api/worker/job-complete", {
                "job_id": jid,
                "node": self.node,
                "engine": eng_id,
                "ok": ok,
                "quota_limited": is_quota,
                "output_text": out_txt if ok else "",
                "error_text": "" if ok else out_txt,
                "steps": steps,
            })
        except Exception as exc:
            try:
                hub_post(self.cfg, "/api/worker/job-complete", {
                    "job_id": jid, "node": self.node, "engine": eng_id,
                    "ok": False, "quota_limited": False, "error_text": f"Worker exception: {exc}", "steps": steps,
                })
            except Exception:
                pass
        finally:
            if tmp_att_dir:
                shutil.rmtree(tmp_att_dir, ignore_errors=True)
            with self.active_lock:
                self.active_jobs = max(0, self.active_jobs - 1)
                self.cancel_events.pop(jid, None)

    def loop(self) -> None:
        os_info = f"{platform.system()} {platform.release()}"
        max_conc = int(self.cfg.get("max_concurrent_jobs", 2))
        interval = float(self.cfg.get("poll_interval_sec", 2.5))
        log_msg(f"Started v{WORKER_VERSION} on {self.node} ({self.account}) | hub={self.cfg.get('hub_url')} | engines={list(self.engines.keys())}")

        rediscover_tick = 0
        while True:
            try:
                rediscover_tick += 1
                if rediscover_tick % 60 == 0:
                    self.search_path = build_search_path()
                    self.engines = discover_engines(self.search_path)
                    self.synced_agents = detect_local_synced_agents()

                with self.active_lock:
                    can_take = self.active_jobs < max_conc
                    running_jids = list(self.cancel_events.keys())

                resp = hub_post(self.cfg, "/api/worker/heartbeat", {
                    "node": self.node,
                    "account": self.account,
                    "os_info": os_info,
                    "worker_version": WORKER_VERSION,
                    "engines": self.refresh_capabilities(),
                    "accept_jobs": can_take,
                    "running_job_ids": running_jids,
                    "memories_version": self.mem_ver,
                    "synced_agents": self.synced_agents,
                }, timeout=8.0)

                for cjid in (resp.get("cancel_job_ids") or []):
                    with self.active_lock:
                        ev = self.cancel_events.get(cjid)
                        if ev:
                            ev.set()

                if resp.get("memories_md") and resp.get("memories_version"):
                    self.synced_agents = sync_memories_to_all_local_agents(resp["memories_version"], resp["memories_md"])
                    self.mem_ver = resp["memories_version"]

                job = resp.get("job")
                if job:
                    with self.active_lock:
                        self.active_jobs += 1
                    t = threading.Thread(target=self.run_job_thread, args=(job,), daemon=True)
                    t.start()
            except Exception as exc:
                log_msg(f"heartbeat error: {exc}")

            time.sleep(interval)


def main() -> None:
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CFG
    worker = NodeWorker(cfg_path)
    worker.loop()


if __name__ == "__main__":
    main()
