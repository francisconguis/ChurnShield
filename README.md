# 🛡️ ChurnShield — AI Retention & Churn Co-Pilot

[![Streamlit App](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://ai-retention-copilot.streamlit.app/)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![Pydantic v2](https://img.shields.io/badge/Pydantic-v2-E92063.svg)](https://docs.pydantic.dev/)

> **🚀 Live Web App:** **[https://ai-retention-copilot.streamlit.app/](https://ai-retention-copilot.streamlit.app/)** — Try it instantly in your browser with zero setup or API key required.

**ChurnShield** is a production-ready B2B SaaS **AI Retention & Churn Co-Pilot** built for retention specialists, Customer Success Managers (CSMs), and support team leads. It diagnoses why customers are threatening to cancel, retrieves approved retention offers and rebuttals from a SaaS policy handbook via local hybrid RAG, generates CRM-ready call/ticket summaries, and batch-processes support queues automatically.

---

## 💡 Why Use It? (Key Benefits)

- **Bring Your Own Company Playbook & History:** Upload your company's own `.md` or `.txt` policy handbook (refunds, discounts, downgrades, escalation rules) and import past ticket/CRM history (`.csv`/`.json`) directly from the sidebar so ChurnShield adapts instantly to your business.
- **Save At-Risk Revenue Faster:** Turn raw cancellation emails, chat logs, or call transcripts into structured churn diagnoses, tailored offers, and ready-to-send rebuttal scripts in seconds.
- **Zero Unauthorized Concessions:** Hard deterministic policy guardrails (`POL-007`) automatically escalate high-MRR accounts (`>= $2,500/mo`), critical risk scores (`>= 85/100`), and legal/chargeback threats — and enforce a strict `25%` discount cap.
- **Stop Wasting LLM Tokens on Duplicate Tickets:** Normalized **SHA-256 deduplication backed by SQLite** catches forwarded emails, retries, and duplicate queue entries before any LLM call runs.
- **Works Everywhere with Zero API Cost:** Ships with a **Zero-Key Offline Heuristic Fallback** grounded in the same RAG policy handbook, plus optional one-click **Gemini 2.5 Flash** (`google-genai`) structured outputs.
- **Executive Visibility Out of the Box:** Interactive Plotly charts highlight MRR at risk by churn driver, account risk matrices, and a prioritized escalation queue ready for CSV/JSON CRM export.

---

## ✨ Core Features

- **🎯 Live Ticket Co-Pilot:** Diagnose primary & secondary churn drivers, churn risk score (`0–100`), customer sentiment, urgency, competitor mentions, approved policy offers, agent rebuttal script, and CRM summary.
- **📚 Local Hybrid RAG + Custom Playbook Upload:** Lightweight `scikit-learn` TF-IDF + cosine similarity + domain keyword boost over [`data/saas_retention_playbook.md`](data/saas_retention_playbook.md) — or upload your own company's `.md`/`.txt` retention handbook in the sidebar (zero Torch/C++ dependencies).
- **📥 Company History Import & CRM Export:** Restore prior ChurnShield `.json` exports directly into SQLite or bulk-ingest historical `.csv`/`.json` support tickets, then export CRM-ready summaries anytime.
- **⚡ Async Concurrent Batch Ingestion:** Process entire CSV/JSON support queues concurrently (`asyncio.Semaphore` + `asyncio.gather`) with real-time SHA-256 deduplication metrics.
- **📈 Churn Analytics Dashboard:** Interactive Plotly visualizations for MRR at risk, churn drivers, and high-priority escalations.
- **💻 Multi-Interface Access:** Use the **Streamlit Web Dashboard**, the **Rich + Typer CLI**, or the **APScheduler** background worker for hands-free queue automation.

---

## 🧭 How to Use ChurnShield (Quick Walkthrough)

Open **[https://ai-retention-copilot.streamlit.app/](https://ai-retention-copilot.streamlit.app/)** — the dashboard automatically seeds realistic B2B SaaS demo tickets on startup so you can explore right away:

1. **Load Your Own Company Policies & History (Optional — Left Sidebar)**
   - Under **`📂 Company Playbook & History`**, upload your company's `.md` or `.txt` policy document (refunds, discounts, downgrades, SLA rules) so every recommendation and rebuttal cites your actual policies.
   - Upload a previous ChurnShield `.json` history export or a `.csv`/`.json` of past support tickets and click **`📥 Load History into ChurnShield`** to populate your analytics immediately.
2. **Analyze a Single Cancellation Ticket (`🎯 Live Ticket Co-Pilot` tab)**
   - Pick a built-in scenario from the dropdown (e.g., *double-charge chargeback threat*, *Mixpanel competitor switch*, *Enterprise SOC2 escalation*) or select **`-- Custom Ticket --`** to paste your own transcript.
   - Click **`🚀 Analyze Churn Risk & Generate Retention Plan`**.
   - Review the **Churn Risk Gauge**, **Escalation Alerts**, **Approved Policy Offers**, **Copy-Ready Rebuttal Script**, **CRM Summary**, and **Retrieved Policy Citations**.
3. **Test Batch Ingestion & Token Savings (`⚡ Batch Queue & Dedup` tab)**
   - Click **`⚡ Run Built-In Sample Queue (10 Tickets, 2 Duplicates)`** or upload your own `.csv` / `.json` ticket file.
   - Watch SHA-256 deduplication catch duplicates automatically and track estimated tokens saved in the sidebar.
4. **Inspect Revenue at Risk (`📈 Churn Analytics` tab)**
   - Explore **MRR at Risk by Primary Churn Driver**, the **Account Risk Matrix**, and the **Priority Escalation Queue**.
5. **Search Policies & Export to CRM (`📚 Playbook & History` tab)**
   - Test policy retrieval queries directly against the active playbook and download CRM-ready **CSV** or **JSON** exports.
6. **Optional — Enable Live Gemini 2.5 Flash**
   - In the left sidebar, paste your `GEMINI_API_KEY` and toggle off **Force Zero-Key Offline Fallback** to switch from offline heuristic mode to live Gemini structured outputs.

---

## 📁 Project Structure

```text
├── app.py                          # Streamlit Web Dashboard + Plotly Analytics
├── cli.py                          # Rich + Typer CLI (analyze, batch, stats, digest, export)
├── scheduler.py                    # APScheduler background worker for automated queue processing
├── launch_dashboard.bat            # One-click Windows launcher for local dashboard
├── src/
│   ├── __init__.py
│   ├── schemas.py                  # Pydantic v2 models for structured LLM outputs, RAG chunks & CRM logs
│   ├── database.py                 # SQLite (WAL) persistence + SHA-256 ticket deduplication layer
│   ├── rag_engine.py               # Policy handbook parser, chunker, and hybrid TF-IDF retriever
│   ├── copilot.py                  # Async & sync Gemini pipeline + zero-key heuristic fallback + guardrails
│   └── sample_data.py              # Realistic B2B SaaS cancellation transcripts & batch queue dataset
├── data/
│   └── saas_retention_playbook.md  # B2B SaaS retention & billing policy handbook (POL-001..POL-007)
├── tests/
│   └── test_copilot.py             # Offline pytest suite (dedup, RAG, schemas, guardrails, fallback)
├── requirements.txt
├── .env.example
└── README.md
```

---

## 🛠️ Run Locally

### 1. Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Launch the Dashboard
Double-click `launch_dashboard.bat` on Windows, or run:
```bash
streamlit run app.py
```

### 3. Optional: Configure Gemini API Key
Copy `.env.example` to `.env` and add `GEMINI_API_KEY`. Leave it blank to run in **Zero-Key Offline Heuristic Mode**.

---

## 💻 Rich CLI & Automation

```bash
# Analyze a built-in cancellation scenario
python cli.py analyze --sample TKT-1002

# Analyze custom ticket text
python cli.py analyze --company "Acme Corp" --mrr 3200 --tier Enterprise --text "We are switching to Mixpanel unless you can match their annual quote."

# Run async concurrent batch queue (10 tickets, 2 duplicates)
python cli.py batch

# View SQLite KPIs, churn drivers & SHA-256 token savings
python cli.py stats

# Generate an executive Markdown retention digest
python cli.py digest --output exports/daily_digest.md

# Export CRM-ready CSV or JSON
python cli.py export --format csv --output exports/crm_retention.csv

# Run APScheduler background worker (polls data/queue_inbox/ for CSV/JSON drops)
python scheduler.py --interval-minutes 15
```

---

## 🧪 Running Tests

```bash
pytest -v
```
