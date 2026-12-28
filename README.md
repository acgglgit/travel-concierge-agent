# VoyageCraft — AI Travel Concierge Agent (Google ADK)

> **Synthetic Demo Notice:** VoyageCraft is a **100% synthetic** reference implementation built for the **Concierge Agents** track using the open-source [Google Agent Development Kit (ADK)](https://google.github.io/adk-docs/). All airlines, flights, boutique hotels, weather norms, and reservations are fictional demo data. No real credentials, payment instruments, or personal data are stored or processed.

---

## Problem & Solution

**Problem:** Planning a multi-day trip requires juggling flights, boutique lodging, seasonal weather, dining/accessibility preferences, and strict budgets—while preventing hallucinated prices, protecting traveler PII, and ensuring an agent never spends money without explicit human approval.

**Solution:** **VoyageCraft** is a modular, production-grade multi-agent travel concierge built with **Google ADK (Python)**. Instead of a monolithic prompt, it coordinates specialized sub-agents across Parallel, Sequential, and Critic-Loop workflows, routes lightweight lookups to **Gemini 2.5 Flash** and complex multi-constraint synthesis/critique to **Gemini 2.5 Pro**, enforces **Human-in-the-Loop (HITL)** checkpoints before every booking or cancellation, scrubs PII across logging and persistent memory, and ships with automated evaluations, OpenTelemetry distributed tracing, Terraform IaC, and GitHub Actions CI/CD.

---

## Multi-Agent Architecture

```mermaid
flowchart TD
    U[Traveler Query] --> APP[ADK App Container<br/>EventsCompactionConfig + ContextCacheConfig + ResumabilityConfig]
    APP --> PLG[App-Level Plugins<br/>1. PolicyAndGuardrailsPlugin Model Armor + Injection/PII<br/>2. ObservabilityAndAuditPlugin Intent vs Outcome + OTel<br/>3. AsyncMemoryPlugin Non-Blocking Consolidation]
    PLG --> COORD[voyagecraft_coordinator<br/>LlmAgent · Gemini Flash · PreloadMemoryTool]

    COORD --> MEM[(PersistentPreferenceVectorStore<br/>SQLite + Vertex AI Memory Bank)]
    COORD --> PIPE[trip_planning_pipeline<br/>SequentialAgent]
    COORD --> BOOK[booking_concierge_agent<br/>LlmAgent · Gemini Flash]

    subgraph PIPE_BOX [Stage 1: Parallel Research — Gemini Flash]
        PAR[parallel_travel_research<br/>ParallelAgent]
        PAR --> FLT[flight_research_agent]
        PAR --> HTL[hotel_research_agent]
        PAR --> WTH[destination_advisory_agent]
    end

    PIPE --> PAR
    PAR --> LOOP

    subgraph LOOP_BOX [Stage 2: Synthesis & Self-Eval Critic — Gemini Pro]
        LOOP[itinerary_synthesis_loop<br/>LoopAgent · max_iterations=2]
        LOOP --> ARCH[itinerary_architect_agent<br/>calculate_trip_budget_breakdown]
        ARCH --> CRIT[itinerary_quality_critic_agent<br/>output_schema=ItineraryEvaluationReport]
        CRIT --> GATE[critic_approval_gate<br/>BaseAgent · EventActions escalate=True]
    end

    BOOK --> HITL{ToolContext.request_confirmation<br/>Mandatory Human Approval Gate}
    HITL -->|Approved| LEDGER[(Synthetic Reservation Ledger)]
    HITL -->|Declined| ABORT[Aborted Safely · $0 Charged]
```

---

## AgentOps Rubric Traceability Matrix

| Category | Criteria | Implementation Evidence |
| :--- | :--- | :--- |
| **1. Tool & Interface Design** | **Comprehensive Tool Docstrings** | Google-style docstrings with explicit usage boundaries, `Args`, and `Returns` on all 9 tools in `travel_concierge/tools/` |
| | **Descriptive Naming** | Verb-first specific tools: `search_available_flights`, `search_boutique_hotels`, `fetch_destination_weather_advisory`, `calculate_trip_budget_breakdown`, `retrieve_traveler_preference_profile`, `save_traveler_preference_note`, `confirm_and_book_flight_reservation`, `confirm_and_book_hotel_reservation`, `cancel_confirmed_travel_reservation` |
| | **Explicit JSON Schemas** | Strict Pydantic v2 models (`ConfigDict(extra="forbid")`, validators, `model_json_schema()`) in `travel_concierge/schemas/models.py` + `output_schema=ItineraryEvaluationReport` on critic agent |
| | **Guided Error Handling** | Every tool catches validation/domain failures and returns `ToolErrorResponse` (`error_code`, `recovery_instructions`, `retryable`, `suggested_next_action`), backed by plugin `on_tool_error_callback` |
| **2. Context & Memory** | **Robust System Instructions** | Modular operational constitution (persona, budget heuristics, zero-fabrication, HITL, PII rules) in `travel_concierge/prompts/constitution.py` |
| | **History Compaction** | ADK `EventsCompactionConfig` + `ContextCacheConfig` on `App` (`travel_concierge/agent.py`) plus token-budget `SlidingWindowHistoryCompactor` (`travel_concierge/memory/compaction.py`) |
| | **Persistent Session State** | `DatabaseSessionService` (`sqlite+aiosqlite`) / `VertexAiSessionService` + `VertexAiMemoryBankService` factory (`travel_concierge/memory/session_factory.py`), `PreloadMemoryTool`, and persistent SQLite cosine-similarity `PersistentPreferenceVectorStore` (`travel_concierge/memory/vector_store.py`) |
| | **Async Memory Operations** | Non-blocking background `asyncio.create_task` memory extraction & `add_session_to_memory` in `AsyncMemoryConsolidationManager` (`travel_concierge/memory/async_memory_manager.py`) triggered via `AsyncMemoryPlugin` |
| **3. Orchestration & Logic** | **Multi-Agent Patterns** | Root Coordinator + `SequentialAgent` + `ParallelAgent` + `LoopAgent` + deterministic `CriticApprovalGateAgent(BaseAgent)` in `travel_concierge/agent.py` |
| | **Strategic Model Routing** | `ModelRouter` (`travel_concierge/config/model_router.py`) routes search/routing/booking to `gemini-2.5-flash` and complex itinerary architecture & critique to `gemini-2.5-pro` |
| | **Guardrails & Policy Plugins** | `PolicyAndGuardrailsPlugin(BasePlugin)` (`travel_concierge/plugins/guardrails_plugin.py`) integrating Google Cloud Model Armor (`modelarmor_v1`), prompt-injection defense, tool PII blocking, output scrubbing, plus self-eval Critic agent |
| | **Human-in-the-Loop Hooks** | `ResumabilityConfig(is_resumable=True)` + explicit `tool_context.request_confirmation(...)` pause/approve/reject checkpoints on all 3 booking/cancellation tools (`travel_concierge/tools/booking_tools.py`) |
| **4. Observability & Tracing** | **Structured JSON Logging** | Cloud Logging-compatible `StructuredJsonFormatter` (`travel_concierge/observability/logging_config.py`) with zero bare `print()` calls in runtime code |
| | **Intent vs. Outcome Capture** | `ObservabilityAndAuditPlugin` (`travel_concierge/plugins/observability_plugin.py`) emits paired `tool_intent` / `tool_outcome` (and agent/model) logs linked by `correlation_id`, latency, and `intent_matched_outcome` |
| | **Distributed Tracing** | OpenTelemetry `TracerProvider`, OTLP / Cloud Trace exporter, span instrumentation across tools/runner, and OTel Span `Link` connecting async background memory spans (`travel_concierge/observability/tracing.py`) |
| | **PII Redaction** | Active `PIIRedactor` (`travel_concierge/observability/pii_redactor.py`) supporting Google Cloud DLP (`dlp_v2.DlpServiceClient`) + always-on regex/Luhn scrubbing across logs, guardrails, compaction, and vector memory |
| **5. Infrastructure & CI/CD** | **Automated Evaluation Suites** | ADK golden evalset (`evals/travel_concierge.evalset.json` + `evals/test_config.json`), deterministic regression dataset (`evals/golden_dataset.json`), `scripts/run_eval.py`, and `tests/eval/test_agent_eval.py` |
| | **Infrastructure as Code** | Modular Terraform (`infra/terraform/*.tf`), `Dockerfile`, `cloudbuild.yaml`, `scripts/deploy.sh` (`adk deploy cloud_run` / `adk deploy agent_engine`), `Makefile`, and GitHub Actions (`.github/workflows/ci.yml`, `deploy.yml`) |
| | **Secure Secret Management** | `SecretManagerProvider` (`travel_concierge/config/secrets.py`) using Google Cloud Secret Manager (`secretmanager.SecretManagerServiceClient`) with TTL cache, IAM-scoped Terraform shells, and zero hardcoded keys |

---

## Quickstart

### 1. Local Setup

```bash
git clone https://github.com/acgglgit/travel-concierge-agent.git
cd travel-concierge-agent

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
# Add your GEMINI_API_KEY to .env (or configure GOOGLE_GENAI_USE_VERTEXAI=TRUE with gcloud ADC)
```

### 2. Run Interactive ADK Web UI or CLI

```bash
# Launch ADK Developer Web UI (supports interactive HITL approval prompts & trace viewer)
make dev-ui
# Equivalent: adk web .

# Or run from the terminal
make run-cli
# Equivalent: adk run travel_concierge

# Walkthrough the HITL pause -> confirm -> resume checkpoint locally (no API key needed)
make hitl-demo
```

### 3. Run Automated Tests & Evaluation Suites

```bash
# Run unit tests + offline golden dataset regression suite (no API keys required)
make test
make eval

# Run live ADK AgentEvaluator against evals/travel_concierge.evalset.json
make eval-live
# Equivalent:
# adk eval travel_concierge evals/travel_concierge.evalset.json \
#   --config_file_path=evals/test_config.json --print_detailed_results
```

---

## Infrastructure as Code & Cloud Deployment

### Provision Google Cloud Resources with Terraform

```bash
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars
# Edit terraform.tfvars with your sandbox GCP project ID (gitignored)

make tf-init
make tf-plan
make tf-apply
```

Terraform provisions:
- Required GCP APIs (`aiplatform`, `run`, `secretmanager`, `dlp`, `modelarmor`, `cloudtrace`, `logging`, `artifactregistry`, `cloudbuild`)
- Least-privilege runtime service account (`voyagecraft-travel-concierge-sa`)
- Secret Manager secret shells + per-secret `secretAccessor` bindings (populate values out-of-band via `gcloud secrets versions add`)
- Artifact Registry Docker repository & private GCS staging bucket
- Cloud Run v2 service wired with Secret Manager names, Vertex AI, DLP, Model Armor, and Cloud Trace environment configuration

### Deploy with Google ADK CLI

```bash
export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
export GOOGLE_CLOUD_LOCATION="us-central1"

# Option A: Deploy to Cloud Run with ADK Web UI and Cloud Trace
make deploy-cloud-run
# Runs: adk deploy cloud_run --with_ui --trace_to_cloud travel_concierge

# Option B: Deploy to Vertex AI Agent Engine
make deploy-agent-engine
# Runs: adk deploy agent_engine --staging_bucket=... travel_concierge
```

---

## Repository Layout

```text
travel-concierge-agent/
├── travel_concierge/          # Core Google ADK Python package
│   ├── agent.py               # Multi-agent topology & ADK App container
│   ├── runner.py              # Traced Runner factory & HITL turn driver
│   ├── config/                # Settings, Secret Manager provider, ModelRouter
│   ├── data/                  # 100% synthetic flights, hotels, weather & ledger
│   ├── memory/                # Persistent DB/Vertex factory, SQLite vector store, compaction, async manager
│   ├── observability/         # PIIRedactor (DLP + local), structured JSON logging, OTel tracing
│   ├── plugins/               # Guardrails (Model Armor), Intent-vs-Outcome Audit, Async Memory plugins
│   ├── prompts/               # Operational system prompt constitutions
│   ├── schemas/               # Strict Pydantic v2 input/output JSON schemas
│   └── tools/                 # 9 strongly typed search, advisory, memory, and HITL booking tools
├── evals/                     # ADK evalset.json, test_config.json, offline golden_dataset.json
├── tests/                     # Unit tests & automated evaluation tests
├── infra/terraform/           # Modular Google Cloud Terraform IaC
├── scripts/                   # Evaluation CLI, HITL walkthrough demo, ADK deploy script
├── .github/workflows/         # CI quality/eval/IaC gate & keyless OIDC CD pipeline
├── Dockerfile                 # Non-root production container image
├── cloudbuild.yaml            # Google Cloud Build pipeline
├── Makefile                   # Common developer & deployment targets
└── pyproject.toml             # PEP 621 dependencies, Ruff, mypy, pytest config
```

---

## License

Apache 2.0 — see [LICENSE](LICENSE).
