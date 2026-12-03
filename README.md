# 🛡️ AI Retention & Churn Co-Pilot

A production-ready B2B SaaS **AI Retention & Churn Co-Pilot** designed for retention specialists, Customer Success Managers (CSMs), and support team leads. It diagnoses customer churn drivers, retrieves approved retention offers & rebuttals via local hybrid RAG, auto-generates CRM-ready call/ticket summaries, and batch-processes support queues automatically.

Engineered with a **production-grade AI pipeline architecture**:
- **Async Concurrent Ingestion** (`asyncio.Semaphore` + `asyncio.gather`) for high-throughput support queue processing.
- **SHA-256 Deduplication Backed by SQLite** (WAL mode) so forwarded or retried tickets never waste LLM tokens.
- **Pydantic v2 Structured Enrichment** via `google-genai` (`gemini-2.5-flash`) with a **Zero-Key Offline Heuristic Fallback**.
- **Deterministic Policy Guardrails** enforcing high-MRR escalation (`>= $2,500`), legal/chargeback escalation, and a hard `25%` discount cap.
- **Lightweight Local Hybrid RAG** (`scikit-learn` TF-IDF + cosine similarity + domain keyword boost) over a Markdown SaaS Policy Handbook — zero Torch/C++ dependencies, deploys cleanly on Streamlit Community Cloud.
- **Multi-Interface Access:** Streamlit + Plotly Web Dashboard, Rich + Typer CLI, and APScheduler background worker.

---

## 📁 Project Structure

```text
├── app.py                          # Main Streamlit Web Dashboard + Plotly Analytics
├── cli.py                          # Rich + Typer CLI (analyze, batch, stats, digest, export)
├── scheduler.py                    # APScheduler background worker for automated queue processing
├── launch_dashboard.bat            # One-click Windows launcher for Streamlit dashboard
├── src/
│   ├── __init__.py
│   ├── schemas.py                  # Pydantic v2 models for structured LLM outputs, RAG chunks & CRM logs
│   ├── database.py                 # SQLite persistence + SHA-256 ticket deduplication layer
│   ├── rag_engine.py               # Policy handbook parser, chunker, and hybrid TF-IDF retriever
│   ├── copilot.py                  # Async & sync LLM pipeline + zero-key heuristic fallback + guardrails
│   └── sample_data.py              # Realistic B2B SaaS cancellation transcripts & batch queue dataset
├── data/
│   └── saas_retention_playbook.md  # Realistic B2B SaaS retention & billing policy handbook (POL-001..POL-007)
├── tests/
│   └── test_copilot.py             # Offline pytest suite (dedup, RAG, schemas, guardrails, fallback)
├── requirements.txt
├── .env.example
└── README.md
```

---

## 🚀 Quick Start

### 1. Create Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Optional: Configure Gemini API Key
Copy `.env.example` to `.env` and add your `GEMINI_API_KEY`.  
**No API key?** The app automatically runs in **Zero-Key Offline Heuristic Mode** with full RAG policy grounding and guardrails.

### 3. Launch the Streamlit Web Dashboard
Double-click `launch_dashboard.bat` on Windows, or run:
```bash
streamlit run app.py
```

---

## 💻 Rich CLI Usage

```bash
# Analyze a built-in realistic cancellation scenario
python cli.py analyze --sample TKT-1002

# Analyze custom ticket text directly
python cli.py analyze --company "Acme Corp" --mrr 3200 --tier Enterprise --text "We are switching to Mixpanel unless you can match their annual quote."

# Run async concurrent batch queue (10 tickets, 2 intentional duplicates)
python cli.py batch

# View SQLite telemetry, churn driver breakdown & SHA-256 token savings
python cli.py stats

# Generate an executive Markdown retention digest
python cli.py digest --output exports/daily_digest.md

# Export CRM-ready CSV or JSON
python cli.py export --format csv --output exports/crm_retention.csv
```

---

## ⏰ Automated Queue Worker (APScheduler)

Drop `.csv` or `.json` ticket queues into `data/queue_inbox/` and run:
```bash
# Run once immediately (with --demo to process sample queue if inbox is empty)
python scheduler.py --once --demo --offline

# Run continuously every 15 minutes
python scheduler.py --interval-minutes 15
```

---

## 🧪 Running the Offline Test Suite

```bash
pytest -v
```
