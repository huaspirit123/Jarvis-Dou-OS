# Jarvis-Dou OS Architecture

## System Overview

```mermaid
flowchart TB
    User["User Browser / Mobile\n(Calendar · AI Staff · OPC Graph · Memory Vault)"]
    Hub["Jarvis-Dou OS Hub (hub/server.py)\nSQLite WAL · Weighted Scheduler · MCP /mcp"]

    subgraph Fleet["Multi-Computer Worker Fleet (Pull-Based over Private LAN / Tailscale)"]
        N1["Computer A (node_agent.py)\nagy · codex · claude"]
        N2["Computer B (node_agent.py)\nagy · claude · DeepSeek/Qwen API · ollama"]
        N3["Computer C (node_agent.py)\nagy · codex · claude · ollama"]
        N4["Computer D (node_agent.py)\nagy (Independent Quota Bucket)"]
    end

    User <-->|"HTTP JSON"| Hub
    N1 <-->|"Bearer Auth Heartbeat + Job Pull"| Hub
    N2 <-->|"Bearer Auth Heartbeat + Job Pull"| Hub
    N3 <-->|"Bearer Auth Heartbeat + Job Pull"| Hub
    N4 <-->|"Bearer Auth Heartbeat + Job Pull"| Hub
```

## Key Design Decisions

1. **Zero-Credential Exposure**:
   - The central hub never stores SSH private keys to worker computers and never collects worker LLM API keys.
   - Each `node_agent.py` invokes local CLIs (`agy`, `codex`, `claude`, `ollama`) or local environment API keys strictly on the local host and returns only the task progress and final output.
2. **Quota-Aware Weighted Load Balancing & Failover**:
   - Score formula per `(node, engine)`: `quota_pct - (active_jobs * 25) + engine_tier_bonus + independent_account_bonus`.
   - When a worker reports HTTP 429 / quota exhaustion, the hub puts `(node, engine)` into a 30-minute circuit-breaker cooldown and automatically requeues the job (with recent session history) onto the highest-scoring independent account node.
3. **Approval-Gated Memory Hygiene**:
   - Draft outputs remain in `session_turns` / `calendar_events (PENDING)`.
   - Only after explicit approval (`POST /api/os/approve`) does the deliverable enter the `memories` table, spawn a node in `graph_nodes`, and increment `memories_version` so all workers update local agent memory files (`shared-memory-auto.md`, `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`) within seconds.
