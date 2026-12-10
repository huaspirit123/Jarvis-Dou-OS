#!/usr/bin/env python3
"""
Antigravity Lifecycle Hook for Jarvis-Dou OS / agy-sync-hub v4 (SessionStart, PreInvocation, Stop).
- Automatically skips reporting when invoked inside a Worker subprocess (JVD_WORKER_SUBPROCESS=1)
  so remote headless `agy -p` executions never create ghost sessions.
- SessionStart: registers session, injects NEEDS_TAKEOVER/progress, syncs shared-memory-auto.md
- PreInvocation (invocationNum == 0 ONLY): marks session RUNNING + updates title in unified sidebar
- Stop: checkpoints Git/transcript tail; marks QUOTA_LIMIT + NEEDS_TAKEOVER on rate-limit/error
Cross-platform (Windows Python 3.12+ / macOS Python 3.9+), stdlib only, fail-open, strict UTF-8.
"""

import json
import os
import platform
import subprocess
import sys
import urllib.request
from typing import Any, Dict, List, Tuple


SYNC_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SYNC_DIR, "client.json")
MEM_VER_PATH = os.path.join(SYNC_DIR, ".mem_version")
RULES_DIR = os.path.join(os.path.dirname(SYNC_DIR), "rules")
SHARED_MEM_RULE = os.path.join(RULES_DIR, "shared-memory-auto.md")

INTERRUPT_REASONS = {
    "ERROR",
    "MAX_TOKEN_BUDGET_EXCEEDED",
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
}
QUOTA_KEYWORDS = (
    "quota",
    "rate limit",
    "rate_limit",
    "429",
    "resource_exhausted",
    "exhausted",
    "limit reached",
    "usage limit",
    "capacity",
    "overloaded",
)


def emit_json(obj: Dict[str, Any]) -> None:
    data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def load_client_config() -> Dict[str, Any]:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def run_git(cwd: str, args: List[str]) -> str:
    try:
        p = subprocess.run(
            ["git", "-C", cwd] + args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=1.2,
            check=False,
        )
        if p.returncode != 0:
            return ""
        return p.stdout.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def collect_git_info(workspace: str) -> Tuple[str, str, str, List[str]]:
    if not workspace or not os.path.isdir(workspace):
        return ("", "", "", [])
    if run_git(workspace, ["rev-parse", "--is-inside-work-tree"]) != "true":
        return ("", "", "", [])
    remote = run_git(workspace, ["remote", "get-url", "origin"])
    branch = run_git(workspace, ["rev-parse", "--abbrev-ref", "HEAD"])
    last_commit = run_git(workspace, ["log", "-1", "--pretty=format:%h %s"])
    status_out = run_git(workspace, ["status", "--short"])
    dirty = [line.strip() for line in status_out.splitlines() if line.strip()][:50]
    return (remote, branch, last_commit, dirty)


def extract_transcript_tail(transcript_path: str, max_chars: int = 1800) -> str:
    if not transcript_path or not os.path.isfile(transcript_path):
        return ""
    try:
        size = os.path.getsize(transcript_path)
        read_len = min(size, 65536)
        with open(transcript_path, "rb") as f:
            if size > read_len:
                f.seek(size - read_len)
            chunk = f.read().decode("utf-8", errors="replace")
        lines = chunk.splitlines()[-25:]
        snippets: List[str] = []
        for raw in lines:
            raw = raw.strip()
            if not raw.startswith("{"):
                continue
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            role = obj.get("role") or obj.get("type") or obj.get("stepType") or ""
            text = ""
            for k in ("text", "content", "message", "userMessage", "response", "summary"):
                val = obj.get(k)
                if isinstance(val, str) and val.strip():
                    text = val.strip()
                    break
                if isinstance(val, list):
                    parts = []
                    for item in val:
                        if isinstance(item, dict) and isinstance(item.get("text"), str):
                            parts.append(item["text"])
                        elif isinstance(item, str):
                            parts.append(item)
                    if parts:
                        text = " ".join(parts).strip()
                        break
            if text:
                snippets.append(f"[{role}] {text[:350]}")
        return "\n".join(snippets[-6:])[-max_chars:]
    except Exception:
        return ""


def post_json(cfg: Dict[str, Any], endpoint: str, payload: Dict[str, Any], timeout: float = 2.5) -> Dict[str, Any]:
    urls = []
    primary = (cfg.get("hub_url") or "").rstrip("/")
    fallback = (cfg.get("fallback_hub_url") or "").rstrip("/")
    if primary:
        urls.append(primary)
    if fallback and fallback != primary:
        urls.append(fallback)
    token = (cfg.get("token") or "").strip()
    if not urls or not token:
        return {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {token}",
        "X-AGY-Node": cfg.get("node_name", ""),
        "X-AGY-Account": cfg.get("account_label", ""),
    }
    last_err = None
    for base in urls:
        try:
            req = urllib.request.Request(f"{base}{endpoint}", data=body, method="POST", headers=headers)
            with opener.open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
    if last_err:
        raise last_err
    return {}


def get_primary_workspace(payload: Dict[str, Any]) -> str:
    wps = payload.get("workspacePaths") or []
    if isinstance(wps, list) and wps:
        return str(wps[0])
    return str(payload.get("cwd") or "")


def sync_local_memory_file(mem_ver: str, mem_md: str) -> bool:
    if not mem_ver or not mem_md:
        return False
    try:
        old_ver = open(MEM_VER_PATH, "r", encoding="utf-8").read().strip() if os.path.isfile(MEM_VER_PATH) else ""
        if old_ver == mem_ver and os.path.isfile(SHARED_MEM_RULE):
            return False
        os.makedirs(RULES_DIR, exist_ok=True)
        tmp = SHARED_MEM_RULE + ".tmp"
        with open(tmp, "wb") as f:
            f.write(mem_md.replace("\r\n", "\n").encode("utf-8"))
        os.replace(tmp, SHARED_MEM_RULE)
        with open(MEM_VER_PATH, "w", encoding="utf-8") as f:
            f.write(mem_ver)
        return True
    except Exception:
        return False


def main() -> None:
    # P0-1: Prevent worker-spawned headless CLI subprocesses from creating ghost Hook sessions!
    if os.environ.get("JVD_WORKER_SUBPROCESS") == "1":
        emit_json({})
        return

    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        hook_input = json.loads(raw) if raw.strip() else {}
    except Exception:
        emit_json({})
        return

    event = hook_input.get("hookEventName", "")

    # Fast-exit for follow-up tool rounds in PreInvocation so we NEVER slow down multi-step turns!
    if event == "PreInvocation":
        if int(hook_input.get("invocationNum", 0)) != 0:
            emit_json({})
            return

    # Extra safety guard: ignore prompts generated by legacy workers
    last_in = str(hook_input.get("lastUserInput") or "")
    if last_in.lstrip().startswith("【全网共享长期记忆参考】"):
        emit_json({})
        return

    cfg = load_client_config()
    if not cfg:
        emit_json({})
        return

    conv_id = str(hook_input.get("conversationId") or "")
    model_name = str(hook_input.get("modelName") or "")
    workspace = get_primary_workspace(hook_input)
    os_info = f"{platform.system()} {platform.release()}"

    try:
        if event == "PreInvocation":
            post_json(
                cfg,
                "/api/session-event",
                {
                    "node": cfg.get("node_name", ""),
                    "account": cfg.get("account_label", ""),
                    "conversation_id": conv_id,
                    "model_name": model_name,
                    "workspace_path": workspace,
                    "last_user_input": last_in[:400],
                    "run_state": "RUNNING",
                },
                timeout=1.5,
            )
            emit_json({})
            return

        remote, branch, last_commit, dirty = collect_git_info(workspace)

        if event == "SessionStart":
            res = post_json(
                cfg,
                "/api/session-brief",
                {
                    "node": cfg.get("node_name", ""),
                    "account": cfg.get("account_label", ""),
                    "ssh_alias": cfg.get("ssh_alias", cfg.get("node_name", "")),
                    "os_info": os_info,
                    "conversation_id": conv_id,
                    "model_name": model_name,
                    "workspace_path": workspace,
                    "git_remote": remote,
                    "git_branch": branch,
                    "include_memories_md": True,
                },
            )
            mem_ver = str(res.get("memories_version") or "")
            mem_md = str(res.get("memories_md") or "")
            updated_mem = sync_local_memory_file(mem_ver, mem_md)

            brief = (res.get("brief_text") or "").strip()
            if updated_mem and mem_md:
                brief = (brief + "\n" if brief else "") + "【四机共享记忆已同步】本地 `rules/shared-memory-auto.md` 已更新至最新版本。"
            if brief:
                emit_json({"injectSteps": [{"systemMessage": {"systemMessage": brief}}]})
                return
            emit_json({})
            return

        if event == "Stop":
            term_reason = str(hook_input.get("terminationReason") or "")
            error_text = str(hook_input.get("error") or "")
            err_lower = error_text.lower()
            is_interrupted = (term_reason in INTERRUPT_REASONS) or any(
                kw in err_lower for kw in QUOTA_KEYWORDS
            )
            transcript_tail = extract_transcript_tail(str(hook_input.get("transcriptPath") or ""))
            post_json(
                cfg,
                "/api/auto-checkpoint",
                {
                    "node": cfg.get("node_name", ""),
                    "account": cfg.get("account_label", ""),
                    "ssh_alias": cfg.get("ssh_alias", cfg.get("node_name", "")),
                    "os_info": os_info,
                    "conversation_id": conv_id,
                    "model_name": model_name,
                    "workspace_path": workspace,
                    "git_remote": remote,
                    "git_branch": branch,
                    "last_commit": last_commit,
                    "dirty_files": dirty,
                    "termination_reason": term_reason,
                    "error": error_text,
                    "last_user_input": last_in[:500],
                    "transcript_tail": transcript_tail,
                    "is_interrupted": is_interrupted,
                },
            )
            emit_json({})
            return

    except Exception as exc:
        sys.stderr.write(f"[agy-sync hook] fail-open error: {exc}\n")

    emit_json({})


if __name__ == "__main__":
    main()
