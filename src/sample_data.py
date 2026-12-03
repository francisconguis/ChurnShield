"""Realistic B2B SaaS cancellation transcripts & batch support queue dataset."""

from __future__ import annotations

from src.schemas import TicketInput


def get_sample_tickets() -> list[TicketInput]:
    """Return 8 distinct realistic B2B SaaS churn/cancellation tickets."""
    return [
        TicketInput(
            ticket_id="TKT-1001",
            customer_name="Rachel Kim",
            company="BrightPath Logistics",
            plan_tier="Growth",
            mrr=650.0,
            tenure_months=11,
            channel="call_transcript",
            transcript=(
                "Hi, our finance team is tightening Q3 software budgets across the board. "
                "We like CloudPulse, but $650/month is getting too expensive for our current ROI "
                "since only 4 of our 10 seats are active. Unless there is a more affordable option "
                "or temporary discount, we will need to cancel before next month's billing cycle."
            ),
        ),
        TicketInput(
            ticket_id="TKT-1002",
            customer_name="Marcus Vance",
            company="Apex FinTech Labs",
            plan_tier="Pro",
            mrr=1450.0,
            tenure_months=18,
            channel="support_ticket",
            transcript=(
                "This is unacceptable. Our corporate card was double charged $1,450 yesterday "
                "after our annual auto-renew went through without notice. I already sent two "
                "emails with no reply. If I don't get a full refund by Friday I am filing a "
                "chargeback with our bank and canceling our account permanently."
            ),
        ),
        TicketInput(
            ticket_id="TKT-1003",
            customer_name="Elena Rostova",
            company="Veloce Commerce",
            plan_tier="Business",
            mrr=1900.0,
            tenure_months=9,
            channel="email",
            transcript=(
                "We are planning to cancel at the end of this billing period because CloudPulse "
                "still doesn't support native Snowflake sync or SAML SSO. Our data engineering "
                "team is spending hours maintaining brittle CSV exports. Do you have a roadmap "
                "or workaround for this, or should we proceed with termination?"
            ),
        ),
        TicketInput(
            ticket_id="TKT-1004",
            customer_name="Devon Brooks",
            company="ScaleUp Media Group",
            plan_tier="Pro",
            mrr=1200.0,
            tenure_months=14,
            channel="call_transcript",
            transcript=(
                "Honestly we are evaluating switching to Mixpanel. Their sales rep gave us a "
                "written quote that is about 12% lower than our current CloudPulse renewal, "
                "and our product managers think their funnel UI is faster. We're scheduled to "
                "start migrating events next Monday unless you can give us a reason to stay."
            ),
        ),
        TicketInput(
            ticket_id="TKT-1005",
            customer_name="Priya Patel",
            company="NorthStar HealthTech",
            plan_tier="Enterprise",
            mrr=4200.0,
            tenure_months=22,
            channel="email",
            transcript=(
                "Our leadership team is requesting immediate cancellation. Over the past 30 days "
                "we experienced two dashboard outages, our P1 support ticket sat unanswered for "
                "36 hours, and our legal counsel is now reviewing whether the outage violated our "
                "SOC2 compliance addendum. Please send termination paperwork today."
            ),
        ),
        TicketInput(
            ticket_id="TKT-1006",
            customer_name="Liam O'Connor",
            company="Harborview Events",
            plan_tier="Starter",
            mrr=299.0,
            tenure_months=7,
            channel="chat",
            transcript=(
                "Hey team, our summer event season just wrapped up and we go into a slow season "
                "for the next two months. We don't want to lose all our historical dashboards, "
                "but we can't justify paying $299/mo while nobody is logging in. Can we cancel "
                "and re-sign in October, or is there a pause plan?"
            ),
        ),
        TicketInput(
            ticket_id="TKT-1007",
            customer_name="Sofia Morales",
            company="Kinetic Manufacturing",
            plan_tier="Growth",
            mrr=820.0,
            tenure_months=3,
            channel="call_transcript",
            transcript=(
                "We signed up three months ago but our operations team barely uses the tool. "
                "The onboarding was rushed, the dashboard builder feels too complex, and nobody "
                "knows how to configure weekly alerts. My VP asked me to cancel since adoption "
                "is near zero."
            ),
        ),
        TicketInput(
            ticket_id="TKT-1008",
            customer_name="Jordan Hayes",
            company="Stratos Cloud Systems",
            plan_tier="Enterprise",
            mrr=3100.0,
            tenure_months=16,
            channel="call_transcript",
            transcript=(
                "Our CFO mandated a 20% vendor consolidation cut across analytics tools. We are "
                "comparing CloudPulse against Amplitude and Looker. We really don't want the "
                "pain of migrating 40 dashboards, so if your team can work with us on annual "
                "pricing and right-size 15 unused seats, I can pitch staying to the CFO."
            ),
        ),
    ]


def get_batch_queue_with_duplicates() -> list[TicketInput]:
    """Return a 10-ticket batch queue containing 2 intentional duplicates.

    Demonstrates SHA-256 deduplication preventing wasted LLM tokens on
    re-submitted or forwarded support tickets (even with extra whitespace/casing).
    """
    base = get_sample_tickets()

    # Intentional duplicate #1: same ticket forwarded again with extra whitespace
    dup_1 = base[0].model_copy(
        update={
            "ticket_id": "TKT-1001-DUP",
            "transcript": "  " + base[0].transcript.replace("  ", " ").upper() + "  ",
        }
    )
    # Intentional duplicate #2: exact re-submission from email gateway retry
    dup_2 = base[1].model_copy(update={"ticket_id": "TKT-1002-RETRY"})

    return base + [dup_1, dup_2]
