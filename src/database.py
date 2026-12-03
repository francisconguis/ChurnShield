"""SQLite persistence and SHA-256 ticket deduplication layer."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from src.schemas import RetentionAnalysisResult, TicketInput

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "retention_copilot.db"


def compute_ticket_hash(ticket: TicketInput) -> str:
    """Compute a deterministic SHA-256 fingerprint for ticket deduplication.

    Normalizes whitespace and case in the transcript alongside company and plan
    so repeated submissions of the same ticket never waste LLM tokens.
    """
    normalized_transcript = re.sub(r"\s+", " ", ticket.transcript.strip().lower())
    normalized_company = re.sub(r"\s+", " ", ticket.company.strip().lower())
    normalized_tier = ticket.plan_tier.strip().lower()
    canonical = f"{normalized_company}|{normalized_tier}|{normalized_transcript}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class RetentionDatabase:
    """SQLite storage layer for retention analyses, dedup cache hits, and batch runs."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS analyses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content_hash TEXT NOT NULL UNIQUE,
                    ticket_id TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    company TEXT NOT NULL,
                    plan_tier TEXT NOT NULL,
                    mrr REAL NOT NULL,
                    tenure_months INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    transcript TEXT NOT NULL,
                    primary_churn_driver TEXT NOT NULL,
                    churn_risk_score INTEGER NOT NULL,
                    sentiment TEXT NOT NULL,
                    urgency TEXT NOT NULL,
                    escalation_required INTEGER NOT NULL DEFAULT 0,
                    analysis_mode TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    processed_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_analyses_hash ON analyses(content_hash);
                CREATE INDEX IF NOT EXISTS idx_analyses_driver ON analyses(primary_churn_driver);
                CREATE INDEX IF NOT EXISTS idx_analyses_risk ON analyses(churn_risk_score DESC);

                CREATE TABLE IF NOT EXISTS dedup_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content_hash TEXT NOT NULL,
                    ticket_id TEXT NOT NULL,
                    hit_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS batch_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    total_submitted INTEGER NOT NULL,
                    newly_processed INTEGER NOT NULL,
                    deduplicated_hits INTEGER NOT NULL,
                    escalations_flagged INTEGER NOT NULL,
                    total_mrr_at_risk REAL NOT NULL,
                    run_at TEXT NOT NULL
                );
                """
            )

    def get_by_hash(self, content_hash: str) -> Optional[RetentionAnalysisResult]:
        """Look up a previously analyzed ticket by its SHA-256 content hash."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT result_json FROM analyses WHERE content_hash = ?",
                (content_hash,),
            ).fetchone()
        if not row:
            return None
        return RetentionAnalysisResult.model_validate_json(row["result_json"])

    def save_analysis(self, result: RetentionAnalysisResult) -> None:
        """Persist or update a RetentionAnalysisResult in SQLite."""
        now_iso = datetime.now(timezone.utc).isoformat()
        payload_json = result.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO analyses (
                    content_hash, ticket_id, customer_name, company, plan_tier,
                    mrr, tenure_months, channel, transcript, primary_churn_driver,
                    churn_risk_score, sentiment, urgency, escalation_required,
                    analysis_mode, model_name, result_json, processed_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(content_hash) DO UPDATE SET
                    ticket_id = excluded.ticket_id,
                    primary_churn_driver = excluded.primary_churn_driver,
                    churn_risk_score = excluded.churn_risk_score,
                    sentiment = excluded.sentiment,
                    urgency = excluded.urgency,
                    escalation_required = excluded.escalation_required,
                    analysis_mode = excluded.analysis_mode,
                    model_name = excluded.model_name,
                    result_json = excluded.result_json,
                    processed_at = excluded.processed_at
                """,
                (
                    result.content_hash,
                    result.ticket.ticket_id,
                    result.ticket.customer_name,
                    result.ticket.company,
                    result.ticket.plan_tier,
                    result.ticket.mrr,
                    result.ticket.tenure_months,
                    result.ticket.channel,
                    result.ticket.transcript,
                    result.analysis.primary_churn_driver,
                    result.analysis.churn_risk_score,
                    result.analysis.sentiment,
                    result.analysis.urgency,
                    int(result.analysis.escalation_required),
                    result.analysis_mode,
                    result.model_name,
                    payload_json,
                    result.processed_at.isoformat(),
                    now_iso,
                ),
            )

    def record_cache_hit(self, content_hash: str, ticket_id: str) -> None:
        """Log a SHA-256 deduplication hit for token-savings telemetry."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO dedup_events (content_hash, ticket_id, hit_at) VALUES (?, ?, ?)",
                (content_hash, ticket_id, datetime.now(timezone.utc).isoformat()),
            )

    def record_batch_run(
        self,
        source: str,
        total_submitted: int,
        newly_processed: int,
        deduplicated_hits: int,
        escalations_flagged: int,
        total_mrr_at_risk: float,
    ) -> None:
        """Record batch ingestion run telemetry."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO batch_runs (
                    source, total_submitted, newly_processed, deduplicated_hits,
                    escalations_flagged, total_mrr_at_risk, run_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source,
                    total_submitted,
                    newly_processed,
                    deduplicated_hits,
                    escalations_flagged,
                    total_mrr_at_risk,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def list_analyses(
        self,
        limit: int = 100,
        driver_filter: Optional[str] = None,
        min_risk: int = 0,
        escalation_only: bool = False,
    ) -> list[RetentionAnalysisResult]:
        """Query stored retention analyses with optional filters."""
        clauses: list[str] = ["churn_risk_score >= ?"]
        params: list[Any] = [min_risk]

        if driver_filter and driver_filter != "all":
            clauses.append("primary_churn_driver = ?")
            params.append(driver_filter)
        if escalation_only:
            clauses.append("escalation_required = 1")

        where_sql = " AND ".join(clauses)
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT result_json FROM analyses
                WHERE {where_sql}
                ORDER BY processed_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()

        return [RetentionAnalysisResult.model_validate_json(r["result_json"]) for r in rows]

    def get_stats(self) -> dict[str, Any]:
        """Compute aggregate KPIs for the dashboard, CLI stats, and digest."""
        with self._connect() as conn:
            totals = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_unique_tickets,
                    COALESCE(SUM(mrr), 0.0) AS total_mrr_at_risk,
                    COALESCE(AVG(churn_risk_score), 0.0) AS avg_risk_score,
                    COALESCE(SUM(escalation_required), 0) AS total_escalations
                FROM analyses
                """
            ).fetchone()

            dedup_row = conn.execute(
                "SELECT COUNT(*) AS dedup_hits FROM dedup_events"
            ).fetchone()

            driver_rows = conn.execute(
                """
                SELECT
                    primary_churn_driver AS driver,
                    COUNT(*) AS count,
                    COALESCE(SUM(mrr), 0.0) AS mrr_at_risk,
                    COALESCE(AVG(churn_risk_score), 0.0) AS avg_risk
                FROM analyses
                GROUP BY primary_churn_driver
                ORDER BY count DESC
                """
            ).fetchall()

            tier_rows = conn.execute(
                """
                SELECT
                    plan_tier,
                    COUNT(*) AS count,
                    COALESCE(SUM(mrr), 0.0) AS mrr_at_risk
                FROM analyses
                GROUP BY plan_tier
                ORDER BY mrr_at_risk DESC
                """
            ).fetchall()

            batch_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM batch_runs"
            ).fetchone()["cnt"]

        unique_tickets = int(totals["total_unique_tickets"])
        dedup_hits = int(dedup_row["dedup_hits"])
        total_requests = unique_tickets + dedup_hits
        dedup_rate = (dedup_hits / total_requests * 100.0) if total_requests else 0.0
        # Conservative estimate: ~1,200 tokens saved per deduplicated ticket
        estimated_tokens_saved = dedup_hits * 1200

        return {
            "total_unique_tickets": unique_tickets,
            "dedup_hits": dedup_hits,
            "dedup_rate_pct": round(dedup_rate, 1),
            "estimated_tokens_saved": estimated_tokens_saved,
            "total_mrr_at_risk": round(float(totals["total_mrr_at_risk"]), 2),
            "avg_risk_score": round(float(totals["avg_risk_score"]), 1),
            "total_escalations": int(totals["total_escalations"]),
            "batch_runs": int(batch_count),
            "by_driver": [dict(r) for r in driver_rows],
            "by_tier": [dict(r) for r in tier_rows],
        }

    def export_to_json(self, output_path: str | Path) -> Path:
        """Export all persisted analyses to a structured JSON file."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        records = [r.model_dump(mode="json") for r in self.list_analyses(limit=10000)]
        target.write_text(json.dumps(records, indent=2), encoding="utf-8")
        return target

    def export_to_csv(self, output_path: str | Path) -> Path:
        """Export CRM-ready flattened rows to a CSV file."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        records = self.list_analyses(limit=10000)

        fieldnames = [
            "ticket_id",
            "company",
            "customer_name",
            "plan_tier",
            "mrr",
            "tenure_months",
            "channel",
            "primary_churn_driver",
            "churn_risk_score",
            "sentiment",
            "urgency",
            "escalation_required",
            "escalation_reason",
            "competitor_mentioned",
            "cited_policy_codes",
            "recommended_offers",
            "crm_summary",
            "analysis_mode",
            "content_hash",
            "processed_at",
        ]

        with target.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for rec in records:
                writer.writerow(
                    {
                        "ticket_id": rec.ticket.ticket_id,
                        "company": rec.ticket.company,
                        "customer_name": rec.ticket.customer_name,
                        "plan_tier": rec.ticket.plan_tier,
                        "mrr": rec.ticket.mrr,
                        "tenure_months": rec.ticket.tenure_months,
                        "channel": rec.ticket.channel,
                        "primary_churn_driver": rec.analysis.primary_churn_driver,
                        "churn_risk_score": rec.analysis.churn_risk_score,
                        "sentiment": rec.analysis.sentiment,
                        "urgency": rec.analysis.urgency,
                        "escalation_required": rec.analysis.escalation_required,
                        "escalation_reason": rec.analysis.escalation_reason or "",
                        "competitor_mentioned": rec.analysis.competitor_mentioned or "",
                        "cited_policy_codes": ", ".join(rec.analysis.cited_policy_codes),
                        "recommended_offers": " | ".join(
                            f"[{o.policy_code}] {o.offer_title}"
                            for o in rec.analysis.recommended_offers
                        ),
                        "crm_summary": rec.analysis.crm_summary,
                        "analysis_mode": rec.analysis_mode,
                        "content_hash": rec.content_hash,
                        "processed_at": rec.processed_at.isoformat(),
                    }
                )
        return target

    def import_history_json(self, raw_json: str) -> int:
        """Import previously exported ChurnShield JSON analyses into SQLite."""
        data = json.loads(raw_json)
        if not isinstance(data, list):
            raise ValueError("History JSON must be a list of RetentionAnalysisResult records.")
        imported = 0
        for item in data:
            record = RetentionAnalysisResult.model_validate(item)
            self.save_analysis(record)
            imported += 1
        return imported

    def clear_all(self) -> None:
        """Delete all stored records (primarily for testing or demo reset)."""
        with self._connect() as conn:
            conn.execute("DELETE FROM analyses;")
            conn.execute("DELETE FROM dedup_events;")
            conn.execute("DELETE FROM batch_runs;")
