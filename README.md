# Jarvis-Dou OS (`v0.1.0`)

> **A Personal Work OS & Multi-Computer AI Staff Orchestrator.**
> Plan your day on a clean Calendar OS at the front; delegate heavy multi-machine work across all your computers, AI memberships, CLIs, and APIs at the back; approve outputs to permanently deposit them into a unified, cross-agent Long-Term Memory & Knowledge Star Graph.

[中文文档](#中文介绍) · [English Overview](#english-overview) · [Architecture](docs/ARCHITECTURE.md)

---

<a id="中文介绍"></a>
## 中文介绍

### 为什么做 Jarvis-Dou OS？
重度 AI 用户通常同时拥有多台电脑（Windows / macOS / Linux）和多种 AI 账号/会员/CLI（Antigravity、Codex、Claude Code、Kimi、WorkBuddy、DeepSeek API、Ollama 等），日常面临 4 个核心痛点：
1. **日程与重度执行割裂**：每天工作安排散落在日历里，真正干活要切好几个桌面客户端；
2. **多电脑/多账号来回切**：一个账号触发 429 限额或电脑休眠，还得手动换另一台电脑重述背景；
3. **跨工具记忆孤岛**：Antigravity、Claude Code、Codex 各自记各自的，互不知道刚刚批准过什么文件与决策；
4. **过程草稿污染知识库**：AI 生成的大量中间稿件混杂在正式结论里，真正有价值的资产难以沉淀。

**Jarvis-Dou OS** 用「**前台极简个人 OS + 幕后多机 CLI 均衡军团 + 批准即永久记忆**」彻底解决这 4 个问题：

- **① 今日与日历（主轴一 · 每日工作节奏）**：大版面月视图/本周聚焦日历，日期格内直显 AI 摘要待办与重要节点；支持浏览器 **语音记事** + 自然语言日期解析 + 资料包拖拽上传；任意待办一键派给「AI 幕僚」。
- **② ✦ AI 幕僚（主轴二 · 多机全 CLI 统一重度干活台）**：
  - 左侧聚合全部接入电脑的统一 Session 栏，中间像桌面端一样直接对话、看执行步骤与产出卡片；
  - 后台 `worker/node_agent.py` 自动发现每台电脑上的 `agy` (Antigravity CLI)、`codex`、`claude`、本地 API Key（DeepSeek / Moonshot / DashScope，**密钥绝不离开本机**）与 `ollama`；
  - 自动按实时额度（支持 `agy usage --json`）与活跃负载均匀分流；任一引擎触发 **HTTP 429 / 限额 / 超时** 自动熔断冷却 30 分钟，并无缝漂移至另一台独立账号健康节点携上下文续跑；
  - 算力池监控退居电脑端按需弹窗，手机端自动隐藏，不打扰工作心流。
- **③ 星图脉络（电脑端 OPC 个人超级公司图谱）**：将项目、人脉、已批准资产文件与活跃 AI 会话自动织网，支持按维度筛选与一键跳回关联会话。
- **④ 全部记忆（电脑级全 Agent 资料库）**：只有经你点 **「✓ 批准并沉淀记忆」** 的有效产物才会进入正式记忆库，并自动同步广播至全部电脑的 **Antigravity** (`shared-memory-auto.md`)、**Claude Code** (`~/.claude/CLAUDE.md`) 与 **Codex** (`~/.codex/AGENTS.md`)！

### 架构亮点（零外部依赖）
- **纯 Python 3.9+ 标准库**：中枢（`hub/server.py`）与节点 Worker（`worker/node_agent.py`）零第三方依赖、内存占用 < 20MB，内置 SQLite WAL 与标准 **MCP Streamable HTTP (`/mcp`)** 服务端。
- **Pull-Based 安全执行模型**：中枢无需保存任何工作电脑的 SSH 私钥；各电脑的 `node_agent.py` 通过加密内网（如 Tailscale）+ Bearer Token 主动心跳领单；本机 API Key 永不上传中枢。
- **三层容灾**：24h Linux 主力中枢 + 定时在线 SQLite 快照热备 + 私有云端 Git 容灾导出。

---

## 快速启动（Quick Start）

### 1. 启动主力中枢（Linux / macOS / Windows）
```bash
git clone https://github.com/huaspirit123/Jarvis-Dou-OS.git
cd Jarvis-Dou-OS

# 推荐绑定到 Tailscale 内网 IP 或 127.0.0.1（切勿直接无鉴权裸露公网）
export JVD_OS_HOST=127.0.0.1
export JVD_OS_PORT=8765
export JVD_OS_DB=./data/hub.db

python3 hub/server.py
```
浏览器打开 `http://127.0.0.1:8765/` 即可进入 **Jarvis-Dou OS**（首次启动会自动在 `./data/.hub_token` 生成随机 Bearer Token）。

### 2. 在任意数量的工作电脑启动节点 Worker
复制 `config.example.json` 为 `worker/client.json` 并填入你的中枢地址、Token 与节点名称，然后运行：
```bash
python3 worker/node_agent.py worker/client.json
```
Worker 会自动探测本机已安装的 `agy` / `codex` / `claude` / `ollama` 及本机环境变量中的 API Key，立即加入多机均衡调度池，并自动保持本地跨 Agent 长期记忆同步。

### 3. 接入 Antigravity MCP（可选但推荐）
在各电脑 `~/.gemini/config/mcp_config.json` 中接入：
```json
{
  "mcpServers": {
    "jarvis-dou-os": {
      "serverUrl": "http://<YOUR_HUB_IP>:8765/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_TOKEN>",
        "X-AGY-Node": "my-workstation",
        "X-AGY-Account": "account-1"
      }
    }
  }
}
```

---

<a id="english-overview"></a>
## English Overview

**Jarvis-Dou OS** is a zero-dependency, self-hosted Personal Work OS and Multi-Computer AI Agent Orchestrator built in pure Python 3 standard library + SQLite WAL + vanilla modern HTML/JS.

- **Big Calendar Front-Office**: Full month/week agenda with AI-summarized daily task pills, browser Web Speech voice capture, drag-and-drop material ingestion, and one-click delegation to your multi-machine AI staff.
- **Unified AI Staff Console**: A single desktop-grade session workbench that dispatches prompts across all your computers' local CLIs (`agy`, `codex`, `claude`, `ollama`, and local OpenAI-compatible APIs) with weighted load balancing and automatic 429 quota circuit-breaker failover.
- **Approval-Gated Shared Memory**: Only human-approved deliverables enter the canonical Knowledge Vault and OPC Star Graph, automatically propagating into Antigravity, Claude Code (`CLAUDE.md`), and Codex (`AGENTS.md`) across every connected computer.
- **Native MCP Streamable HTTP Server**: Exposes 10 built-in tools (`/mcp`) for cross-machine project progress tracking, quota handoff, and shared long-term memory.

## Roadmap
- `v0.1` (Current): Big Calendar OS, Unified Multi-Machine CLI Session Console, Pull-Based Node Worker (`agy`/`codex`/`claude`/API/`ollama`), 429 Auto-Failover, Approval-to-Memory Vault, OPC Star Graph, MCP Streamable HTTP.
- `v0.2`: Real-time token streaming over SSE, Git worktree per-session isolation & inline diff viewer, WeChat Mini-Program secure bridge.
- `v0.3`: Local semantic vector search (Ollama embeddings), automated weekly OPC retrospective digest, plugin marketplace for custom CLI adapters.

## License
[MIT](LICENSE)
