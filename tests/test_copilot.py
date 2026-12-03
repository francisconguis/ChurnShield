"""Offline pytest suite for AI Retention & Churn Co-Pilot.

Covers:
- Pydantic v2 schema validation & bounds
- SHA-256 deduplication & SQLite cache hits
- Local hybrid RAG chunking & retrieval accuracy
- Zero-key offline heuristic fallback
- Deterministic policy guardrails (MRR escalation, legal/chargeback, 25% discount cap)
- Async concurrent batch ingestion & duplicate suppression
- CRM CSV / JSON exports
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.copilot import RetentionCoPilot
from src.database import RetentionDatabase, compute_ticket_hash
from src.rag_engine import PolicyRAGEngine
from src.sample_data import get_batch_queue_with_duplicates, get_sample_tickets
from src.schemas import LLMAnalysisPayload, RetentionOffer, TicketInput


@pytest.fixture()
def temp_db(tmp_path: Path) -> RetentionDatabase:
    return RetentionDatabase(tmp_path / "test_retention.db")


@pytest.fixture()
def rag_engine() -> PolicyRAGEngine:
    return PolicyRAGEngine()


@pytest.fixture()
def offline_copilot(temp_db: RetentionDatabase, rag_engine: PolicyRAGEngine) -> RetentionCoPilot:
    return RetentionCoPilot(db=temp_db, rag=rag_engine, api_key="", offline_mode=True)


# ---------------------------------------------------------------------------
# 1. Pydantic v2 Schema Validation
# ---------------------------------------------------------------------------
def test_ticket_schema_rejects_short_transcript() -> None:
    with pytest.raises(ValidationError):
        TicketInput(
            ticket_id="T-SHORT",
            customer_name="Jane Doe",
            company="TestCo",
            transcript="short",
        )


def test_llm_payload_risk_score_bounds() -> None:
    with pytest.raises(ValidationError):
        LLMAnalysisPayload(
            primary_churn_driver="pricing_budget",
            churn_risk_score=150,  # out of 0..100 bounds
            sentiment="frustrated",
            urgency="high",
            rebuttal_script="Test script",
            crm_summary="Test summary",
        )


# ---------------------------------------------------------------------------
# 2. Local Hybrid RAG Retrieval
# ---------------------------------------------------------------------------
def test_rag_loads_all_seven_policies(rag_engine: PolicyRAGEngine) -> None:
    expected = {f"POL-00{i}" for i in range(1, 8)}
    assert expected.issubset(rag_engine.valid_policy_codes)


@pytest.mark.parametrize(
    ("query", "expected_code"),
    [
        ("We were double charged on our invoice and want a refund", "POL-002"),
        ("Budget is tight and pricing is too expensive, need a discount", "POL-001"),
        ("Missing native Snowflake sync and SAML SSO integration", "POL-003"),
        ("Switching to Mixpanel because they gave us a lower quote", "POL-004"),
        ("Seasonal slowdown, can we pause or hibernate our account?", "POL-006"),
        ("Our attorney is reviewing a GDPR and SOC2 compliance breach", "POL-007"),
    ],
)
def test_rag_retrieves_expected_policy_in_top_2(
    rag_engine: PolicyRAGEngine,
    query: str,
    expected_code: str,
) -> None:
    results = rag_engine.retrieve(query, top_k=2)
    codes = [c.policy_code for c in results]
    assert expected_code in codes, f"Expected {expected_code} in {codes} for query: {query}"


# ---------------------------------------------------------------------------
# 3. SHA-256 Deduplication Backed by SQLite
# ---------------------------------------------------------------------------
def test_sha256_hash_normalizes_whitespace_and_case() -> None:
    t1 = TicketInput(
        ticket_id="T-1",
        customer_name="Alice",
        company="BrightPath Logistics",
        plan_tier="Growth",
        transcript="Pricing is too expensive for our budget this quarter.",
    )
    t2 = TicketInput(
        ticket_id="T-2",
        customer_name="Alice (Forwarded)",
        company="  brightpath   logistics ",
        plan_tier="growth",
        transcript="  PRICING   is too expensive for our budget this quarter.  ",
    )
    assert compute_ticket_hash(t1) == compute_ticket_hash(t2)


def test_duplicate_ticket_hits_sqlite_cache_without_reprocessing(
    offline_copilot: RetentionCoPilot,
) -> None:
    sample = get_sample_tickets()[0]
    first = offline_copilot.analyze_ticket(sample)
    assert first.was_cached is False
    assert first.analysis_mode == "heuristic_fallback"

    # Re-submit with different ticket ID & extra whitespace
    dup = sample.model_copy(
        update={
            "ticket_id": "TKT-1001-DUP",
            "transcript": "   " + sample.transcript.upper() + "   ",
        }
    )
    second = offline_copilot.analyze_ticket(dup)
    assert second.was_cached is True
    assert second.content_hash == first.content_hash
    assert second.analysis.primary_churn_driver == first.analysis.primary_churn_driver

    stats = offline_copilot.db.get_stats()
    assert stats["total_unique_tickets"] == 1
    assert stats["dedup_hits"] == 1
    assert stats["estimated_tokens_saved"] == 1200


# ---------------------------------------------------------------------------
# 4. Deterministic Policy Guardrails
# ---------------------------------------------------------------------------
def test_guardrails_escalate_high_mrr_and_cap_unauthorized_discount(
    offline_copilot: RetentionCoPilot,
) -> None:
    enterprise_ticket = TicketInput(
        ticket_id="T-ENT-1",
        customer_name="Jordan",
        company="MegaCorp",
        plan_tier="Enterprise",
        mrr=4500.0,
        tenure_months=24,
        transcript="We need to cut costs and are considering canceling at renewal.",
    )
    hallucinated_payload = LLMAnalysisPayload(
        primary_churn_driver="pricing_budget",
        churn_risk_score=65,
        sentiment="at_risk",
        urgency="medium",
        recommended_offers=[
            RetentionOffer(
                offer_title="Unauthorized 50% Lifetime Discount",
                policy_code="POL-001",
                details="50% off forever.",
                approval_required=False,
                max_discount_pct=50,
            )
        ],
        rebuttal_script="We can help.",
        crm_summary="Enterprise pricing risk.",
        escalation_required=False,
        cited_policy_codes=["POL-001", "POL-999"],
    )

    enforced, flags = offline_copilot.apply_guardrails(enterprise_ticket, hallucinated_payload)
    assert enforced.escalation_required is True
    assert enforced.recommended_offers[0].max_discount_pct == 25
    assert enforced.recommended_offers[0].approval_required is True
    assert "POL-999" not in enforced.cited_policy_codes
    assert "POL-007" in enforced.cited_policy_codes
    assert any("Capped unauthorized 50% discount" in f for f in flags)
    assert any("High-value account" in f for f in flags)


def test_guardrails_escalate_chargeback_and_legal_threats(
    offline_copilot: RetentionCoPilot,
) -> None:
    ticket = get_sample_tickets()[1]  # Double charge + chargeback threat
    res = offline_copilot.analyze_ticket(ticket)
    assert res.analysis.primary_churn_driver == "billing_dispute"
    assert res.analysis.escalation_required is True
    assert res.analysis.urgency == "critical"
    assert "POL-002" in res.analysis.cited_policy_codes
    assert "POL-007" in res.analysis.cited_policy_codes


# ---------------------------------------------------------------------------
# 5. Async Concurrent Batch Ingestion & Exports
# ---------------------------------------------------------------------------
def test_async_batch_deduplicates_in_batch_and_across_runs(
    offline_copilot: RetentionCoPilot,
    tmp_path: Path,
) -> None:
    queue = get_batch_queue_with_duplicates()  # 10 tickets, 2 duplicates
    assert len(queue) == 10

    run1 = asyncio.run(offline_copilot.analyze_batch_async(queue, source="pytest_run1"))
    assert run1.total_submitted == 10
    assert run1.newly_processed == 8
    assert run1.deduplicated_hits == 2
    assert run1.escalations_flagged >= 3

    # Running the exact same queue again should hit cache for all 10 tickets!
    run2 = asyncio.run(offline_copilot.analyze_batch_async(queue, source="pytest_run2"))
    assert run2.newly_processed == 0
    assert run2.deduplicated_hits == 10

    # Verify CSV and JSON export
    csv_file = offline_copilot.db.export_to_csv(tmp_path / "out.csv")
    json_file = offline_copilot.db.export_to_json(tmp_path / "out.json")
    assert csv_file.exists() and csv_file.stat().st_size > 100
    exported_json = json.loads(json_file.read_text(encoding="utf-8"))
    assert len(exported_json) == 8


# ---------------------------------------------------------------------------
# 6. Custom Company Playbook & History Import
# ---------------------------------------------------------------------------
def test_custom_company_playbook_markdown_rag_and_copilot(tmp_path: Path) -> None:
    custom_md = """# AcmeCorp Retention Handbook

## Refund Policy
We issue a full refund within 30 days of annual billing if the customer has fewer than 5 logins.

## Downgrade & Discount Policy
Customers on Growth may downgrade to our $29/mo Starter Lite plan or receive a 15% discount for 2 months.
"""
    custom_rag = PolicyRAGEngine.from_text(custom_md, source_name="acmecorp_policy.md")
    assert custom_rag.is_custom is True
    assert len(custom_rag.chunks) == 2

    hits = custom_rag.retrieve("Can I downgrade my plan or get a discount?", top_k=1)
    assert hits[0].policy_code == "CUSTOM-002"
    assert "Downgrade" in hits[0].title

    db = RetentionDatabase(tmp_path / "custom_co.db")
    copilot = RetentionCoPilot(db=db, rag=custom_rag, api_key="", offline_mode=True)
    ticket = TicketInput(
        ticket_id="ACME-1",
        customer_name="Sam",
        company="ClientCo",
        plan_tier="Growth",
        mrr=400.0,
        transcript="Budget is tight, do you have a downgrade option or small discount?",
    )
    res = copilot.analyze_ticket(ticket)
    assert res.analysis.recommended_offers[0].policy_code == "CUSTOM-002"
    assert "CUSTOM-002" in res.analysis.cited_policy_codes


def test_import_history_json_roundtrip(
    offline_copilot: RetentionCoPilot,
    tmp_path: Path,
) -> None:
    sample = get_sample_tickets()[0]
    offline_copilot.analyze_ticket(sample)
    exported = offline_copilot.db.export_to_json(tmp_path / "backup.json")

    fresh_db = RetentionDatabase(tmp_path / "restored.db")
    imported_count = fresh_db.import_history_json(exported.read_text(encoding="utf-8"))
    assert imported_count == 1
    assert fresh_db.get_stats()["total_unique_tickets"] == 1

