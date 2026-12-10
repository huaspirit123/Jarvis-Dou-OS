# Jarvis-Dou OS v0.2 Architecture

## System Overview

```mermaid
flowchart TB
    User["User Browser / Mobile (HTTPS + Signed Cookie Auth)\nCalendar · Streaming AI Staff · Force Graph · Memory Vault"]
    Nginx["Reverse Proxy (TLS 1.3 + SSE No-Buffering + /os/)"]
    Hub["Jarvis-Dou OS v0.2 Hub (hub/server.py)\nSQLite WAL · SSE Broker · Weighted Scheduler · MCP /mcp"]

    subgraph Fleet["Multi-Computer Worker Fleet (Pull-Based HTTPS + Fallback Standby)"]
        N1["Computer A (node_agent.py)\nagy · codex · claude"]
        N2["Computer B (node_agent.py)\nagy · claude · DeepSeek/Kimi/Qwen API · ollama"]
        N3["Computer C (node_agent.py)\nagy · codex · claude · ollama"]
        N4["Computer D (node_agent.py)\nagy (Independent Quota Bucket)"]
    end

    User <-->|"HTTPS + SSE (/api/os/stream)"| Nginx
    Nginx <-->|"HTTP/1.1 Keep-Alive"| Hub
    N1 <-->|"Bearer Auth Heartbeat + Live Chunks"| Nginx
    N2 <-->|"Bearer Auth Heartbeat + Live Chunks"| Nginx
    N3 <-->|"Bearer Auth Heartbeat + Live Chunks"| Nginx
    N4 <-->|"Bearer Auth Heartbeat + Live Chunks"| Nginx
```

## Key Design Decisions (v0.2)

1. **Zero-Credential Exposure & Public HTTPS Hardening**:
   - The central hub never stores SSH private keys to worker computers and never collects worker LLM API keys.
   - When deployed behind a public HTTPS reverse proxy (`JVD_OS_REQUIRE_WEB_AUTH=1`), the Web UI is protected by a rate-limited passcode/token login gate issuing HMAC-SHA256 signed `HttpOnly; SameSite=Lax; Secure` cookies alongside `X-Robots-Tag: noindex, nofollow`.
2. **Real-Time SSE Streaming & Incremental UI Patching**:
   - Workers stream incremental CLI stdout and OpenAI-compatible SSE chunks every ~450ms via `/api/worker/job-progress`, which broadcasts `job_chunk` events over `/api/os/stream` without full DOM rebuilds, preserving scroll position, text selection, and drafts.
   - Cancellation (`POST /api/os/jobs/<id>/cancel`) propagates via both `job-progress` responses and `heartbeat` (`cancel_job_ids`) to terminate remote processes cleanly.
3. **Subprocess Hook Isolation (`JVD_WORKER_SUBPROCESS=1`)**:
   - Workers inject `JVD_WORKER_SUBPROCESS=1` into all spawned CLI subprocesses so local IDE lifecycle hooks (`worker/hook_sync.py`) silently exit, eliminating ghost sessions and stale `RUNNING` badges.
4. **Quota-Aware Weighted Load Balancing, Failover & Multi-Node Arena**:
   - Score formula per `(node, engine)`: `quota_pct - (active_jobs * 25) + engine_tier_bonus + independent_account_bonus`.
   - Supports explicit target-node & workspace binding, HTTP 429 30-minute circuit-breaker failover, and concurrent Multi-Node Arena comparison.
5. **Auditable Approval-Gated Shared Memory**:
   - Draft outputs remain in `session_turns` / `calendar_events (PENDING)`. Only human-approved deliverables enter the `memories` table, spawn nodes in `graph_nodes`, and propagate into `shared-memory-auto.md`, `~/.claude/CLAUDE.md`, and `~/.codex/AGENTS.md` with real per-node version receipts and a visible Context Budget Meter.
