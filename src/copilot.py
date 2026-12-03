"""Async & sync LLM retention analysis pipeline with zero-key heuristic fallback.

Production pipeline architecture:
1. SHA-256 deduplication lookup in SQLite BEFORE spending any LLM tokens.
2. Local hybrid RAG retrieval over the SaaS retention policy handbook.
3. Structured Pydantic v2 enrichment via `google-genai` (`gemini-2.5-flash`)
   with automatic zero-key offline heuristic fallback.
4. Deterministic policy compliance guardrails (MRR escalation, legal/chargeback
   escalation, 25% discount cap enforcement).
5. Async concurrent batch ingestion via `asyncio.Semaphore` + `asyncio.gather`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional

from dotenv import load_dotenv

from src.database import RetentionDatabase, compute_ticket_hash
from src.rag_engine import PolicyRAGEngine
from src.schemas import (
    BatchRunSummary,
    ChurnCategory,
    LLMAnalysisPayload,
    PolicyChunk,
    RetentionAnalysisResult,
    RetentionOffer,
    SentimentType,
    TicketInput,
    UrgencyLevel,
)

load_dotenv()
logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
HIGH_VALUE_MRR_THRESHOLD = 2500.0
MAX_AUTHORIZED_DISCOUNT_PCT = 25
CRITICAL_RISK_THRESHOLD = 85

LEGAL_OR_CHARGEBACK_PATTERNS = re.compile(
    r"\b(lawsuit|legal counsel|attorney|lawyer|gdpr|soc2|data breach|"
    r"regulatory|chargeback|dispute with (my|our) bank|credit card dispute)\b",
    re.IGNORECASE,
)

KNOWN_COMPETITORS = [
    "Mixpanel",
    "Amplitude",
    "Looker",
    "Tableau",
    "Datadog",
    "HubSpot",
    "Zendesk",
    "Segment",
    "PostHog",
    "Heap",
]

DRIVER_LEXICONS: dict[ChurnCategory, list[str]] = {
    "billing_dispute": [
        "double charged", "duplicate charge", "overcharged", "invoice", "refund",
        "auto-renew", "auto renew", "unauthorized charge", "billing error",
        "chargeback", "charged twice",
    ],
    "pricing_budget": [
        "budget", "expensive", "pricing", "price", "cost", "too much", "cut costs",
        "tightening", "roi", "cheaper", "discount", "afford", "finance team",
    ],
    "competitor_switch": [
        "mixpanel", "amplitude", "looker", "tableau", "datadog", "hubspot",
        "posthog", "heap", "competitor", "switching to", "migrating to", "quote from",
    ],
    "feature_gap": [
        "snowflake", "bigquery", "salesforce", "sso", "saml", "rbac", "integration",
        "missing feature", "api limit", "webhook", "doesn't support", "does not support",
        "roadmap", "custom permissions",
    ],
    "support_experience": [
        "support", "unresponsive", "slow response", "ticket sat", "no reply",
        "terrible service", "sla", "ignored", "escalate", "runaround",
    ],
    "low_adoption": [
        "onboarding", "not using", "barely use", "team doesn't use", "hard to learn",
        "too complex", "adoption", "training", "steep learning curve", "unused seats",
    ],
    "business_change": [
        "seasonal", "pause", "downsizing", "layoffs", "restructuring", "acquired",
        "winding down", "project ended", "freeze", "slow season", "hibernate",
    ],
    "technical_reliability": [
        "outage", "downtime", "crashed", "broken", "bug", "bugs", "slow dashboard",
        "data loss", "sync failed", "unreliable", "latency",
    ],
}

DRIVER_TO_POLICY: dict[ChurnCategory, str] = {
    "pricing_budget": "POL-001",
    "billing_dispute": "POL-002",
    "feature_gap": "POL-003",
    "competitor_switch": "POL-004",
    "support_experience": "POL-005",
    "low_adoption": "POL-005",
    "business_change": "POL-006",
    "technical_reliability": "POL-005",
}


class RetentionCoPilot:
    """End-to-end B2B SaaS Retention & Churn Co-Pilot engine."""

    def __init__(
        self,
        db: Optional[RetentionDatabase] = None,
        rag: Optional[PolicyRAGEngine] = None,
        api_key: Optional[str] = None,
        model_name: str = DEFAULT_GEMINI_MODEL,
        offline_mode: bool = False,
        max_concurrency: int = 5,
    ) -> None:
        self.db = db or RetentionDatabase()
        self.rag = rag or PolicyRAGEngine()
        self.api_key = (
            api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
        )
        self.model_name = model_name
        self.offline_mode = offline_mode or not bool(self.api_key)
        self.max_concurrency = max(1, max_concurrency)
        self._genai_client = None

        if not self.offline_mode:
            self._init_gemini_client()

    def _init_gemini_client(self) -> None:
        try:
            from google import genai

            self._genai_client = genai.Client(api_key=self.api_key)
        except Exception as exc:  # pragma: no cover - optional runtime dependency check
            logger.warning("Gemini SDK unavailable (%s); using offline heuristic fallback.", exc)
            self.offline_mode = True
            self._genai_client = None

    @property
    def is_gemini_active(self) -> bool:
        return not self.offline_mode and self._genai_client is not None

    def analyze_ticket(
        self,
        ticket: TicketInput,
        force_refresh: bool = False,
        top_k_policies: int = 3,
    ) -> RetentionAnalysisResult:
        """Synchronous analysis of a single customer ticket or call transcript."""
        start = time.perf_counter()
        content_hash = compute_ticket_hash(ticket)

        # 1. SHA-256 Deduplication Gate — zero tokens spent on duplicates
        if not force_refresh:
            cached = self.db.get_by_hash(content_hash)
            if cached is not None:
                self.db.record_cache_hit(content_hash, ticket.ticket_id)
                elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
                return cached.model_copy(
                    update={
                        "ticket": ticket,
                        "was_cached": True,
                        "latency_ms": elapsed_ms,
                    }
                )

        # 2. Local Hybrid RAG Retrieval over SaaS Retention Policy Handbook
        rag_query = f"{ticket.plan_tier} {ticket.channel} {ticket.transcript}"
        retrieved_chunks = self.rag.retrieve(rag_query, top_k=top_k_policies)

        # 3. Structured Enrichment (Gemini 2.5 Flash -> Zero-Key Heuristic Fallback)
        analysis_mode: str = "heuristic_fallback"
        used_model = "offline-heuristic-v1"
        payload: Optional[LLMAnalysisPayload] = None

        if self.is_gemini_active:
            try:
                payload = self._call_gemini(ticket, retrieved_chunks)
                analysis_mode = "gemini"
                used_model = self.model_name
            except Exception as exc:
                logger.warning("Gemini call failed (%s); falling back to heuristic engine.", exc)

        if payload is None:
            payload = self._heuristic_analyze(ticket, retrieved_chunks)
            analysis_mode = "heuristic_fallback"
            used_model = "offline-heuristic-v1"

        # 4. Deterministic Policy Compliance Guardrails
        payload, guardrail_flags = self.apply_guardrails(ticket, payload)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        result = RetentionAnalysisResult(
            ticket=ticket,
            content_hash=content_hash,
            analysis=payload,
            retrieved_chunks=retrieved_chunks,
            analysis_mode=analysis_mode,  # type: ignore[arg-type]
            model_name=used_model,
            was_cached=False,
            guardrail_flags=guardrail_flags,
            processed_at=datetime.now(timezone.utc),
            latency_ms=elapsed_ms,
        )

        # 5. Persist to SQLite
        self.db.save_analysis(result)
        return result

    async def analyze_ticket_async(
        self,
        ticket: TicketInput,
        force_refresh: bool = False,
        top_k_policies: int = 3,
    ) -> RetentionAnalysisResult:
        """Async wrapper executing ticket analysis without blocking the event loop."""
        return await asyncio.to_thread(
            self.analyze_ticket,
            ticket,
            force_refresh,
            top_k_policies,
        )

    async def analyze_batch_async(
        self,
        tickets: list[TicketInput],
        source: str = "manual_batch",
        force_refresh: bool = False,
        record_run: bool = True,
    ) -> BatchRunSummary:
        """Process a support queue concurrently while preserving SHA-256 deduplication.

        In-batch duplicates are detected before fanning out so identical tickets
        in the same batch never trigger parallel duplicate LLM calls.
        """
        start = time.perf_counter()
        if not tickets:
            return BatchRunSummary()

        semaphore = asyncio.Semaphore(self.max_concurrency)
        first_occurrence: dict[str, TicketInput] = {}
        duplicate_tickets: list[tuple[int, TicketInput, str]] = []
        ordered_hashes: list[str] = []

        for idx, ticket in enumerate(tickets):
            h = compute_ticket_hash(ticket)
            ordered_hashes.append(h)
            if h not in first_occurrence:
                first_occurrence[h] = ticket
            else:
                duplicate_tickets.append((idx, ticket, h))

        async def _run_unique(t: TicketInput) -> RetentionAnalysisResult:
            async with semaphore:
                return await self.analyze_ticket_async(t, force_refresh=force_refresh)

        unique_tasks = [_run_unique(t) for t in first_occurrence.values()]
        unique_results = await asyncio.gather(*unique_tasks)
        result_by_hash = {r.content_hash: r for r in unique_results}

        # Reconstruct full ordered result list; mark in-batch duplicates as cache hits
        final_results: list[RetentionAnalysisResult] = []
        seen_in_batch: set[str] = set()
        newly_processed = 0
        dedup_hits = 0

        for ticket, h in zip(tickets, ordered_hashes):
            base_res = result_by_hash[h]
            if h in seen_in_batch:
                self.db.record_cache_hit(h, ticket.ticket_id)
                dedup_hits += 1
                final_results.append(
                    base_res.model_copy(
                        update={"ticket": ticket, "was_cached": True, "latency_ms": 0.2}
                    )
                )
            else:
                seen_in_batch.add(h)
                if base_res.was_cached:
                    dedup_hits += 1
                else:
                    newly_processed += 1
                final_results.append(base_res)

        escalations = sum(1 for r in final_results if r.analysis.escalation_required)
        unique_mrr_at_risk = sum(
            r.ticket.mrr for r in unique_results
        )
        avg_risk = (
            sum(r.analysis.churn_risk_score for r in final_results) / len(final_results)
            if final_results
            else 0.0
        )
        duration_ms = round((time.perf_counter() - start) * 1000, 2)

        if record_run:
            self.db.record_batch_run(
                source=source,
                total_submitted=len(tickets),
                newly_processed=newly_processed,
                deduplicated_hits=dedup_hits,
                escalations_flagged=escalations,
                total_mrr_at_risk=round(unique_mrr_at_risk, 2),
            )

        return BatchRunSummary(
            total_submitted=len(tickets),
            newly_processed=newly_processed,
            deduplicated_hits=dedup_hits,
            escalations_flagged=escalations,
            total_mrr_at_risk=round(unique_mrr_at_risk, 2),
            avg_risk_score=round(avg_risk, 1),
            duration_ms=duration_ms,
            results=final_results,
        )

    def _call_gemini(
        self,
        ticket: TicketInput,
        chunks: list[PolicyChunk],
    ) -> LLMAnalysisPayload:
        """Call Google Gemini (`google-genai`) with Pydantic v2 structured output."""
        from google.genai import types

        policy_context = self.rag.format_context_for_llm(chunks)
        org_context = (
            f"the company's custom retention playbook ({self.rag.source_name})"
            if self.rag.is_custom
            else "CloudPulse SaaS"
        )
        prompt = f"""You are a senior B2B SaaS Retention & Churn Co-Pilot grounded in {org_context}.
Analyze the customer interaction below and return a strictly policy-compliant retention plan.

ACCOUNT METADATA:
- Ticket ID: {ticket.ticket_id}
- Customer: {ticket.customer_name} ({ticket.company})
- Plan Tier: {ticket.plan_tier}
- MRR: ${ticket.mrr:,.2f}
- Tenure: {ticket.tenure_months} months
- Channel: {ticket.channel}

CUSTOMER TRANSCRIPT / TICKET:
\"\"\"
{ticket.transcript}
\"\"\"

RETRIEVED RETENTION POLICY HANDBOOK SECTIONS:
{policy_context}

STRICT INSTRUCTIONS:
1. Diagnose primary_churn_driver and any secondary_drivers accurately.
2. Only recommend offers explicitly authorized by the retrieved policy sections above.
3. Cite exact policy codes (e.g., POL-001, POL-002) in cited_policy_codes and recommended_offers.
4. Never exceed a 25% discount cap. Flag escalation_required=true if MRR >= $2,500, risk >= 85, or legal/chargeback/GDPR/SOC2 threats exist.
5. Write an empathetic, ready-to-send rebuttal_script and a concise CRM-ready crm_summary.
"""
        response = self._genai_client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=LLMAnalysisPayload,
                temperature=0.2,
            ),
        )
        if getattr(response, "parsed", None) is not None:
            parsed = response.parsed
            if isinstance(parsed, LLMAnalysisPayload):
                return parsed
            return LLMAnalysisPayload.model_validate(parsed)

        return LLMAnalysisPayload.model_validate_json(response.text)

    def _heuristic_analyze(
        self,
        ticket: TicketInput,
        chunks: list[PolicyChunk],
    ) -> LLMAnalysisPayload:
        """Zero-key deterministic RAG-grounded heuristic analyzer."""
        text_lower = ticket.transcript.lower()

        # 1. Score churn drivers via weighted lexicon matching
        driver_scores: dict[ChurnCategory, int] = {}
        for driver, terms in DRIVER_LEXICONS.items():
            hits = sum(1 for term in terms if term in text_lower)
            if hits > 0:
                driver_scores[driver] = hits

        if driver_scores:
            ranked = sorted(driver_scores.items(), key=lambda kv: kv[1], reverse=True)
            primary_driver: ChurnCategory = ranked[0][0]
            secondary_drivers: list[ChurnCategory] = [d for d, _ in ranked[1:3]]
        else:
            primary_driver = "pricing_budget"
            secondary_drivers = []

        # 2. Competitor detection
        competitor_mentioned: Optional[str] = None
        for comp in KNOWN_COMPETITORS:
            if comp.lower() in text_lower:
                competitor_mentioned = comp
                break

        # 3. Sentiment & risk scoring
        angry_cues = [
            "unacceptable", "furious", "ridiculous", "scam", "terrible",
            "chargeback", "lawsuit", "attorney", "cancel immediately", "done with",
        ]
        frustrated_cues = [
            "frustrated", "disappointed", "slow", "still waiting", "broken",
            "issue", "problem", "double charged", "overcharged", "unresponsive",
        ]
        cancel_intent_cues = [
            "cancel", "cancellation", "terminate", "close our account",
            "shut down", "not renewing", "switching to", "moving to",
        ]

        angry_hits = sum(1 for c in angry_cues if c in text_lower)
        frustrated_hits = sum(1 for c in frustrated_cues if c in text_lower)
        cancel_hits = sum(1 for c in cancel_intent_cues if c in text_lower)
        has_legal_threat = bool(LEGAL_OR_CHARGEBACK_PATTERNS.search(ticket.transcript))

        if angry_hits > 0 or has_legal_threat:
            sentiment: SentimentType = "angry"
        elif frustrated_hits > 0:
            sentiment = "frustrated"
        elif cancel_hits > 0:
            sentiment = "at_risk"
        else:
            sentiment = "neutral"

        risk = 45
        risk += min(cancel_hits * 12, 24)
        risk += min(angry_hits * 10, 20)
        risk += min(frustrated_hits * 5, 15)
        if competitor_mentioned:
            risk += 10
        if has_legal_threat:
            risk += 18
        if ticket.mrr >= HIGH_VALUE_MRR_THRESHOLD:
            risk += 6
        if ticket.tenure_months <= 3:
            risk += 6
        risk = max(15, min(98, risk))

        if risk >= 85 or has_legal_threat:
            urgency: UrgencyLevel = "critical"
        elif risk >= 70 or ticket.mrr >= HIGH_VALUE_MRR_THRESHOLD:
            urgency = "high"
        elif risk >= 50:
            urgency = "medium"
        else:
            urgency = "low"

        # 4. Extract concise pain points from transcript sentences
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+", ticket.transcript)
            if len(s.strip()) > 18
        ]
        pain_points = sentences[:3] if sentences else [ticket.transcript[:160]]

        # 5. Build RAG-grounded retention offers
        if self.rag.is_custom and chunks:
            offers = self._build_custom_playbook_offers(chunks, ticket)
        else:
            offers = self._build_policy_offers(primary_driver, ticket, competitor_mentioned)
        cited_codes = list(
            dict.fromkeys(
                [o.policy_code for o in offers]
                + [c.policy_code for c in chunks[:2]]
            )
        )

        # 6. Generate empathetic rebuttal script & CRM summary
        primary_offer = offers[0]
        driver_label = primary_driver.replace("_", " ")
        brand_ref = "our platform" if self.rag.is_custom else "CloudPulse"
        rebuttal = (
            f"Hi {ticket.customer_name}, thank you for sharing this candid feedback about "
            f"{ticket.company}'s experience with {brand_ref}. I completely understand your "
            f"concerns regarding {driver_label}, and we want to make this right immediately. "
            f"Under our retention policy ({primary_offer.policy_code}), I can offer you "
            f"{primary_offer.offer_title}: {primary_offer.details} "
            f"Would you be open to a quick 15-minute call today so we can put this in place "
            f"and ensure {ticket.company} gets full value without disruption?"
        )

        comp_note = f" Competitor mentioned: {competitor_mentioned}." if competitor_mentioned else ""
        crm_summary = (
            f"[{ticket.ticket_id}] {ticket.company} ({ticket.plan_tier}, ${ticket.mrr:,.0f}/mo MRR, "
            f"{ticket.tenure_months}m tenure) flagged for {driver_label} "
            f"(Risk: {risk}/100, Sentiment: {sentiment}).{comp_note} "
            f"Recommended offer: {primary_offer.offer_title} [{primary_offer.policy_code}]."
        )

        next_actions = [
            f"Send policy-backed rebuttal ({primary_offer.policy_code}) to {ticket.customer_name} within SLA.",
            f"Log churn driver '{primary_driver}' and risk score ({risk}/100) in CRM opportunity record.",
        ]
        if ticket.mrr >= HIGH_VALUE_MRR_THRESHOLD or has_legal_threat or risk >= CRITICAL_RISK_THRESHOLD:
            next_actions.insert(
                0,
                "ESCALATE immediately to Retention Team Lead & Account Executive (POL-007).",
            )

        return LLMAnalysisPayload(
            primary_churn_driver=primary_driver,
            secondary_drivers=secondary_drivers,
            churn_risk_score=risk,
            sentiment=sentiment,
            urgency=urgency,
            key_pain_points=pain_points,
            competitor_mentioned=competitor_mentioned,
            recommended_offers=offers,
            rebuttal_script=rebuttal,
            crm_summary=crm_summary,
            next_best_actions=next_actions,
            escalation_required=False,  # Evaluated deterministically in apply_guardrails
            escalation_reason=None,
            cited_policy_codes=cited_codes,
        )

    def _build_custom_playbook_offers(
        self,
        chunks: list[PolicyChunk],
        ticket: TicketInput,
    ) -> list[RetentionOffer]:
        """Ground offers directly in the top retrieved chunks of a user-uploaded company playbook."""
        offers: list[RetentionOffer] = []
        for chunk in chunks[:2]:
            # Clean markdown formatting for concise offer details
            snippet = re.sub(r"[#*_`]+", "", chunk.content)
            snippet = re.sub(r"\s+", " ", snippet).strip()
            if len(snippet) > 220:
                snippet = snippet[:217].rstrip() + "..."
            pct_match = re.search(r"(\d{1,2})\s*%", chunk.content)
            discount_pct = int(pct_match.group(1)) if pct_match else None
            needs_approval = bool(
                re.search(r"\b(approval|vp|manager|finance|director|escalat)\b", chunk.content, re.I)
                or ticket.mrr >= HIGH_VALUE_MRR_THRESHOLD
            )
            offers.append(
                RetentionOffer(
                    offer_title=chunk.title,
                    policy_code=chunk.policy_code,
                    details=snippet,
                    approval_required=needs_approval,
                    max_discount_pct=discount_pct,
                )
            )
        return offers

    def _build_policy_offers(
        self,
        driver: ChurnCategory,
        ticket: TicketInput,
        competitor: Optional[str],
    ) -> list[RetentionOffer]:
        """Select policy-compliant retention offers strictly from the handbook."""
        if driver == "pricing_budget":
            if ticket.mrr >= HIGH_VALUE_MRR_THRESHOLD:
                return [
                    RetentionOffer(
                        offer_title="Enterprise 25% Annual Renewal Concession",
                        policy_code="POL-001",
                        details="Up to 25% off on a 12-month renewal subject to VP Finance & AE approval.",
                        approval_required=True,
                        max_discount_pct=25,
                    ),
                    RetentionOffer(
                        offer_title="Immediate Seat Right-Sizing",
                        policy_code="POL-001",
                        details="Remove unused licenses immediately to align spend with active users.",
                        approval_required=False,
                    ),
                ]
            if ticket.mrr >= 1000:
                return [
                    RetentionOffer(
                        offer_title="20% Bridge Discount (6 Months) or 25% Annual",
                        policy_code="POL-001",
                        details="20% off for 6 months on current cycle, or 25% off for 6 months with annual commit.",
                        approval_required=False,
                        max_discount_pct=25,
                    ),
                    RetentionOffer(
                        offer_title="Seat Right-Sizing",
                        policy_code="POL-001",
                        details="Remove unused seats immediately without waiting for renewal.",
                        approval_required=False,
                    ),
                ]
            return [
                RetentionOffer(
                    offer_title="20% Bridge Discount (3 Months)",
                    policy_code="POL-001",
                    details="20% off for 3 months with no contract extension required.",
                    approval_required=False,
                    max_discount_pct=20,
                ),
                RetentionOffer(
                    offer_title="Downgrade to Lite Plan ($49/mo)",
                    policy_code="POL-001",
                    details="Preserve historical dashboards and core connectors at $49/month.",
                    approval_required=False,
                ),
            ]

        if driver == "billing_dispute":
            needs_ops = ticket.mrr > 500
            return [
                RetentionOffer(
                    offer_title="Full Duplicate Refund + 1-Month Goodwill Credit",
                    policy_code="POL-002",
                    details="100% refund on verified duplicate/grace-period charge (3–5 business days) plus 1-month credit.",
                    approval_required=needs_ops,
                ),
                RetentionOffer(
                    offer_title="Billing Operations Audit & Proration Review",
                    policy_code="POL-002",
                    details="Expedite invoice audit with billing-ops@cloudpulse.io and issue written confirmation.",
                    approval_required=needs_ops,
                ),
            ]

        if driver == "feature_gap":
            return [
                RetentionOffer(
                    offer_title="Complimentary 60-Min Solutions Engineer Consult",
                    policy_code="POL-003",
                    details="Architecture session to configure API webhooks, Zapier/Make workflows, or SQL views.",
                    approval_required=False,
                ),
                RetentionOffer(
                    offer_title="Early Access Beta + 15% Workaround Credit (3 Months)",
                    policy_code="POL-003",
                    details="Enroll in Q2/Q3 beta roadmap and apply 15% off for 3 months to offset connector costs.",
                    approval_required=False,
                    max_discount_pct=15,
                ),
            ]

        if driver == "competitor_switch":
            comp_str = competitor or "the competing vendor"
            return [
                RetentionOffer(
                    offer_title="2 Months Free on Annual Renewal",
                    policy_code="POL-004",
                    details=f"Eliminate switching costs vs. {comp_str} with 2 complimentary months on annual lock-in.",
                    approval_required=False,
                    max_discount_pct=17,
                ),
                RetentionOffer(
                    offer_title="Verified Price Match (Up to 15%)",
                    policy_code="POL-004",
                    details=f"Match written {comp_str} quote within 15% for 12 months plus free setup optimization audit.",
                    approval_required=True,
                    max_discount_pct=15,
                ),
            ]

        if driver == "business_change":
            return [
                RetentionOffer(
                    offer_title="Account Hibernate Plan ($19/mo up to 90 Days)",
                    policy_code="POL-006",
                    details="Preserve all historical data, dashboards, permissions, and API keys during slowdown.",
                    approval_required=False,
                ),
                RetentionOffer(
                    offer_title="Zero-Penalty Seat Reduction",
                    policy_code="POL-006",
                    details="Reduce immediately to minimum seat tier with one-click reactivation later.",
                    approval_required=False,
                ),
            ]

        # support_experience, low_adoption, technical_reliability
        return [
            RetentionOffer(
                offer_title="24-Hour Executive CSM Rescue + 90-Day Priority SLA",
                policy_code="POL-005",
                details="Assign Senior CSM within 24h, upgrade to 2-hour response SLA for 90 days, and run 2 free training sessions.",
                approval_required=False,
            ),
            RetentionOffer(
                offer_title="1-Month Service Goodwill Credit",
                policy_code="POL-005",
                details="Apply up to 1 month free credit for verified SLA breaches or extended P1 outages.",
                approval_required=ticket.mrr >= 1000,
            ),
        ]

    def apply_guardrails(
        self,
        ticket: TicketInput,
        payload: LLMAnalysisPayload,
    ) -> tuple[LLMAnalysisPayload, list[str]]:
        """Enforce hard POL-007 compliance guardrails on LLM or heuristic outputs."""
        flags: list[str] = []
        escalation_reasons: list[str] = []

        if payload.escalation_required and payload.escalation_reason:
            escalation_reasons.append(payload.escalation_reason)

        # Rule 1: High-value account escalation (MRR >= $2,500)
        if ticket.mrr >= HIGH_VALUE_MRR_THRESHOLD:
            flags.append("POL-007: High-value account (MRR >= $2,500) auto-escalated.")
            escalation_reasons.append(
                f"High-value account (${ticket.mrr:,.0f}/mo MRR >= $2,500 threshold)."
            )

        # Rule 2: Critical churn risk escalation (>= 85/100)
        if payload.churn_risk_score >= CRITICAL_RISK_THRESHOLD:
            flags.append("POL-007: Critical churn risk (>= 85) auto-escalated.")
            escalation_reasons.append(
                f"Critical churn risk score ({payload.churn_risk_score}/100)."
            )

        # Rule 3: Legal, GDPR, SOC2, or chargeback threat detection
        legal_match = LEGAL_OR_CHARGEBACK_PATTERNS.search(ticket.transcript)
        if legal_match:
            term = legal_match.group(0)
            flags.append(f"POL-007: Legal/chargeback trigger detected ('{term}').")
            escalation_reasons.append(
                f"Compliance/legal trigger detected in transcript ('{term}')."
            )

        # Rule 4: Enforce hard 25% discount cap across all recommended offers
        sanitized_offers: list[RetentionOffer] = []
        for offer in payload.recommended_offers:
            if (
                offer.max_discount_pct is not None
                and offer.max_discount_pct > MAX_AUTHORIZED_DISCOUNT_PCT
            ):
                flags.append(
                    f"POL-001: Capped unauthorized {offer.max_discount_pct}% discount "
                    f"to {MAX_AUTHORIZED_DISCOUNT_PCT}% and flagged VP Finance approval."
                )
                offer = offer.model_copy(
                    update={
                        "max_discount_pct": MAX_AUTHORIZED_DISCOUNT_PCT,
                        "approval_required": True,
                    }
                )
            sanitized_offers.append(offer)

        # Rule 5: Filter out hallucinated policy codes not in the handbook
        valid_codes = self.rag.valid_policy_codes
        cleaned_codes = [c for c in payload.cited_policy_codes if c in valid_codes]
        if escalation_reasons and "POL-007" in valid_codes and "POL-007" not in cleaned_codes:
            cleaned_codes.append("POL-007")
        if len(cleaned_codes) < len(payload.cited_policy_codes):
            flags.append("POL-007: Removed unrecognized policy code citation(s).")

        should_escalate = payload.escalation_required or bool(escalation_reasons)
        merged_reason = " | ".join(dict.fromkeys(escalation_reasons)) if escalation_reasons else None

        updated = payload.model_copy(
            update={
                "recommended_offers": sanitized_offers,
                "escalation_required": should_escalate,
                "escalation_reason": merged_reason,
                "cited_policy_codes": cleaned_codes,
                "urgency": "critical" if (legal_match or payload.churn_risk_score >= 85) else payload.urgency,
            }
        )
        return updated, flags
