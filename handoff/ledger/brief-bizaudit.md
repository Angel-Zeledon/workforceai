# BIZ-AUDIT brief (owner request 2026-12-07)

The owner wants an expert audit of the BUSINESS LOGIC of mymlflow, NOT code quality and NOT infrastructure.
Product: mymlflow (app.mymlflow.com): hosted AutoML/ML platform for developers and small/medium businesses
(primarily Latin America, Spanish-first, also English), with business packs (customer LTV/churn/RFM, uplift,
recommender, Shopify/WooCommerce/HubSpot connectors, "why it changed" drivers, approvals, EU compliance pack,
agency white-label, academy, LLM features, data prep, forecasting...). Billing via ONVO (Costa Rica). Read the
current code in worktree C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/sv2-int19 (READ ONLY — do not
edit, do not commit), the marketing site (apps/site), docs (apps/site content / docs guides), pricing/plans
(grep billing, plans, quotas), and LEDGER market-research-2026-11-30.md and market-research-2026-12-07.md.

Task: find CONCEPTUAL errors — places where the product assumes companies work one way but in the real world
they work differently; over-simplified processes; rules that ignore real constraints of the sector; features
that look logical on paper but a real company would not / could not use. Challenge our assumptions. Do NOT
compare feature lists, do NOT propose new features for their own sake, do NOT justify current decisions, do NOT
invent needs. Research how target customers really operate and how competitors actually solve it (web search:
practitioner sources, vendor docs, case studies, regulator pages, surveys, forums). Cite URLs.

For EACH finding write:
- ID, title, severity (high/medium/low), area
- What we assume (point to the concrete code/UI/docs: file paths, endpoints, copy)
- How it really works in the sector
- Evidence (URLs + one-line what each says; no long quotes)
- Why our current logic is wrong or insufficient (concrete consequence for a real customer)
- Proposed change: concrete behaviour change, which files/modules, data model impact, migration need, UI copy
  changes, and how to keep it coherent with the rest of the product; effort S/M/L
Aim for 6-10 strong findings in your area, ranked. Quality over quantity: drop anything you cannot evidence.
Write to LEDGER/biz-audit-<AREA>.md (Spanish, since the owner reads it), then finish with a 10-line summary.
