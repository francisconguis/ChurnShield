# CloudPulse B2B SaaS — Customer Retention & Billing Policy Handbook

> **Document Version:** 2026.2  
> **Audience:** Retention Specialists, Customer Success Managers (CSMs), Support Team Leads  
> **Compliance Rule:** Agents may only extend offers explicitly listed in this handbook. All exceptions require documented approval.

---

## [POL-001] Pricing & Budget Pushback Retention Offers

### Approved Discount Tiers
When a customer cites budget cuts, economic tightening, or ROI pressure as their primary cancellation driver, retention specialists are authorized to offer the following structured concessions based on plan tier:

- **Starter & Growth Plans (MRR < $1,000):**
  - Up to **20% off for 3 months** with no contract extension required.
  - Alternative: **Downgrade to Lite Plan** ($49/mo) retaining historical dashboards and core connectors while reducing seat count.
- **Pro & Business Plans (MRR $1,000 – $2,499):**
  - Up to **20% off for 6 months** OR **25% off for 6 months** when switching to an annual commitment.
  - Alternative: **Seat Right-Sizing** — remove unused licenses immediately without waiting for renewal.
- **Enterprise Plans (MRR >= $2,500):**
  - Up to **25% off** on a 12-month renewal, subject to **VP Finance & Account Executive approval**.

### Pricing Rebuttal Guidance
Acknowledge budget pressure empathetically, quantify active usage metrics (dashboards viewed, hours saved), and pivot to right-sizing or a temporary 3-month bridge discount rather than immediate cancellation.

### Pricing Guardrails
- **Hard Cap:** Never offer a discount exceeding **25%** or a permanent/lifetime discount without written VP Finance sign-off.
- Do not waive past-due invoices as a pricing concession; route invoice adjustments through POL-002.

---

## [POL-002] Billing Disputes, Refunds & Double Charges

### Duplicate Charges & Billing Errors
- Verified **duplicate charges** or system billing errors must be refunded **100% immediately** (processed within 3–5 business days) plus a **1-month service credit** if the error caused account disruption.
- Always apologize clearly, confirm the invoice number, and provide a written refund confirmation receipt.

### Annual Auto-Renewal & Prorated Refunds
- **14-Day Renewal Grace Period:** Customers who forgot to cancel before an annual auto-renewal are eligible for a **full refund within 14 calendar days** of the charge if usage after renewal is minimal.
- **15–30 Days Post-Renewal:** Eligible for a **50% prorated refund** or conversion to a monthly plan with remaining balance applied as account credit.
- **Disputes Exceeding $500:** Must be escalated to **Billing Operations** (`billing-ops@cloudpulse.io`) for audit before issuing credit.

### Billing Guardrails
- Never promise an instant bank reversal (card networks require 3–5 business days).
- If a customer threatens a **credit card chargeback**, immediately escalate to Billing Ops and Retention Lead (see POL-007).

---

## [POL-003] Feature Gaps & Product Limitations

### Approved Technical Retention Offers
When customers request cancellation due to missing integrations (e.g., Snowflake, BigQuery, Salesforce, SSO/SAML, custom RBAC) or reporting gaps:

- **Complimentary Solutions Engineer (SE) Consult:** 60-minute architecture session to configure API webhooks, Zapier/Make workflows, or SQL custom views.
- **Early Access / Beta Program:** Enroll Growth, Pro, and Enterprise accounts into upcoming Q2/Q3 beta features (e.g., Native Snowflake Sync, SCIM Provisioning, AI Anomaly Alerts).
- **Workaround Credit:** Up to **15% off for 3 months** to offset third-party connector costs (e.g., Fivetran/Zapier) while a native integration is on the committed 90-day roadmap.

### Feature Gap Guardrails
- Never commit to an unannounced engineering delivery date. Only reference features on the published roadmap as "targeted" rather than "guaranteed."

---

## [POL-004] Competitor Switching & Win-Back Battlecards

### Approved Competitive Counter-Offers
When a customer mentions evaluating or migrating to competitors (such as **Mixpanel**, **Amplitude**, **Looker**, **Tableau**, **Datadog**, or **HubSpot Analytics**):

- **Verified Price Match:** Match a written competitor quote within **15%** for 12 months on annual agreements.
- **Zero-Friction Lock-In Incentive:** Offer **2 months free** on an annual plan renewal to eliminate switching costs and migration downtime.
- **Dedicated Migration & Setup Audit:** Provide a free dashboard optimization review to close perceived UX or speed gaps.

### Competitive Rebuttal Guidance
Highlight total cost of ownership (TCO): migrating historical event pipelines, retraining teams, and rebuilding BI dashboards typically costs 4–8 weeks of engineering time. Never disparage competitors; focus objectively on CloudPulse's faster setup, predictable seat pricing, and included support.

---

## [POL-005] Onboarding, Low Adoption & Support Frustration

### Rescue Protocol for Frustrated or Low-Adoption Accounts
When customers report slow support responses, unresolved bugs, steep learning curve, or low team adoption:

- **24-Hour Executive CSM Rescue Call:** Assign a Senior Customer Success Manager to review open tickets within 24 business hours.
- **Complimentary Onboarding Reset:** 2 free live team training sessions + custom dashboard setup for the customer's key workflows.
- **Priority SLA Upgrade:** Complimentary **90-day Priority Support SLA** (2-hour first response) at no additional charge.
- **Service Goodwill Credit:** Up to **1 month free credit** for verified SLA breaches or extended P1 outages.

### Support Experience Rebuttal Guidance
Take full ownership of past support friction without making excuses. Provide concrete next steps with named owners and timestamps.

---

## [POL-006] Seasonal Pause & Business Downsizing

### Subscription Hibernate / Pause Plan
For customers experiencing seasonal slowdowns, temporary restructuring, M&A freezes, or project wrap-ups:

- **Account Hibernate Plan ($19/month):** Preserves all historical data, dashboards, user permissions, and API keys for up to **90 days** without full subscription billing.
- **Zero-Penalty Seat Reduction:** Allow immediate reduction to minimum seat tier with instant prorated adjustment on next cycle.
- **Flexible Reactivation:** One-click return to full plan with no re-onboarding fees.

---

## [POL-007] Escalation Triggers & Compliance Guardrails

### Mandatory Human-in-the-Loop Escalation
The following scenarios **MUST** be flagged for immediate escalation to a Retention Team Lead, Account Executive, or Legal/Billing Ops:

1. **High-Value Accounts:** Any account with **MRR >= $2,500** requesting cancellation or expressing churn intent.
2. **Critical Churn Risk:** Any ticket with a computed **churn risk score >= 85/100**.
3. **Legal, Privacy & Security Threats:** Any mention of **lawsuit, legal counsel, attorney, GDPR violation, SOC2 breach, data breach, or regulatory complaint**.
4. **Chargeback Threats:** Any explicit threat to dispute charges with a bank or credit card issuer.
5. **Out-of-Policy Discount Requests:** Requests exceeding the **25% maximum discount cap**.

### Strict Agent Guardrails
- Never fabricate policy codes or promise refunds outside POL-002.
- Never share internal margin figures or unverified SLA uptime guarantees.
- Always log a structured CRM summary including primary churn driver, customer sentiment, offer presented, and next action owner.
