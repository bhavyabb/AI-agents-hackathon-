# ⬡ HiveOps

**Enterprise AI Incident Resolution**
*Every incident. Every trace. One hive.*

[hiveops.us](https://hiveops.us)

---

## Subconscious × Natoma integration

Production incident response is still a Slack-tab-juggling exercise: an alert fires, an oncall engineer pivots between Datadog, GitHub, the deploy log, Linear, and a half-remembered playbook in Notion, and every minute spent context-switching is a minute the customer sees 5xx. HiveOps flattens that stack into one agent flow with a human still in the loop on the actual fix.

**Recent integration work** — the agent skeleton was already in place; we swapped out the two surfaces that decide whether HiveOps is a slide deck or a real product:

- **Brain →** every LLM call now routes through **Subconscious** (`api.subconscious.dev/v1`, OpenAI-compatible) using the `subconscious/tim-qwen3.6-27b` model. One swap, zero changes at the agent layer.
- **Hands →** the previously-mocked tool surface (`get_recent_deployments`, ticket filing, status notification) is now wired through **Natoma's MCP gateway**. GitHub, Linear, and Slack each get a Natoma MCP URL+key pair in `.env`; HiveOps speaks plain-HTTP MCP JSON-RPC to them — no LangChain. When a Natoma MCP isn't configured, that tool transparently falls back to its mock, so a fresh clone still demos end-to-end.

The 5-agent pipeline (Triage → Root Cause → Remediation → Verification → Reviewer Summary), the memory bank, and the frontend dossier UI are all unchanged — Subconscious is the brain, Natoma is the hands, HiveOps is the body.

### Quickstart

```bash
git clone https://github.com/aumghelani/HiveOps.git
cd HiveOps/ops-agent
npm run install:all   # sets up .venv, installs Python + npm deps
cp backend/.env.example backend/.env    # paste your SUBCONSCIOUS_API_KEY
npm run dev           # backend on :8000, frontend on :5173
```

Drop a Natoma MCP pair into `backend/.env` to light up real GitHub commits, Linear tickets, and Slack posts in the dossier:

```env
NATOMA_MCP_GITHUB_URL=https://github.mcp.natoma.app/v2/user/my-connections/mcp
NATOMA_MCP_GITHUB_KEY=...
NATOMA_MCP_LINEAR_URL=...
NATOMA_MCP_LINEAR_KEY=...
NATOMA_MCP_SLACK_URL=...
NATOMA_MCP_SLACK_KEY=...
```

### Next steps

- **AWS / CloudWatch MCP** for real log ingestion in the Root Cause agent (today we still synthesize `search_logs` results — Natoma's AWS MCP is the clean drop-in).
- **PagerDuty webhook** as the incident trigger, replacing the manual `/api/incidents/webhook` POST. End-to-end: PagerDuty fires → HiveOps investigates → Linear ticket + Slack thread + sandbox-verified fix waiting for approval, all under a minute.
- **Multi-tenant memory** — today the memory bank is a single shared scope. Tenant-isolated stages 1/2/3 in Hex (or Postgres + pgvector) so HiveOps can be the incident response layer for multiple platform teams without cross-contaminating playbooks.

![WhatsApp Image 2026-03-29 at 8 54 10 AM](https://github.com/user-attachments/assets/adb215fe-6511-4d30-af96-a77c589b8dbc)
<img width="1115" height="723" alt="Screenshot 2026-03-29 092042" src="https://github.com/user-attachments/assets/def8d5a2-db37-44dd-a3b8-0fd519a81eca" />
![WhatsApp Image 2026-03-29 at 8 54 38 AM](https://github.com/user-attachments/assets/a1213ce5-34b0-4bbf-b902-19b11f928965)

---

## What is HiveOps?

HiveOps is an AI-powered incident resolution platform that automatically investigates, diagnoses, and proposes fixes for production incidents — with a human always in the loop before any action is taken.

When an incident arrives, HiveOps deploys a swarm of specialized AI agents that work in sequence — triage, root cause analysis, remediation planning, sandbox verification — then assembles an evidence dossier for human review. Every resolved incident enriches the memory bank, making the system smarter over time.

## How It Works

```
Incident arrives → Triage Agent classifies severity + causal signature
                 → Root Cause Agent scans logs, deployments, config diffs
                 → Remediation Agent matches playbook, proposes fix
                 → Verification Agent tests fix in sandbox
                 → Evidence Dossier presented to human reviewer
                 → Human approves → Fix deployed → Memory bank updated
```

## Key Features

### AI Agent Pipeline
- **5 specialized agents** run sequentially per incident: Triage → Root Cause → Remediation → Verification → Reviewer Summary
- Each agent produces structured output with confidence scores
- Low-confidence results automatically escalate to stronger models
- Full audit trail of every agent decision

### Structured Memory Bank
- **No RAG** — uses structured pattern matching by causal signature and service name
- 4-stage progressive disclosure: count → headlines → timeline → full resolution path
- Every resolved incident becomes a pattern for future matching
- Playbook store with reusable fix recipes and success rates

### Evidence Dossier
- 3-level progressive disclosure for human reviewers
- Sandbox diff panel showing before/after state
- Risk assessment with factor breakdown
- Memory references to similar past incidents
- One-click approve / reject / request revision

### QueenBee AI Assistant
- Context-aware chatbot powered by Lava API
- Automatically knows which incident you're viewing
- Quick action chips and `/slash` commands
- Smart fallback when API is unavailable

### Gmail-Style Split View
- Click an incident tile → detail panel slides in on the right
- Color-coded tiles: green (resolved), amber (awaiting approval), blue (investigating), red (rejected)
- Full incident detail without leaving the list

### 7 Demo Scenarios
Pre-built incident scenarios covering real-world failure modes:
- Payment API 500 errors (DB pool exhaustion)
- Auth service JWT failures (config regression)
- Order service OOM kill loop
- Search returning empty results (stale index)
- VPN gateway failure
- Billing engine overcharging
- Notification queue backlog

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 18 · TypeScript · Vite · Tailwind CSS v4 · Framer Motion |
| State | Zustand (UI) · React Query (data fetching + polling) |
| Backend | Python 3.11 · FastAPI · uvicorn (async) |
| LLM Gateway | Lava API → Claude (Sonnet / Haiku) |
| Memory | Hex API (structured SQL) · Supabase (Postgres) |
| Realtime | WebSocket · Server-Sent Events |
| Deployment | Vercel (frontend) · Render (backend) · GoDaddy (domain) |

## Quick Start

```bash
# Prerequisites: Node.js 18+, Python 3.11+

# Clone and install
git clone https://github.com/aumghelani/HiveOps.git
cd HiveOps/ops-agent
npm run install:all

# Run both servers
npm run dev
```

This starts:
- **Backend** → http://localhost:8000 (FastAPI, hot reload)
- **Frontend** → http://localhost:5173 (Vite, hot reload)

Open http://localhost:5173 → click **Trigger Demo** → watch agents resolve an incident live.

## Project Structure

```
ops-agent/
├── backend/                 Python FastAPI backend
│   ├── app/
│   │   ├── api/routes/      18 REST + WS + SSE endpoints
│   │   ├── agents/          6 AI agents (triage, RCA, remediation, etc.)
│   │   ├── memory/          Hex client + progressive disclosure loader
│   │   ├── sandbox/         Mocked infrastructure simulation
│   │   └── schemas/         26 Pydantic models
│   └── requirements.txt
├── frontend/                React + TypeScript frontend
│   ├── src/
│   │   ├── components/      Hive dot system, EvidenceDossier, QueenBee, etc.
│   │   ├── pages/           5 pages with split view
│   │   ├── hooks/           React Query + WebSocket hooks
│   │   └── api/             Axios client with env-based URL
│   └── vercel.json
└── docs/                    Architecture, schema, decisions, error log
```

## Architecture

```
┌───────────┐     ┌───────────┐     ┌────────────┐
│  Vercel   │────▶│  Render   │────▶│  Lava API  │
│ (React)   │     │ (FastAPI) │     │  (Claude)  │
│hiveops.us │     │           │────▶│  Hex API   │
└───────────┘     │           │────▶│  Supabase  │
                  └───────────┘     └────────────┘
```

See [docs/ARCHITECTURE.md](ops-agent/docs/ARCHITECTURE.md) for detailed system diagrams and data flows.

## Design Principles

1. **Human-in-the-loop** — agents propose, humans approve, never auto-execute
2. **Structured matching** — causal signatures over embeddings, interpretable over magical
3. **Progressive disclosure** — show the right detail at the right time
4. **Graceful degradation** — works with mock data when any external service is down
5. **Full audit trail** — every agent step logged for compliance
6. **Memory compounds** — every resolution makes the system smarter

## Environment Variables

The backend runs in **demo mode** (in-memory, mock data) with no configuration needed. For full functionality:

| Variable | Purpose |
|----------|---------|
| `LAVA_API_KEY` | LLM gateway for agent reasoning + QueenBee |
| `SUPABASE_URL` / `SUPABASE_KEY` | Persistent database |
| `HEX_API_TOKEN` | Structured memory queries |
| `VITE_API_URL` | Frontend → backend URL (production) |

See [docs/ENV.md](ops-agent/docs/ENV.md) for the full list.

## License

MIT

