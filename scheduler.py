"""APScheduler background worker for automated support queue processing.

Polls `data/queue_inbox/` for incoming JSON/CSV ticket drops on a configurable
interval, runs async concurrent ingestion with SHA-256 deduplication, archives
processed files into `data/queue_processed/`, and refreshes the Markdown digest.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler

from src.copilot import RetentionCoPilot
from src.database import RetentionDatabase
from src.sample_data import get_batch_queue_with_duplicates
from src.schemas import TicketInput

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("retention.scheduler")

BASE_DIR = Path(__file__).resolve().parent
INBOX_DIR = BASE_DIR / "data" / "queue_inbox"
PROCESSED_DIR = BASE_DIR / "data" / "queue_processed"
EXPORTS_DIR = BASE_DIR / "exports"


def load_queue_file(path: Path) -> list[TicketInput]:
    """Load TicketInput items from a JSON or CSV drop file."""
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        payload = json.loads(raw)
        if isinstance(payload, dict) and "tickets" in payload:
            payload = payload["tickets"]
        return [TicketInput.model_validate(item) for item in payload]

    tickets: list[TicketInput] = []
    with path.open("r", encoding="utf-8", newline="") as fh:
        for idx, row in enumerate(csv.DictReader(fh), 1):
            tickets.append(
                TicketInput(
                    ticket_id=row.get("ticket_id") or f"SCH-{idx:04d}",
                    customer_name=row.get("customer_name") or "Unknown",
                    company=row.get("company") or "Unknown",
                    plan_tier=row.get("plan_tier") or "Growth",
                    mrr=float(row.get("mrr") or 0.0),
                    tenure_months=int(row.get("tenure_months") or 6),
                    channel=row.get("channel") or "support_ticket",  # type: ignore[arg-type]
                    transcript=row.get("transcript") or "",
                )
            )
    return tickets


def process_inbox_job(
    offline_mode: bool = False,
    demo_if_empty: bool = False,
    db_path: Path | None = None,
) -> None:
    """Single scheduled job execution: ingest inbox drops & refresh CRM export."""
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

    db = RetentionDatabase(db_path) if db_path else RetentionDatabase()
    copilot = RetentionCoPilot(db=db, offline_mode=offline_mode)

    drop_files = sorted(
        p for p in INBOX_DIR.iterdir() if p.is_file() and p.suffix.lower() in {".json", ".csv"}
    )

    if not drop_files:
        if demo_if_empty:
            logger.info("Inbox empty; running built-in demo queue (10 tickets, 2 duplicates)...")
            summary = asyncio.run(
                copilot.analyze_batch_async(
                    get_batch_queue_with_duplicates(),
                    source="scheduler:demo_queue",
                )
            )
            logger.info(
                "Demo batch complete: submitted=%d new=%d dedup=%d escalations=%d",
                summary.total_submitted,
                summary.newly_processed,
                summary.deduplicated_hits,
                summary.escalations_flagged,
            )
        else:
            logger.info("Inbox empty (%s). Waiting for next tick.", INBOX_DIR)
            return
    else:
        for file_path in drop_files:
            try:
                tickets = load_queue_file(file_path)
                summary = asyncio.run(
                    copilot.analyze_batch_async(tickets, source=f"scheduler:{file_path.name}")
                )
                logger.info(
                    "Processed %s: submitted=%d new=%d dedup=%d escalations=%d",
                    file_path.name,
                    summary.total_submitted,
                    summary.newly_processed,
                    summary.deduplicated_hits,
                    summary.escalations_flagged,
                )
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                shutil.move(str(file_path), str(PROCESSED_DIR / f"{stamp}_{file_path.name}"))
            except Exception as exc:
                logger.exception("Failed processing %s: %s", file_path.name, exc)

    # Refresh CRM CSV export automatically after each ingestion run
    csv_out = db.export_to_csv(EXPORTS_DIR / "latest_crm_retention.csv")
    logger.info("Updated CRM export: %s", csv_out)


def main() -> None:
    parser = argparse.ArgumentParser(description="ChurnShield APScheduler Background Worker")
    parser.add_argument("--interval-minutes", type=int, default=15, help="Polling interval in minutes.")
    parser.add_argument("--once", action="store_true", help="Run one cycle immediately and exit.")
    parser.add_argument("--demo", action="store_true", help="Run built-in sample queue when inbox is empty.")
    parser.add_argument("--offline", action="store_true", help="Force zero-key offline heuristic mode.")
    args = parser.parse_args()

    if args.once:
        process_inbox_job(offline_mode=args.offline, demo_if_empty=args.demo)
        return

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        process_inbox_job,
        "interval",
        minutes=args.interval_minutes,
        kwargs={"offline_mode": args.offline, "demo_if_empty": args.demo},
        next_run_time=datetime.now(timezone.utc),
        id="retention_queue_poller",
    )
    logger.info(
        "Scheduler started (polling %s every %d min). Press Ctrl+C to stop.",
        INBOX_DIR,
        args.interval_minutes,
    )
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped cleanly.")


if __name__ == "__main__":
    main()
