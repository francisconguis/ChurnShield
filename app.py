"""Streamlit Web Dashboard for AI Retention & Churn Co-Pilot."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv

from src.copilot import RetentionCoPilot
from src.database import RetentionDatabase
from src.rag_engine import PolicyRAGEngine
from src.sample_data import get_batch_queue_with_duplicates, get_sample_tickets
from src.schemas import RetentionAnalysisResult, TicketInput

load_dotenv()

st.set_page_config(
    page_title="ChurnShield",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom styling for executive SaaS look
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; }
    .metric-card {
        background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%);
        border: 1px solid #334155;
        border-radius: 12px;
        padding: 1rem 1.2rem;
        color: #f8fafc;
    }
    .risk-badge-critical { background:#dc2626; color:white; padding:3px 10px; border-radius:999px; font-weight:600; font-size:0.8rem; }
    .risk-badge-high { background:#ea580c; color:white; padding:3px 10px; border-radius:999px; font-weight:600; font-size:0.8rem; }
    .risk-badge-medium { background:#ca8a04; color:white; padding:3px 10px; border-radius:999px; font-weight:600; font-size:0.8rem; }
    .risk-badge-low { background:#16a34a; color:white; padding:3px 10px; border-radius:999px; font-weight:600; font-size:0.8rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def _get_default_rag_engine() -> PolicyRAGEngine:
    return PolicyRAGEngine()


def get_rag_engine() -> PolicyRAGEngine:
    custom = st.session_state.get("custom_rag_engine")
    if isinstance(custom, PolicyRAGEngine):
        return custom
    return _get_default_rag_engine()


def get_copilot(offline_mode: bool, api_key: str, model_name: str) -> RetentionCoPilot:
    return RetentionCoPilot(
        db=RetentionDatabase(),
        rag=get_rag_engine(),
        api_key=api_key,
        model_name=model_name,
        offline_mode=offline_mode,
    )


def render_risk_gauge(score: int) -> go.Figure:
    color = "#16a34a" if score < 50 else "#eab308" if score < 70 else "#ea580c" if score < 85 else "#dc2626"
    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=score,
            title={"text": "Churn Risk Score", "font": {"size": 16}},
            gauge={
                "axis": {"range": [0, 100]},
                "bar": {"color": color},
                "steps": [
                    {"range": [0, 50], "color": "rgba(22,163,74,0.15)"},
                    {"range": [50, 70], "color": "rgba(234,179,8,0.15)"},
                    {"range": [70, 85], "color": "rgba(234,88,12,0.15)"},
                    {"range": [85, 100], "color": "rgba(220,38,38,0.20)"},
                ],
                "threshold": {
                    "line": {"color": "#dc2626", "width": 3},
                    "thickness": 0.75,
                    "value": 85,
                },
            },
        )
    )
    fig.update_layout(height=230, margin=dict(l=20, r=20, t=40, b=10))
    return fig


def render_analysis_result(res: RetentionAnalysisResult) -> None:
    a = res.analysis

    # Status Banner
    col_a, col_b, col_c, col_d = st.columns([2, 1, 1, 1])
    with col_a:
        st.subheader(f"{res.ticket.company} — `{res.ticket.ticket_id}`")
        st.caption(
            f"Contact: **{res.ticket.customer_name}** | Tier: **{res.ticket.plan_tier}** | "
            f"MRR: **${res.ticket.mrr:,.0f}** | Tenure: **{res.ticket.tenure_months}m** | "
            f"Channel: `{res.ticket.channel}`"
        )
    with col_b:
        st.metric("Primary Driver", a.primary_churn_driver.replace("_", " ").title())
    with col_c:
        st.metric("Sentiment / Urgency", f"{a.sentiment.title()} / {a.urgency.upper()}")
    with col_d:
        cache_label = "⚡ SHA-256 Cache Hit" if res.was_cached else f"🧠 {res.analysis_mode}"
        st.metric("Engine", cache_label, delta=f"{res.latency_ms:.1f} ms")

    if a.escalation_required:
        st.error(
            f"🚨 **MANDATORY ESCALATION TRIGGERED (POL-007):** {a.escalation_reason or 'Review required'}"
        )

    if res.guardrail_flags:
        with st.expander("🛡️ Policy Guardrails Applied", expanded=False):
            for flag in res.guardrail_flags:
                st.warning(flag)

    left, right = st.columns([1, 2])
    with left:
        st.plotly_chart(render_risk_gauge(a.churn_risk_score), use_container_width=True)
        if a.competitor_mentioned:
            st.info(f"⚔️ **Competitor Detected:** {a.competitor_mentioned}")
        if a.secondary_drivers:
            st.caption(
                "**Secondary Drivers:** "
                + ", ".join(d.replace("_", " ").title() for d in a.secondary_drivers)
            )
        st.caption(f"**SHA-256 Hash:** `{res.content_hash[:16]}...`")
        st.caption(f"**Cited Policies:** {', '.join(a.cited_policy_codes) or 'None'}")

    with right:
        st.markdown("#### 🎯 Approved Retention Offers (Policy-Grounded)")
        for offer in a.recommended_offers:
            approval_tag = "🔒 Requires Approval" if offer.approval_required else "✅ Pre-Approved"
            discount_tag = f" • Max {offer.max_discount_pct}% off" if offer.max_discount_pct else ""
            st.markdown(
                f"**[{offer.policy_code}] {offer.offer_title}** ({approval_tag}{discount_tag})  \n"
                f"{offer.details}"
            )

        st.markdown("#### 💬 Agent Rebuttal Script")
        st.text_area(
            "Ready-to-send response",
            value=a.rebuttal_script,
            height=130,
            key=f"rebuttal_{res.content_hash}_{res.ticket.ticket_id}",
        )

        st.markdown("#### 📋 CRM-Ready Call / Ticket Summary")
        st.code(a.crm_summary, language="text")

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### 🔍 Key Pain Points")
        for pp in a.key_pain_points:
            st.markdown(f"- {pp}")
    with c2:
        st.markdown("#### ✅ Next Best Actions")
        for idx, act in enumerate(a.next_best_actions, 1):
            st.markdown(f"{idx}. {act}")

    with st.expander(f"📚 Retrieved Policy Handbook Chunks ({len(res.retrieved_chunks)})"):
        for chunk in res.retrieved_chunks:
            st.markdown(
                f"**[{chunk.policy_code}] {chunk.title}** — Relevance Score: `{chunk.score:.3f}`"
            )
            st.markdown(chunk.content)
            st.divider()


def parse_uploaded_tickets(uploaded_file) -> list[TicketInput]:
    """Parse CSV or JSON ticket queue uploaded via Streamlit."""
    raw = uploaded_file.getvalue().decode("utf-8")
    if uploaded_file.name.lower().endswith(".json"):
        data = json.loads(raw)
        if isinstance(data, dict) and "tickets" in data:
            data = data["tickets"]
        return [TicketInput.model_validate(item) for item in data]

    reader = csv.DictReader(io.StringIO(raw))
    tickets: list[TicketInput] = []
    for i, row in enumerate(reader, 1):
        tickets.append(
            TicketInput(
                ticket_id=row.get("ticket_id") or f"CSV-{i:04d}",
                customer_name=row.get("customer_name") or "Unknown Contact",
                company=row.get("company") or "Unknown Company",
                plan_tier=row.get("plan_tier") or "Growth",
                mrr=float(row.get("mrr") or 0.0),
                tenure_months=int(row.get("tenure_months") or 6),
                channel=row.get("channel") or "support_ticket",  # type: ignore[arg-type]
                transcript=row.get("transcript") or "",
            )
        )
    return tickets


def main() -> None:
    st.title("🛡️ ChurnShield")
    st.caption(
        "AI Retention & Churn Co-Pilot for B2B SaaS • Local Hybrid RAG Policy Retrieval • "
        "SHA-256 SQLite Deduplication • Gemini 2.5 Flash + Zero-Key Fallback"
    )

    # Sidebar Configuration & Live Telemetry
    with st.sidebar:
        st.header("⚙️ Engine Configuration")
        secret_key = ""
        try:
            secret_key = str(st.secrets.get("GEMINI_API_KEY", "")).strip()
        except Exception:
            secret_key = ""
        env_key = os.getenv("GEMINI_API_KEY", "").strip() or secret_key
        api_key = st.text_input(
            "Gemini API Key (optional)",
            value=env_key,
            type="password",
            help="Leave blank to run in zero-key offline heuristic mode.",
        )
        model_name = st.selectbox(
            "Gemini Model",
            options=["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
            index=0,
        )
        force_offline = st.toggle(
            "Force Zero-Key Offline Fallback",
            value=not bool(api_key),
            help="Deterministic RAG-grounded heuristic mode requiring zero API tokens.",
        )

        copilot = get_copilot(
            offline_mode=force_offline,
            api_key=api_key,
            model_name=model_name,
        )

        # Auto-seed demo queue once on cold start (e.g., Streamlit Community Cloud)
        # so visitors immediately see live churn analytics & dedup telemetry.
        if (
            not st.session_state.get("db_manually_reset", False)
            and copilot.db.get_stats()["total_unique_tickets"] == 0
        ):
            asyncio.run(
                copilot.analyze_batch_async(
                    get_batch_queue_with_duplicates(),
                    source="auto_seed_demo",
                )
            )

        if copilot.is_gemini_active:
            st.success(f"🟢 Gemini Live ({model_name})")
        else:
            st.info("⚡ Zero-Key Offline Heuristic Mode")

        st.divider()
        stats = copilot.db.get_stats()
        st.subheader("📊 Live SQLite Telemetry")
        st.metric("Unique Tickets Analyzed", stats["total_unique_tickets"])
        st.metric(
            "SHA-256 Dedup Cache Hits",
            stats["dedup_hits"],
            delta=f"~{stats['estimated_tokens_saved']:,} tokens saved",
        )
        st.metric("Total MRR at Risk", f"${stats['total_mrr_at_risk']:,.0f}")
        st.metric("Escalations Flagged", stats["total_escalations"])

        st.divider()
        st.subheader("📂 Company Playbook & History")
        st.caption(
            "Upload your company's refund, discount, and downgrade policies "
            "or import past ticket history so ChurnShield adapts to your business."
        )

        # 1. Custom Company Playbook Uploader (.md / .txt)
        playbook_file = st.file_uploader(
            "Import Company Playbook (.md, .txt)",
            type=["md", "txt"],
            key="sidebar_playbook_uploader",
            help="Upload your retention handbook (refunds, discounts, downgrades, escalation rules).",
        )
        if playbook_file is not None:
            file_sig = f"{playbook_file.name}:{playbook_file.size}"
            if st.session_state.get("custom_playbook_sig") != file_sig:
                try:
                    raw_playbook = playbook_file.getvalue().decode("utf-8")
                    custom_rag = PolicyRAGEngine.from_text(
                        raw_playbook, source_name=playbook_file.name
                    )
                    st.session_state["custom_rag_engine"] = custom_rag
                    st.session_state["custom_playbook_sig"] = file_sig
                    st.toast(
                        f"Loaded '{playbook_file.name}' ({len(custom_rag.chunks)} policy sections).",
                        icon="📚",
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not parse playbook: {exc}")

        active_rag = get_rag_engine()
        if active_rag.is_custom:
            st.success(f"📘 Custom: `{active_rag.source_name}` ({len(active_rag.chunks)} sections)")
            if st.button("↩️ Revert to Default Playbook", use_container_width=True):
                st.session_state.pop("custom_rag_engine", None)
                st.session_state.pop("custom_playbook_sig", None)
                st.toast("Reverted to default retention playbook.", icon="↩️")
                st.rerun()
        else:
            st.caption(f"Active: Default Playbook ({len(active_rag.chunks)} sections)")

        # 2. Import Company History (.json / .csv)
        history_file = st.file_uploader(
            "Import Company History (.json, .csv)",
            type=["json", "csv"],
            key="sidebar_history_uploader",
            help="Import a ChurnShield JSON history backup or a CSV/JSON of past customer tickets.",
        )
        if history_file is not None and st.button(
            "📥 Load History into ChurnShield", use_container_width=True
        ):
            try:
                raw_hist = history_file.getvalue().decode("utf-8")
                imported_direct = False
                if history_file.name.lower().endswith(".json"):
                    parsed_json = json.loads(raw_hist)
                    if (
                        isinstance(parsed_json, list)
                        and parsed_json
                        and isinstance(parsed_json[0], dict)
                        and "analysis" in parsed_json[0]
                        and "content_hash" in parsed_json[0]
                    ):
                        count = copilot.db.import_history_json(raw_hist)
                        st.session_state["db_manually_reset"] = False
                        st.toast(f"Imported {count} historical analyses into SQLite.", icon="📥")
                        imported_direct = True

                if not imported_direct:
                    hist_tickets = parse_uploaded_tickets(history_file)
                    summary = asyncio.run(
                        copilot.analyze_batch_async(
                            hist_tickets,
                            source=f"history:{history_file.name}",
                        )
                    )
                    st.session_state["db_manually_reset"] = False
                    st.toast(
                        f"Ingested {summary.newly_processed} new tickets "
                        f"({summary.deduplicated_hits} duplicates skipped).",
                        icon="📥",
                    )
                st.rerun()
            except Exception as exc:
                st.error(f"History import failed: {exc}")

        st.divider()
        if st.button("🗑️ Reset Local SQLite DB", use_container_width=True):
            copilot.db.clear_all()
            st.session_state["db_manually_reset"] = True
            st.toast("Local SQLite database cleared.", icon="🧹")
            st.rerun()

    tab_live, tab_batch, tab_analytics, tab_playbook = st.tabs(
        [
            "🎯 Live Ticket Co-Pilot",
            "⚡ Batch Queue & Dedup",
            "📈 Churn Analytics",
            "📚 Playbook & History",
        ]
    )

    # ------------------------------------------------------------------
    # TAB 1: Live Ticket Co-Pilot
    # ------------------------------------------------------------------
    with tab_live:
        samples = get_sample_tickets()
        sample_map = {
            f"{t.ticket_id} — {t.company} (${t.mrr:,.0f}/mo, {t.plan_tier})": t
            for t in samples
        }
        chosen_label = st.selectbox(
            "Load a realistic B2B SaaS cancellation scenario (or edit fields below):",
            options=["-- Custom Ticket --"] + list(sample_map.keys()),
            index=1,
        )
        prefill = sample_map.get(chosen_label)

        with st.form("live_ticket_form"):
            c1, c2, c3, c4 = st.columns(4)
            ticket_id = c1.text_input("Ticket ID", value=prefill.ticket_id if prefill else "TKT-9001")
            customer_name = c2.text_input("Customer Name", value=prefill.customer_name if prefill else "Alex Rivera")
            company = c3.text_input("Company", value=prefill.company if prefill else "Acme SaaS Corp")
            plan_tier = c4.selectbox(
                "Plan Tier",
                ["Starter", "Growth", "Pro", "Business", "Enterprise"],
                index=["Starter", "Growth", "Pro", "Business", "Enterprise"].index(
                    prefill.plan_tier if prefill and prefill.plan_tier in ["Starter", "Growth", "Pro", "Business", "Enterprise"] else "Growth"
                ),
            )

            c5, c6, c7 = st.columns(3)
            mrr = c5.number_input("MRR ($/mo)", min_value=0.0, value=float(prefill.mrr) if prefill else 950.0, step=50.0)
            tenure = c6.number_input("Tenure (months)", min_value=0, value=int(prefill.tenure_months) if prefill else 8, step=1)
            channel = c7.selectbox(
                "Channel",
                ["call_transcript", "support_ticket", "email", "chat"],
                index=["call_transcript", "support_ticket", "email", "chat"].index(
                    prefill.channel if prefill else "support_ticket"
                ),
            )

            transcript = st.text_area(
                "Call Transcript / Support Ticket Text",
                value=prefill.transcript if prefill else "",
                height=140,
                placeholder="Paste customer cancellation email, chat, or call transcript...",
            )

            col_btn1, col_btn2 = st.columns([2, 1])
            force_refresh = col_btn2.checkbox("Bypass SHA-256 Cache (Force Re-Analyze)", value=False)
            submitted = col_btn1.form_submit_button("🚀 Analyze Churn Risk & Generate Retention Plan", type="primary", use_container_width=True)

        if submitted:
            if len(transcript.strip()) < 10:
                st.error("Please enter at least 10 characters of ticket or transcript text.")
            else:
                ticket = TicketInput(
                    ticket_id=ticket_id,
                    customer_name=customer_name,
                    company=company,
                    plan_tier=plan_tier,
                    mrr=mrr,
                    tenure_months=tenure,
                    channel=channel,  # type: ignore[arg-type]
                    transcript=transcript,
                )
                with st.spinner("Running RAG retrieval & structured retention diagnosis..."):
                    result = copilot.analyze_ticket(ticket, force_refresh=force_refresh)
                st.session_state["last_live_result"] = result

        if "last_live_result" in st.session_state:
            st.divider()
            render_analysis_result(st.session_state["last_live_result"])

    # ------------------------------------------------------------------
    # TAB 2: Batch Queue & SHA-256 Dedup Engine
    # ------------------------------------------------------------------
    with tab_batch:
        st.subheader("Async Concurrent Support Queue Ingestion")
        st.markdown(
            "Process an entire support queue concurrently with `asyncio`. "
            "Duplicate tickets (including forwarded emails with different whitespace or casing) "
            "are caught by **SHA-256 SQLite deduplication** so they never waste LLM tokens."
        )

        col_b1, col_b2 = st.columns([1, 1])
        with col_b1:
            if st.button("⚡ Run Built-In Sample Queue (10 Tickets, 2 Duplicates)", type="primary", use_container_width=True):
                queue = get_batch_queue_with_duplicates()
                with st.spinner("Ingesting 10 tickets concurrently..."):
                    summary = asyncio.run(copilot.analyze_batch_async(queue, source="streamlit_demo_queue"))
                st.session_state["last_batch_summary"] = summary
                st.rerun()

        with col_b2:
            uploaded = st.file_uploader("Or upload a CSV / JSON ticket queue", type=["csv", "json"])
            if uploaded is not None and st.button("📥 Process Uploaded Queue", use_container_width=True):
                try:
                    uploaded_tickets = parse_uploaded_tickets(uploaded)
                    with st.spinner(f"Ingesting {len(uploaded_tickets)} uploaded tickets..."):
                        summary = asyncio.run(
                            copilot.analyze_batch_async(uploaded_tickets, source=f"upload:{uploaded.name}")
                        )
                    st.session_state["last_batch_summary"] = summary
                    st.rerun()
                except Exception as exc:
                    st.error(f"Failed to parse uploaded file: {exc}")

        if "last_batch_summary" in st.session_state:
            summary = st.session_state["last_batch_summary"]
            st.divider()
            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Submitted", summary.total_submitted)
            m2.metric("Newly Processed", summary.newly_processed)
            m3.metric("Dedup Cache Hits", summary.deduplicated_hits)
            m4.metric("Escalations", summary.escalations_flagged)
            m5.metric("Batch Duration", f"{summary.duration_ms:.1f} ms")

            rows = [
                {
                    "Ticket ID": r.ticket.ticket_id,
                    "Company": r.ticket.company,
                    "Tier": r.ticket.plan_tier,
                    "MRR ($)": r.ticket.mrr,
                    "Primary Driver": r.analysis.primary_churn_driver,
                    "Risk": r.analysis.churn_risk_score,
                    "Urgency": r.analysis.urgency.upper(),
                    "Escalate": "🚨 YES" if r.analysis.escalation_required else "No",
                    "Source": "⚡ Cached (SHA-256)" if r.was_cached else f"🧠 {r.analysis_mode}",
                    "Top Offer": r.analysis.recommended_offers[0].offer_title if r.analysis.recommended_offers else "-",
                }
                for r in summary.results
            ]
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 3: Churn Analytics & Insights (Plotly)
    # ------------------------------------------------------------------
    with tab_analytics:
        records = copilot.db.list_analyses(limit=500)
        if not records:
            st.info("No analyzed tickets in SQLite yet. Run the Live Co-Pilot or Batch Queue first!")
        else:
            df = pd.DataFrame(
                [
                    {
                        "ticket_id": r.ticket.ticket_id,
                        "company": r.ticket.company,
                        "plan_tier": r.ticket.plan_tier,
                        "mrr": r.ticket.mrr,
                        "driver": r.analysis.primary_churn_driver.replace("_", " ").title(),
                        "risk_score": r.analysis.churn_risk_score,
                        "sentiment": r.analysis.sentiment.title(),
                        "urgency": r.analysis.urgency.upper(),
                        "escalated": r.analysis.escalation_required,
                        "competitor": r.analysis.competitor_mentioned or "None",
                        "crm_summary": r.analysis.crm_summary,
                    }
                    for r in records
                ]
            )

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Unique Accounts Analyzed", len(df))
            k2.metric("Total MRR at Risk", f"${df['mrr'].sum():,.0f}")
            k3.metric("Avg Churn Risk", f"{df['risk_score'].mean():.1f} / 100")
            k4.metric("Escalation Rate", f"{(df['escalated'].mean() * 100):.1f}%")

            ch1, ch2 = st.columns(2)
            with ch1:
                driver_agg = (
                    df.groupby("driver", as_index=False)
                    .agg(tickets=("ticket_id", "count"), mrr_at_risk=("mrr", "sum"))
                    .sort_values("mrr_at_risk", ascending=False)
                )
                fig_mrr = px.bar(
                    driver_agg,
                    x="driver",
                    y="mrr_at_risk",
                    color="tickets",
                    title="MRR at Risk by Primary Churn Driver ($)",
                    labels={"driver": "Churn Driver", "mrr_at_risk": "MRR at Risk ($)"},
                    color_continuous_scale="OrRd",
                )
                st.plotly_chart(fig_mrr, use_container_width=True)

            with ch2:
                fig_scatter = px.scatter(
                    df,
                    x="risk_score",
                    y="mrr",
                    color="driver",
                    size="mrr",
                    hover_data=["company", "plan_tier", "urgency"],
                    title="Account Risk Matrix (MRR vs. Churn Risk Score)",
                    labels={"risk_score": "Churn Risk Score (0–100)", "mrr": "MRR ($)"},
                )
                fig_scatter.add_vline(x=85, line_dash="dash", line_color="red")
                fig_scatter.add_hline(y=2500, line_dash="dash", line_color="orange")
                st.plotly_chart(fig_scatter, use_container_width=True)

            st.subheader("🚨 Priority Escalation Queue")
            esc_df = df[df["escalated"]].sort_values(["mrr", "risk_score"], ascending=False)
            if esc_df.empty:
                st.success("No accounts currently require escalation.")
            else:
                st.dataframe(
                    esc_df[["ticket_id", "company", "plan_tier", "mrr", "driver", "risk_score", "urgency", "crm_summary"]],
                    use_container_width=True,
                    hide_index=True,
                )

    # ------------------------------------------------------------------
    # TAB 4: Policy Playbook RAG Playground & History Export
    # ------------------------------------------------------------------
    with tab_playbook:
        st.subheader("🔎 Local Hybrid RAG Policy Explorer")
        query = st.text_input(
            "Test policy retrieval query:",
            value="Customer says they were double charged and threatening a chargeback",
        )
        top_k = st.slider("Top-K Policy Chunks", min_value=1, max_value=5, value=3)
        if query.strip():
            hits = get_rag_engine().retrieve(query, top_k=top_k)
            for chunk in hits:
                with st.expander(f"[{chunk.policy_code}] {chunk.title} (score={chunk.score:.3f})", expanded=True):
                    st.markdown(chunk.content)

        st.divider()
        st.subheader("💾 Export CRM History")
        all_records = copilot.db.list_analyses(limit=1000)
        if all_records:
            export_dir = Path("exports")
            c_exp1, c_exp2 = st.columns(2)
            with c_exp1:
                csv_path = copilot.db.export_to_csv(export_dir / "crm_retention_export.csv")
                st.download_button(
                    "⬇️ Download CRM Export (CSV)",
                    data=csv_path.read_bytes(),
                    file_name=f"retention_crm_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    use_container_width=True,
                )
            with c_exp2:
                json_path = copilot.db.export_to_json(export_dir / "crm_retention_export.json")
                st.download_button(
                    "⬇️ Download Full Analyses (JSON)",
                    data=json_path.read_bytes(),
                    file_name=f"retention_analyses_{datetime.now(timezone.utc).strftime('%Y%m%d')}.json",
                    mime="application/json",
                    use_container_width=True,
                )
        else:
            st.caption("Run at least one analysis to enable CSV/JSON CRM exports.")


if __name__ == "__main__":
    main()
