"""Rich + Typer CLI for AI Retention & Churn Co-Pilot.

Commands:
  python cli.py analyze   - Analyze a single ticket (--text, --file, or --sample)
  python cli.py batch     - Async concurrent batch queue processing with SHA-256 dedup
  python cli.py stats     - Display SQLite KPIs, churn driver breakdown & dedup savings
  python cli.py digest    - Generate an executive retention digest (terminal or Markdown)
  python cli.py export    - Export CRM-ready retention analyses to CSV or JSON
"""

from __future__ import annotations

import asyncio
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.copilot import RetentionCoPilot
from src.database import RetentionDatabase
from src.sample_data import get_batch_queue_with_duplicates, get_sample_tickets
from src.schemas import TicketInput

app = typer.Typer(
    name="copilot",
    help="AI Retention & Churn Co-Pilot CLI — B2B SaaS churn diagnosis, RAG offers & batch ops.",
    no_args_is_help=True,
)
console = Console()


def _build_copilot(db_path: Optional[Path], offline: bool) -> RetentionCoPilot:
    db = RetentionDatabase(db_path) if db_path else RetentionDatabase()
    return RetentionCoPilot(db=db, offline_mode=offline)


def _load_tickets_from_file(path: Path) -> list[TicketInput]:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, dict) and "tickets" in data:
            data = data["tickets"]
        return [TicketInput.model_validate(item) for item in data]

    if path.suffix.lower() == ".csv":
        tickets: list[TicketInput] = []
        with path.open("r", encoding="utf-8", newline="") as fh:
            for idx, row in enumerate(csv.DictReader(fh), 1):
                tickets.append(
                    TicketInput(
                        ticket_id=row.get("ticket_id") or f"CSV-{idx:04d}",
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

    raise typer.BadParameter("Unsupported file format. Use .json or .csv.")


@app.command()
def analyze(
    text: Optional[str] = typer.Option(None, "--text", "-t", help="Raw transcript or ticket text."),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="Path to a text file containing the transcript."),
    sample: Optional[str] = typer.Option(None, "--sample", "-s", help="Sample ticket ID (e.g. TKT-1001)."),
    company: str = typer.Option("Acme SaaS Corp", "--company", help="Customer company name."),
    customer: str = typer.Option("Alex Rivera", "--customer", help="Customer contact name."),
    tier: str = typer.Option("Growth", "--tier", help="Subscription tier."),
    mrr: float = typer.Option(850.0, "--mrr", help="Monthly Recurring Revenue in USD."),
    tenure: int = typer.Option(9, "--tenure", help="Customer tenure in months."),
    offline: bool = typer.Option(False, "--offline", help="Force zero-key offline heuristic fallback."),
    force: bool = typer.Option(False, "--force", help="Bypass SHA-256 deduplication cache."),
    db_path: Optional[Path] = typer.Option(None, "--db", help="Optional custom SQLite DB path."),
) -> None:
    """Analyze a single customer ticket or cancellation call transcript."""
    ticket: Optional[TicketInput] = None

    if sample:
        lookup = {t.ticket_id.upper(): t for t in get_sample_tickets()}
        ticket = lookup.get(sample.upper())
        if ticket is None:
            console.print(f"[red]Unknown sample ID '{sample}'. Available: {', '.join(lookup)}[/red]")
            raise typer.Exit(code=1)
    else:
        transcript = text
        if file:
            transcript = file.read_text(encoding="utf-8")
        if not transcript:
            console.print("[red]Provide --text, --file, or --sample (e.g. --sample TKT-1001).[/red]")
            raise typer.Exit(code=1)
        ticket = TicketInput(
            ticket_id=f"CLI-{datetime.now(timezone.utc).strftime('%H%M%S')}",
            customer_name=customer,
            company=company,
            plan_tier=tier,
            mrr=mrr,
            tenure_months=tenure,
            channel="support_ticket",
            transcript=transcript,
        )

    copilot = _build_copilot(db_path, offline)
    res = copilot.analyze_ticket(ticket, force_refresh=force)
    a = res.analysis

    badge = "[bold green]⚡ CACHE HIT (SHA-256)[/bold green]" if res.was_cached else f"[bold cyan]🧠 {res.analysis_mode}[/bold cyan]"
    risk_color = "red" if a.churn_risk_score >= 85 else "yellow" if a.churn_risk_score >= 60 else "green"

    header = (
        f"[bold]{res.ticket.company}[/bold] ({res.ticket.ticket_id}) | "
        f"MRR: [bold]${res.ticket.mrr:,.0f}[/bold] | Tier: {res.ticket.plan_tier}\n"
        f"Driver: [bold magenta]{a.primary_churn_driver}[/bold magenta] | "
        f"Risk: [bold {risk_color}]{a.churn_risk_score}/100[/bold {risk_color}] | "
        f"Urgency: [bold]{a.urgency.upper()}[/bold] | Engine: {badge}"
    )
    console.print(Panel(header, title="AI Retention & Churn Co-Pilot", border_style="cyan"))

    if a.escalation_required:
        console.print(
            Panel(
                f"[bold red]ESCALATION REQUIRED (POL-007):[/bold red] {a.escalation_reason}",
                border_style="red",
            )
        )

    offers_table = Table(title="Approved Policy-Grounded Retention Offers", show_lines=True)
    offers_table.add_column("Policy", style="cyan", no_wrap=True)
    offers_table.add_column("Offer", style="bold")
    offers_table.add_column("Details")
    offers_table.add_column("Approval", style="yellow")
    for o in a.recommended_offers:
        offers_table.add_row(
            o.policy_code,
            o.offer_title,
            o.details,
            "Required" if o.approval_required else "Pre-Approved",
        )
    console.print(offers_table)

    console.print(Panel(a.rebuttal_script, title="Rebuttal Script", border_style="green"))
    console.print(Panel(a.crm_summary, title="CRM-Ready Summary", border_style="blue"))


@app.command()
def batch(
    input_file: Optional[Path] = typer.Option(
        None, "--input", "-i", help="JSON or CSV queue file. Omit to run built-in 10-ticket demo queue."
    ),
    offline: bool = typer.Option(False, "--offline", help="Force zero-key offline heuristic fallback."),
    force: bool = typer.Option(False, "--force", help="Bypass SHA-256 deduplication cache."),
    db_path: Optional[Path] = typer.Option(None, "--db", help="Optional custom SQLite DB path."),
) -> None:
    """Batch-process a support queue concurrently with SHA-256 deduplication."""
    copilot = _build_copilot(db_path, offline)
    if input_file:
        tickets = _load_tickets_from_file(input_file)
        source = f"cli:{input_file.name}"
    else:
        tickets = get_batch_queue_with_duplicates()
        source = "cli:demo_queue"

    summary = asyncio.run(
        copilot.analyze_batch_async(tickets, source=source, force_refresh=force)
    )

    table = Table(title=f"Batch Run Results ({source})", show_lines=False)
    table.add_column("Ticket ID", style="cyan")
    table.add_column("Company", style="bold")
    table.add_column("MRR", justify="right")
    table.add_column("Driver", style="magenta")
    table.add_column("Risk", justify="right")
    table.add_column("Escalate")
    table.add_column("Status")

    for r in summary.results:
        table.add_row(
            r.ticket.ticket_id,
            r.ticket.company,
            f"${r.ticket.mrr:,.0f}",
            r.analysis.primary_churn_driver,
            str(r.analysis.churn_risk_score),
            "[red]YES[/red]" if r.analysis.escalation_required else "no",
            "[green]DEDUP HIT[/green]" if r.was_cached else r.analysis_mode,
        )

    console.print(table)
    console.print(
        Panel(
            f"Submitted: [bold]{summary.total_submitted}[/bold] | "
            f"Newly Processed: [bold cyan]{summary.newly_processed}[/bold cyan] | "
            f"SHA-256 Dedup Hits: [bold green]{summary.deduplicated_hits}[/bold green] | "
            f"Escalations: [bold red]{summary.escalations_flagged}[/bold red] | "
            f"MRR at Risk: [bold]${summary.total_mrr_at_risk:,.0f}[/bold] | "
            f"Duration: {summary.duration_ms:.1f} ms",
            title="Batch Summary",
            border_style="green",
        )
    )


@app.command()
def stats(
    db_path: Optional[Path] = typer.Option(None, "--db", help="Optional custom SQLite DB path."),
) -> None:
    """Display SQLite retention analytics, churn drivers, and dedup savings."""
    db = RetentionDatabase(db_path) if db_path else RetentionDatabase()
    s = db.get_stats()

    console.print(
        Panel(
            f"Unique Tickets Analyzed: [bold]{s['total_unique_tickets']}[/bold]\n"
            f"SHA-256 Dedup Cache Hits: [bold green]{s['dedup_hits']}[/bold green] "
            f"({s['dedup_rate_pct']}% hit rate • ~{s['estimated_tokens_saved']:,} tokens saved)\n"
            f"Total MRR at Risk: [bold red]${s['total_mrr_at_risk']:,.2f}[/bold red]\n"
            f"Average Churn Risk: [bold]{s['avg_risk_score']}/100[/bold]\n"
            f"Escalations Flagged: [bold yellow]{s['total_escalations']}[/bold yellow]\n"
            f"Batch Runs Logged: [bold]{s['batch_runs']}[/bold]",
            title="AI Retention Co-Pilot — SQLite Telemetry",
            border_style="cyan",
        )
    )

    if s["by_driver"]:
        t = Table(title="Breakdown by Primary Churn Driver")
        t.add_column("Driver", style="magenta")
        t.add_column("Tickets", justify="right")
        t.add_column("MRR at Risk", justify="right", style="red")
        t.add_column("Avg Risk", justify="right")
        for row in s["by_driver"]:
            t.add_row(
                row["driver"],
                str(row["count"]),
                f"${row['mrr_at_risk']:,.0f}",
                f"{row['avg_risk']:.1f}",
            )
        console.print(t)


@app.command()
def digest(
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Optional Markdown file path to save the digest."),
    db_path: Optional[Path] = typer.Option(None, "--db", help="Optional custom SQLite DB path."),
) -> None:
    """Generate an executive retention digest highlighting escalations & top drivers."""
    db = RetentionDatabase(db_path) if db_path else RetentionDatabase()
    s = db.get_stats()
    escalations = db.list_analyses(limit=20, escalation_only=True)

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"# Executive Retention & Churn Digest ({today})",
        "",
        "## Key Metrics",
        f"- **Unique Tickets Analyzed:** {s['total_unique_tickets']}",
        f"- **Total MRR at Risk:** ${s['total_mrr_at_risk']:,.2f}",
        f"- **Average Churn Risk Score:** {s['avg_risk_score']}/100",
        f"- **Mandatory Escalations:** {s['total_escalations']}",
        f"- **SHA-256 Dedup Savings:** {s['dedup_hits']} cache hits (~{s['estimated_tokens_saved']:,} tokens saved)",
        "",
        "## Top Churn Drivers",
    ]
    if s["by_driver"]:
        for row in s["by_driver"]:
            lines.append(
                f"- **{row['driver']}**: {row['count']} tickets | ${row['mrr_at_risk']:,.0f} MRR at risk | avg risk {row['avg_risk']:.1f}"
            )
    else:
        lines.append("- No tickets analyzed yet.")

    lines.append("")
    lines.append("## Critical Escalations Requiring Immediate Action")
    if escalations:
        for r in escalations:
            lines.append(
                f"- **{r.ticket.company}** (`{r.ticket.ticket_id}`, ${r.ticket.mrr:,.0f}/mo, Risk {r.analysis.churn_risk_score}/100): "
                f"{r.analysis.escalation_reason}"
            )
    else:
        lines.append("- None.")

    md = "\n".join(lines) + "\n"
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(md, encoding="utf-8")
        console.print(f"[green]Digest saved to {output}[/green]")
    else:
        console.print(Panel(md, title="Executive Retention Digest", border_style="blue"))


@app.command()
def export(
    fmt: str = typer.Option("csv", "--format", "-f", help="Export format: csv or json."),
    output: Path = typer.Option(Path("exports/retention_export.csv"), "--output", "-o", help="Destination file path."),
    db_path: Optional[Path] = typer.Option(None, "--db", help="Optional custom SQLite DB path."),
) -> None:
    """Export persisted CRM-ready retention analyses to CSV or JSON."""
    db = RetentionDatabase(db_path) if db_path else RetentionDatabase()
    fmt_lower = fmt.lower().strip()
    if fmt_lower == "csv":
        out = db.export_to_csv(output)
    elif fmt_lower == "json":
        out = db.export_to_json(output)
    else:
        console.print("[red]Invalid format. Choose 'csv' or 'json'.[/red]")
        raise typer.Exit(code=1)

    console.print(f"[green]Exported analyses to {out}[/green]")


if __name__ == "__main__":
    app()
