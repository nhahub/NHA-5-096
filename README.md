# Nexus B2B — Autonomous B2B Lead Generation (AI SDR)
#

**Digital Egypt Pioneers Initiative (DEPI)** · Track: **Agentic AI Engineering** · Group code: **ALX5_AIS7_S1** ·
Project repo code: **NHA-5-096**

**Supervised by:** Eng. Mohamed El Mesawy

**Team:** Nadeem Hassan (Team Leader) · Moamen Talaat · Nader Ahmed · Ahmed Mohamed Gaber

**Live application:** <https://nexusb2b.app/>

or scan the QR code to take you to the website

<img src="qr-code.png" alt="QR code" width="250">

**Full documentation:** [`Documentation/Nexus-B2B-Project-Documentation.pdf`](Documentation/Nexus-B2B-Project-Documentation.pdf)
(Word version in the same folder)

---

Nexus B2B is an AI sales-development agent for Egyptian B2B businesses. A non-technical owner uploads a few files
about the business and answers a short onboarding form. The agent then runs the lead-generation cycle every day:
it builds an Ideal Customer Profile, finds matching businesses on Google Maps (Places API), scores them with a
reason for every decision, finds a reachable mobile number, writes a personalized WhatsApp message in Egyptian
Arabic for the owner to approve, holds the conversation, classifies every reply, escalates hot leads, answers
WhatsApp calls with a voice agent, and records everything in a built-in CRM with reports.

## Repository contents (DEPI deliverables)

| DEPI deliverable | Where |
|---|---|
| Project Planning & Management | [`Project Planning and Management.docx`](Project%20Planning%20and%20Management.docx) and Section 1 of the documentation |
| Project Documentation (Literature Review, Requirements, System Analysis & Design, Implementation, Testing, Final Reports) | [`Documentation/`](Documentation) — PDF and Word |
| Diagrams (use case, architecture, ERD, DFD, sequence, activity, state, class, component, deployment, Gantt) | [`Documentation/Diagrams/`](Documentation/Diagrams) (PNG + Mermaid/SVG source) |
| Database (schema + ERD) | [`Database/`](Database) |
| Designs & Templates used | [`Designs & Templates/`](Designs%20%26%20Templates) |
| Source Code | [`Source Code/`](Source%20Code) |
| Implementation (deployed app) | <https://nexusb2b.app/> |
| Project Presentation | [`Presentation.pptx`](Presentation.pptx) |
| Infographic | [`Infographic Image.png`](Infographic%20Image.png), [`Infographic PDF.pdf`](Infographic%20PDF.pdf) |

## Tech stack

| Area | Technology |
|---|---|
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, TanStack Query |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic |
| Jobs | arq on Redis 7 (cron in Africa/Cairo time) |
| Database | PostgreSQL 16 |
| AI | Provider-neutral LLM adapter (OpenAI-compatible), SMART/FAST model tiers, Gemini Live for voice |
| Voice | Node.js voice-bridge: WhatsApp calls, RNNoise noise suppression, Silero VAD |
| Integrations | Google Places API (New), WhatsApp Cloud API, WAHA (QR-linked WhatsApp), Auth0 (optional) |
| DevOps | Docker Compose, GitHub Actions CI/CD, nginx |

## Run it locally

Requirements: Docker Desktop, [uv](https://docs.astral.sh/uv/) (installs Python 3.12), Node.js 22+, Git.

```bash
git clone https://github.com/nhahub/NHA-5-096.git
cd "NHA-5-096/Source Code"
cp .env.example .env              # mock adapters + mock LLM by default: no API keys needed
docker compose up -d db redis

cd backend
uv sync
uv run poe migrate
uv run poe api                    # http://localhost:8000/docs  (OpenAPI docs)
uv run poe worker                 # in a second terminal
uv run poe seed-demo              # optional: demo workspace with fictional data

cd ../frontend
npm install
npm run dev                       # http://localhost:3000
```

Configuration: every setting is an environment variable documented in `Source Code/.env.example`. Real keys are
never committed. More detail: `Source Code/README.md`, `Source Code/docs/ARCHITECTURE.md`,
`Source Code/docs/CONTRACTS.md`.

## Quality

- Backend: 55 test files (pytest), ruff, mypy. Frontend: ESLint, TypeScript, Vitest. Voice-bridge: node tests.
- AI evaluation suites: ICP, lead scoring, message quality, reply classification, reply safety.
- Every change went through a pull request with review and a green CI gate.
