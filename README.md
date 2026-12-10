# Jarvis-Dou OS (`v0.2.0`)

> **A Personal Work OS & Multi-Computer AI Staff Orchestrator.**
> Plan your day on a clean Calendar OS at the front; delegate heavy multi-machine work with real-time streaming across all your computers, AI memberships, CLIs, and APIs at the back; approve outputs to permanently deposit them into a unified, cross-agent Long-Term Memory & interactive OPC Star Graph.

[中文文档](#中文介绍) · [English Overview](#english-overview) · [Architecture](docs/ARCHITECTURE.md)

---

<a id="中文介绍"></a>
## 中文介绍

### v0.2.0 核心能力升级
- **① 今日与日历（日程指挥台）**：
  - 智能中文自然语言解析（支持 `明天/后天/下周三/12月18日` + 时间段 `15:00` 提取 + 自动清洗冗余前缀 + 地点/人脉识别）；
  - 完整日程编辑弹窗、鼠标拖拽胶囊跨天改期、5 秒软删除撤销（Top-Center 顶部居中防遮挡 Toast）；
  - 重度资料上传真实解析（原生支持 **PDF / DOCX / XLSX / PPTX / MD / TXT / CSV / VCF**，且支持远程电脑 Worker 带鉴权拉取原文件）；
  - 派单确认弹窗（可补充指令、指定引擎/目标电脑/代码仓，支持静默后台派发）；HTTPS 部署下直接解锁手机与桌面浏览器原生语音记事。
- **② ✦ AI 幕僚（实时流式多机桌面工作台）**：
  - **实时 SSE 流式推送**（`/api/os/stream`）+ 增量 DOM 局部更新（彻底告别全量重绘抢滚动条、打断复制与丢焦点）；
  - 自包含安全 Markdown 渲染 + 语法高亮代码块 + 一键复制 + 自适应高度 `<textarea>`（`Enter` 发送、`Shift+Enter` 换行、草稿持久化）；
  - 支持指定 **目标电脑 + 项目代码仓库工作区**、**随时中止生成（Abort）**、**一键换节点/切 DeepSeek 重跑**、**多引擎并行会诊（Arena）** 与会话置顶/重命名/归档/删除；
  - 内置 `JVD_WORKER_SUBPROCESS=1` 隔离守卫，彻底根除无头 CLI 触发本地 Hook 产生幽灵会话的顽疾；支持全自动权限模式或只读 `plan` 模式配置。
- **③ 星图脉络（交互式力导向 OPC 图谱）**：
  - 全视口自适应物理力导向画布，支持滚轮缩放、拖拽平移、节点拖拽并自动保存坐标、碰撞避让防重叠；
  - 完整增删改节点（人脉/项目/客户/批准资产）与手动连线，右侧实时联动聚合该节点的历史日历、AI 会话与共享记忆。
- **④ 全部记忆 & 全局 `Ctrl+K` Spotlight 检索**：
  - 完整新建/编辑/标签筛选/置顶/软删撤销 + Markdown 渲染；
  - 顶部 **Agent 自动注入槽位配额仪表盘**（字节占用率可视化，明确区分「常驻注入」与「归档检索」）；
  - 底部 **真实四机同步回执**（实时校验各节点 Worker 上报的 `memories_version` 与覆盖 Agent 列表）；
  - `Ctrl+K` / `Cmd+K` 全局悬浮命令面板，跨日历/会话/星图/记忆秒级直达。
- **⑤ 公网 HTTPS 强鉴权、网络韧性与移动端原生体验**：
  - 内置防爆破 Web 登录解锁页（HMAC-SHA256 签名 `HttpOnly` Cookie 30 天免登 + `X-Robots-Tag: noindex`）；
  - 前端 SWR `localStorage` 离线缓存秒开 + 8 秒超时断连重连提示条，弱网永不黑屏；
  - 移动端（`390×844`）底部 4-Tab 导航 + 紧凑圆点月历首屏议程 + 微信式 Master-Detail 双层聊天视图。

---

## 快速启动（Quick Start）

### 1. 启动主力中枢（纯 Python 3.9+ 标准库，零 pip 依赖）
```bash
git clone https://github.com/huaspirit123/Jarvis-Dou-OS.git
cd Jarvis-Dou-OS

# 本地/私有内网启动（默认免 Web 登录）
export JVD_OS_HOST=127.0.0.1
export JVD_OS_PORT=8765
export JVD_OS_DB=./data/hub.db
python3 hub/server.py

# 公网 HTTPS 反代部署（强烈建议开启强鉴权 + 独立访问口令）
export JVD_OS_REQUIRE_WEB_AUTH=1
export JVD_OS_WEB_PASS="your-strong-passcode"
python3 hub/server.py
```
前端所有 API 均采用相对路径，既可直接挂载根路径 `/`，也可挂载在任意 Nginx HTTPS 子路径（如 `/os/`，请关闭 `proxy_buffering` 以启用 SSE 实时流式输出）。

### 2. 在工作电脑启动节点 Worker
复制 `config.example.json` 为 `worker/client.json` 并填入中枢地址（可选 `fallback_hub_url` 热备地址）、Token 与节点名称：
```bash
python3 worker/node_agent.py worker/client.json
```
可通过环境变量 `JVD_AGY_PERMISSION_MODE=auto|plan` 控制远程 CLI 权限模式（默认 `auto` 放行工具权限，适合私有可信机器；设为 `plan` 切换为只读安全模式）。

### 3. 接入 Antigravity MCP（可选）
```json
{
  "mcpServers": {
    "jarvis-dou-os": {
      "serverUrl": "https://<YOUR_HUB_DOMAIN>/os/mcp",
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

**Jarvis-Dou OS v0.2** is a zero-dependency, self-hosted Personal Work OS and Multi-Computer AI Agent Orchestrator built in pure Python 3.9+ standard library + SQLite WAL + vanilla HTML/JS.

- **Calendar Command Desk**: Natural-language schedule parsing, drag-and-drop rescheduling, real PDF/DOCX/XLSX/PPTX extraction, 5-second Undo deletion, and delegation confirmation modals.
- **Streaming AI Staff Console**: Real-time SSE token streaming (`/api/os/stream`), Markdown + syntax-highlighted code blocks, target machine & workspace binding, live task cancellation (Abort), Multi-Node Arena comparison, and 429 automatic quota failover.
- **Interactive Force-Directed OPC Graph**: Pan/zoom/drag canvas with full CRUD for people, projects, clients, and approved assets plus live cross-linked history.
- **Auditable Cross-Agent Memory Vault**: Context-budget meter, real per-node sync receipts (`Antigravity`, `Claude Code`, `Codex`), and `Ctrl+K` Spotlight search.
- **Public-Safe Auth & Mobile-First UX**: Signed HttpOnly cookie login gate, SWR offline cache with reconnection banner, bottom 4-Tab mobile navigation, and Master-Detail chat layout.

## License
[MIT](LICENSE)
