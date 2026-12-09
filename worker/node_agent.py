#!/usr/bin/env python3
"""
Jarvis-Dou OS v0.1 — Cross-Platform Node Worker Agent (worker/node_agent.py).
Runs silently on each connected computer (Windows / macOS / Linux):
1. Auto-discovers installed AI CLIs (agy, codex, claude, ollama) & local API keys (DeepSeek/Moonshot/DashScope)
   - API keys NEVER leave the local machine.
2. Periodically checks real Antigravity quota via `agy usage --json`.
3. Polls the hub for assigned jobs, executes them locally with shared memory context, reports live steps,
   and flags 429/quota errors so the hub seamlessly fails over to another computer/account.
4. Automatically syncs approved long-term memories into Antigravity, Claude Code (CLAUDE.md), and Codex (AGENTS.md).
"""

import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CFG = os.path.join(SCRIPT_DIR, "client.json")
MEM_VER_FILE = os.path.join(SCRIPT_DIR, ".worker_mem_ver")
LOG_FILE = os.path.join(SCRIPT_DIR, "worker.log")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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

QUOTA_PATTERNS = (
    "429", "quota", "rate limit", "rate_limit", "resource_exhausted",
    "too many requests", "capacity", "limit reached", "usage limit", "exhausted",
)

START_MARKER = "<!-- JARVIS-DOU-OS-MEMORY:START -->"
END_MARKER = "<!-- JARVIS-DOU-OS-MEMORY:END -->"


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

    # 1. Antigravity CLI (agy)
    agy_bin = shutil.which("agy", path=search_path)
    if agy_bin:
        found["agy"] = {"engine": "agy", "display_name": "Antigravity CLI (agy)", "bin": agy_bin, "kind": "cli"}

    # 2. Codex CLI
    codex_bin = shutil.which("codex", path=search_path)
    if codex_bin:
        found["codex"] = {"engine": "codex", "display_name": "Codex CLI", "bin": codex_bin, "kind": "cli"}

    # 3. Claude Code CLI
    claude_bin = shutil.which("claude", path=search_path)
    if claude_bin:
        found["claude"] = {"engine": "claude", "display_name": "Claude Code CLI", "bin": claude_bin, "kind": "cli"}

    # 4. Local OpenAI-compatible API keys (stay strictly local; never sent to hub!)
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

    # 5. Local Ollama
    ollama_bin = shutil.which("ollama", path=search_path)
    if ollama_bin:
        found["ollama"] = {"engine": "ollama", "display_name": "Ollama Local LLM", "bin": ollama_bin, "kind": "ollama"}

    return found


def probe_agy_quota(agy_bin: str) -> Tuple[int, str]:
    """Probe real remaining Antigravity quota via `agy usage --json`."""
    try:
        kw: Dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "timeout": 15,
        }
        if os.name == "nt" and CREATE_NO_WINDOW:
            kw["creationflags"] = CREATE_NO_WINDOW
        p = subprocess.run([agy_bin, "usage", "--json"], **kw)
        if p.returncode != 0:
            return (90, "Antigravity CLI (agy)")
        txt = p.stdout.decode("utf-8", errors="replace").strip()
        data = json.loads(txt)
        groups = (((data.get("command") or {}).get("data") or {}).get("groups")) or []
        gemini_vals: List[int] = []
        gemini_5h: Optional[int] = None
        tp_5h: Optional[int] = None
        all_vals: List[int] = []
        for g in groups:
            gname = (g.get("name") or "").lower()
            for b in (g.get("buckets") or []):
                rf = b.get("remaining_fraction")
                if rf is None:
                    continue
                pct = max(0, min(100, int(round(float(rf) * 100))))
                all_vals.append(pct)
                win = (b.get("window") or "").lower()
                if "gemini" in gname:
                    gemini_vals.append(pct)
                    if win == "5h":
                        gemini_5h = pct
                elif "claude" in gname or "gpt" in gname:
                    if win == "5h":
                        tp_5h = pct
        if gemini_vals:
            eff = min(gemini_vals)
            parts = [f"Gemini {eff}%"]
            if gemini_5h is not None and gemini_5h != eff:
                parts.append(f"5h {gemini_5h}%")
            if tp_5h is not None:
                parts.append(f"3P {tp_5h}%")
            return (eff, f"Antigravity CLI ({' · '.join(parts)})")
        if all_vals:
            eff = min(all_vals)
            return (eff, f"Antigravity CLI ({eff}%)")
        return (90, "Antigravity CLI (agy)")
    except Exception:
        return (90, "Antigravity CLI (agy)")


def sync_memories_to_all_local_agents(mem_ver: str, mem_md: str) -> None:
    if not mem_ver or not mem_md:
        return
    home = os.path.expanduser("~")
    normalized = mem_md.replace("\r\n", "\n")

    # 1. Antigravity global always-on rule
    agy_rule = os.path.join(home, ".gemini", "config", "rules", "shared-memory-auto.md")
    try:
        os.makedirs(os.path.dirname(agy_rule), exist_ok=True)
        tmp = agy_rule + ".tmp"
        with open(tmp, "wb") as f:
            f.write(normalized.encode("utf-8"))
        os.replace(tmp, agy_rule)
    except Exception:
        pass

    # Strip YAML frontmatter for Claude Code / Codex markdown injection
    body_only = re.sub(r"^---\n.*?\n---\n*", "", normalized, flags=re.S).strip()
    block = f"{START_MARKER}\n{body_only}\n{END_MARKER}\n"

    def upsert_managed_block(target_path: str) -> None:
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
        except Exception:
            pass

    # 2. Claude Code (~/.claude/CLAUDE.md) if Claude directory exists
    upsert_managed_block(os.path.join(home, ".claude", "CLAUDE.md"))
    # 3. Codex (~/.codex/AGENTS.md) if Codex directory exists
    upsert_managed_block(os.path.join(home, ".codex", "AGENTS.md"))

    try:
        with open(MEM_VER_FILE, "w", encoding="utf-8") as f:
            f.write(mem_ver)
    except Exception:
        pass


def hub_post(cfg: Dict[str, Any], path: str, payload: Dict[str, Any], timeout: float = 10.0) -> Dict[str, Any]:
    req = urllib.request.Request(
        f"{cfg['hub_url'].rstrip('/')}{path}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {cfg['token']}",
            "X-AGY-Node": cfg.get("node_name", ""),
            "X-AGY-Account": cfg.get("account_label", ""),
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def read_local_memory_snippet() -> str:
    p = os.path.join(os.path.expanduser("~"), ".gemini", "config", "rules", "shared-memory-auto.md")
    if os.path.isfile(p):
        txt = open(p, "r", encoding="utf-8", errors="replace").read()
        txt = re.sub(r"^---\n.*?\n---\n*", "", txt, flags=re.S).strip()
        return txt[:3000]
    return ""


def call_openai_compat(spec: Dict[str, Any], system_ctx: str, prompt: str, history: List[Dict[str, str]]) -> Tuple[bool, str, bool]:
    msgs = [{"role": "system", "content": "你是 Jarvis-Dou OS 的幕后 AI 幕僚，始终用简洁专业中文回复。\n\n" + system_ctx}]
    for h in history[-6:]:
        r = "assistant" if h.get("role") == "agent" else ("user" if h.get("role") == "user" else "system")
        if r in ("user", "assistant"):
            msgs.append({"role": r, "content": h.get("content", "")[:1500]})
    if not msgs or msgs[-1].get("role") != "user" or msgs[-1].get("content") != prompt:
        msgs.append({"role": "user", "content": prompt})

    body = json.dumps({"model": spec["model"], "messages": msgs, "temperature": 0.4}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        spec["url"],
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {spec['api_key']}",
        },
    )
    try:
        # Domestic Chinese APIs go direct without proxy; let default opener work
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"]
            return (True, text, False)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")[:400]
        is_q = (e.code == 429) or any(k in err_body.lower() for k in QUOTA_PATTERNS)
        return (False, f"HTTP {e.code}: {err_body}", is_q)
    except Exception as e:
        return (False, str(e), False)


def call_ollama(spec: Dict[str, Any], system_ctx: str, prompt: str) -> Tuple[bool, str, bool]:
    try:
        # Detect first installed ollama model
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=4) as r:
            tags = json.loads(r.read().decode("utf-8")).get("models") or []
        if not tags:
            return (False, "No local Ollama models installed", False)
        model = tags[0]["name"]
        body = json.dumps({"model": model, "system": system_ctx, "prompt": prompt, "stream": False}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body, method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            out = json.loads(r.read().decode("utf-8")).get("response", "")
            return (True, out, False)
    except Exception as e:
        return (False, f"Ollama error: {e}", False)


def call_cli_engine(spec: Dict[str, Any], system_ctx: str, prompt: str, history: List[Dict[str, str]], cwd: str) -> Tuple[bool, str, bool]:
    eng = spec["engine"]
    bin_path = spec["bin"]

    hist_str = ""
    if len(history) > 1:
        parts = [f"[{h['role']}] {h['content'][:600]}" for h in history[:-1][-4:]]
        hist_str = "\n\n【本会话历史上下文】\n" + "\n".join(parts)

    full_prompt = (
        "【全网共享长期记忆参考】\n" + system_ctx[:2000]
        + hist_str
        + "\n\n【当前任务指令（请用中文直接给出清晰、可落地的交付结果）】\n" + prompt
    )

    stdin_data: Optional[bytes] = None
    if eng == "agy":
        cmd = [bin_path, "-p", full_prompt, "--output-format", "text", "--print-timeout", "150s"]
    elif eng == "claude":
        cmd = [bin_path, "-p", full_prompt, "--output-format", "text"]
    elif eng == "codex":
        cmd = [bin_path, "exec", "-"]
        stdin_data = full_prompt.encode("utf-8")
    else:
        return (False, f"Unsupported CLI engine: {eng}", False)

    work_dir = cwd if (cwd and os.path.isdir(cwd)) else os.path.expanduser("~")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"

    try:
        run_kwargs: Dict[str, Any] = {
            "cwd": work_dir,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "timeout": 165,
            "env": env,
        }
        if os.name == "nt" and CREATE_NO_WINDOW:
            run_kwargs["creationflags"] = CREATE_NO_WINDOW
        if stdin_data is not None:
            run_kwargs["input"] = stdin_data
        else:
            run_kwargs["stdin"] = subprocess.DEVNULL
        p = subprocess.run(cmd, **run_kwargs)
        stdout = p.stdout.decode("utf-8", errors="replace").strip()
        stderr = p.stderr.decode("utf-8", errors="replace").strip()
        combined_lower = (stdout + "\n" + stderr).lower()
        is_quota = any(k in combined_lower for k in QUOTA_PATTERNS)
        if p.returncode == 0 and stdout and not (is_quota and len(stdout) < 300):
            return (True, stdout, False)
        return (False, (stderr or stdout or f"exit code {p.returncode}")[:800], is_quota)
    except subprocess.TimeoutExpired:
        return (False, f"{eng} execution timed out (165s)", False)
    except Exception as e:
        return (False, str(e), False)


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
        self.agy_quota_cache = 92
        self.agy_display_cache = "Antigravity CLI (agy)"
        self.last_quota_probe = 0.0
        self.mem_ver = open(MEM_VER_FILE, "r", encoding="utf-8").read().strip() if os.path.isfile(MEM_VER_FILE) else ""

    def refresh_capabilities(self) -> List[Dict[str, Any]]:
        now = time.time()
        if "agy" in self.engines and (now - self.last_quota_probe > 120):
            self.agy_quota_cache, self.agy_display_cache = probe_agy_quota(self.engines["agy"]["bin"])
            self.last_quota_probe = now

        out = []
        with self.active_lock:
            aj = self.active_jobs
        for eid, spec in self.engines.items():
            q = self.agy_quota_cache if eid == "agy" else (100 if eid in ("ollama", "deepseek_api") else 90)
            dname = self.agy_display_cache if eid == "agy" else spec["display_name"]
            out.append({
                "engine": eid,
                "display_name": dname,
                "status": "online",
                "quota_pct": q,
                "active_jobs": aj,
            })
        return out

    def run_job_thread(self, job: Dict[str, Any]) -> None:
        jid = job["job_id"]
        eng_id = job.get("assigned_engine", "")
        spec = self.engines.get(eng_id)
        steps = [f"节点 [{self.node}] 已领单 -> 启用引擎 {eng_id}", "已注入全网最新共享记忆与上下文"]

        try:
            hub_post(self.cfg, "/api/worker/job-progress", {"job_id": jid, "steps": steps})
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

            steps.append(f"正在调用 {spec['display_name']} 执行任务…")
            hub_post(self.cfg, "/api/worker/job-progress", {"job_id": jid, "steps": steps})

            if spec["kind"] == "api":
                ok, out_txt, is_quota = call_openai_compat(spec, sys_ctx, prompt, history)
            elif spec["kind"] == "ollama":
                ok, out_txt, is_quota = call_ollama(spec, sys_ctx, prompt)
            else:
                ok, out_txt, is_quota = call_cli_engine(spec, sys_ctx, prompt, history, cwd)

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
            with self.active_lock:
                self.active_jobs = max(0, self.active_jobs - 1)

    def loop(self) -> None:
        os_info = f"{platform.system()} {platform.release()}"
        max_conc = int(self.cfg.get("max_concurrent_jobs", 2))
        interval = float(self.cfg.get("poll_interval_sec", 3.5))
        log_msg(f"Started on {self.node} ({self.account}) | discovered engines: {list(self.engines.keys())}")

        rediscover_tick = 0
        while True:
            try:
                rediscover_tick += 1
                if rediscover_tick % 60 == 0:
                    self.search_path = build_search_path()
                    self.engines = discover_engines(self.search_path)

                with self.active_lock:
                    can_take = self.active_jobs < max_conc

                resp = hub_post(self.cfg, "/api/worker/heartbeat", {
                    "node": self.node,
                    "account": self.account,
                    "os_info": os_info,
                    "engines": self.refresh_capabilities(),
                    "accept_jobs": can_take,
                    "memories_version": self.mem_ver,
                }, timeout=8.0)

                if resp.get("memories_md") and resp.get("memories_version"):
                    sync_memories_to_all_local_agents(resp["memories_version"], resp["memories_md"])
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
