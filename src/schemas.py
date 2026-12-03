"""Pydantic v2 schemas for structured LLM outputs, RAG chunks, and CRM logs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

ChurnCategory = Literal[
    "pricing_budget",
    "billing_dispute",
    "feature_gap",
    "competitor_switch",
    "support_experience",
    "low_adoption",
    "business_change",
    "technical_reliability",
]

UrgencyLevel = Literal["low", "medium", "high", "critical"]
SentimentType = Literal["positive", "neutral", "frustrated", "angry", "at_risk"]
ChannelType = Literal["call_transcript", "support_ticket", "email", "chat"]


class PolicyChunk(BaseModel):
    """A retrieved section from the SaaS retention policy handbook."""

    model_config = ConfigDict(extra="ignore")

    chunk_id: str = Field(..., description="Unique chunk identifier.")
    policy_code: str = Field(..., description="Policy code, e.g. POL-001.")
    title: str = Field(..., description="Policy section title.")
    section: str = Field(default="", description="Subsection heading if present.")
    content: str = Field(..., description="Markdown content of the chunk.")
    keywords: list[str] = Field(default_factory=list, description="Extracted keywords.")
    score: float = Field(default=0.0, ge=0.0, description="Hybrid retrieval relevance score.")


class TicketInput(BaseModel):
    """Normalized incoming customer cancellation ticket or call transcript."""

    model_config = ConfigDict(extra="ignore")

    ticket_id: str = Field(..., min_length=1, description="External ticket or call ID.")
    customer_name: str = Field(..., min_length=1, description="Customer contact name.")
    company: str = Field(..., min_length=1, description="Customer organization name.")
    plan_tier: str = Field(default="Growth", description="SaaS subscription tier.")
    mrr: float = Field(default=0.0, ge=0.0, description="Monthly Recurring Revenue in USD.")
    tenure_months: int = Field(default=6, ge=0, description="Customer tenure in months.")
    channel: ChannelType = Field(default="support_ticket", description="Source channel.")
    transcript: str = Field(..., min_length=10, description="Raw call transcript or ticket text.")
    submitted_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when ticket was submitted.",
    )

    @field_validator("transcript")
    @classmethod
    def strip_transcript(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Transcript must contain at least 10 non-whitespace characters.")
        return cleaned


class RetentionOffer(BaseModel):
    """An approved retention offer grounded in the SaaS policy handbook."""

    model_config = ConfigDict(extra="ignore")

    offer_title: str = Field(..., description="Short name of the retention offer.")
    policy_code: str = Field(..., description="Handbook policy code authorizing this offer.")
    details: str = Field(..., description="Exact terms and execution details for the agent.")
    approval_required: bool = Field(
        default=False,
        description="Whether manager, AE, or VP Finance sign-off is required.",
    )
    max_discount_pct: Optional[int] = Field(
        default=None,
        ge=0,
        le=100,
        description="Discount percentage if applicable.",
    )


class LLMAnalysisPayload(BaseModel):
    """Structured retention diagnosis returned by Gemini or the offline heuristic engine."""

    model_config = ConfigDict(extra="ignore")

    primary_churn_driver: ChurnCategory = Field(
        ..., description="Most important root cause behind churn risk."
    )
    secondary_drivers: list[ChurnCategory] = Field(
        default_factory=list,
        description="Additional contributing churn drivers.",
    )
    churn_risk_score: int = Field(
        ..., ge=0, le=100, description="Estimated churn probability from 0 to 100."
    )
    sentiment: SentimentType = Field(..., description="Customer emotional sentiment.")
    urgency: UrgencyLevel = Field(..., description="Operational response urgency.")
    key_pain_points: list[str] = Field(
        default_factory=list,
        description="Concise bullet points summarizing customer objections.",
    )
    competitor_mentioned: Optional[str] = Field(
        default=None,
        description="Named competitor if mentioned by the customer.",
    )
    recommended_offers: list[RetentionOffer] = Field(
        default_factory=list,
        description="Policy-backed retention offers tailored to this account.",
    )
    rebuttal_script: str = Field(
        ..., description="Empathetic, policy-compliant response script for the specialist."
    )
    crm_summary: str = Field(
        ..., description="Concise CRM-ready ticket/call summary note."
    )
    next_best_actions: list[str] = Field(
        default_factory=list,
        description="Ordered checklist of follow-up actions for the retention team.",
    )
    escalation_required: bool = Field(
        default=False,
        description="True when human-in-the-loop escalation is mandatory.",
    )
    escalation_reason: Optional[str] = Field(
        default=None,
        description="Explanation of why escalation was triggered.",
    )
    cited_policy_codes: list[str] = Field(
        default_factory=list,
        description="Policy codes cited from the retrieved playbook chunks.",
    )


class RetentionAnalysisResult(BaseModel):
    """Full persisted retention analysis record with metadata, RAG chunks, and guardrails."""

    model_config = ConfigDict(extra="ignore")

    ticket: TicketInput
    content_hash: str = Field(..., description="SHA-256 hash used for deduplication.")
    analysis: LLMAnalysisPayload
    retrieved_chunks: list[PolicyChunk] = Field(default_factory=list)
    analysis_mode: Literal["gemini", "heuristic_fallback"] = Field(
        default="heuristic_fallback"
    )
    model_name: str = Field(default="offline-heuristic-v1")
    was_cached: bool = Field(
        default=False,
        description="True if served from SQLite SHA-256 deduplication cache.",
    )
    guardrail_flags: list[str] = Field(
        default_factory=list,
        description="Policy compliance guardrails triggered during post-processing.",
    )
    processed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
    )
    latency_ms: float = Field(default=0.0, ge=0.0)


class BatchRunSummary(BaseModel):
    """Aggregate report returned after processing a batch support queue."""

    model_config = ConfigDict(extra="ignore")

    total_submitted: int = Field(default=0, ge=0)
    newly_processed: int = Field(default=0, ge=0)
    deduplicated_hits: int = Field(default=0, ge=0)
    escalations_flagged: int = Field(default=0, ge=0)
    total_mrr_at_risk: float = Field(default=0.0, ge=0.0)
    avg_risk_score: float = Field(default=0.0, ge=0.0, le=100.0)
    duration_ms: float = Field(default=0.0, ge=0.0)
    results: list[RetentionAnalysisResult] = Field(default_factory=list)
