## Task 28: Plans, quotas and billing

**Do:** Workspace plans (`free`, `pro`, `team`) with limits defined in
settings (max dataset size, datasets count, concurrent trials, storage,
members, GPU access); enforcement at upload, dispatch and invite with clear
"limit reached — upgrade" errors; a Usage & plan page. Stripe integration
behind config (Checkout for upgrades, Customer Portal, signed webhook that
updates the plan); disabled when keys are unset (self-hosted installs default
to an unlimited `self_hosted` plan). Placeholder prices in settings; no real
prices hard-coded. Tests with Stripe webhook fixtures.
**Depends on:** Task 13.

**Controller notes:** Worktree `.worktrees/sv2-t28`, branch `feat/studio-v2-t28`, base c51957b8 (T27 project roles merged — invites/members live there and in workspace members; T37 rate limiting; T25 email). Alembic head is `9d47bdd659bf`; chain your migration after it. Default when Stripe keys are unset: every workspace is `self_hosted` (unlimited) and the billing UI shows "Self-hosted — no limits" without upgrade buttons. Enforcement points: dataset upload/registration (size + count + storage), run/trial dispatch (concurrent trials, GPU), workspace and project invites (members). Errors: HTTP 402 or 403 with a structured detail `{code: "plan_limit", limit, current, max, plan}` so the web can show "Limit reached — upgrade" with a link to the Usage & plan page. Stripe: use the `stripe` SDK as an optional extra (`billing`) with platform-safe markers, ADR appended at top of docs/revamp/DECISIONS.md, relock touching only stripe deps; the webhook verifies signatures (`stripe.Webhook.construct_event`), is idempotent (store processed event ids), and never trusts client-sent plan names. Never log or return secret keys. No real prices hard-coded (placeholders from settings). Usage & plan page in Studio v2 style (PageHeader, usage meters from real counts, lucide icons, dark, 375px). Only workspace owners/admins can manage billing. Machine low on memory: single test files only.
