# Task: contact sales (branch feat/studio-v2-contact)

Status: DONE. Commit: see `git log -1` on feat/studio-v2-contact (base 2ac601ea).

API: POST /api/v1/public/contact (tag Public). Fields name, company, email, role?, team_size enum
(1-5, 6-20, 21-100, 101-500, 500+), country?, message<=2000, consent=true, honeypot `website`,
started_at/submitted_at (client ms; <3 s apart -> 400, skew-free). Limits: 3/h + 10/day per IP
(client_ip, trusted XFF) + global 200/day -> 429. Lead stored in sales_leads (migration c9a4e1f7b305,
single head, tested) before email; sales mail to PYCARET_SALES_EMAIL (default sales@mlflow.es)
with Reply-To; ack mail to submitter. Header-injection sanitised. Audit skips the path; bodies not logged.
CORS: ContactCorsMiddleware, mlflow.es + www, this path only (PYCARET_CONTACT_CORS_ORIGINS).
Unauthenticated, so not in scope table; test_public_api.py: 499 passed. test_public_contact.py: 23 passed.

Landing: Contact.tsx (client form, a11y labels, inline validation, success/error, disabled while
sending, hidden honeypot, mailto fallback), id=contact after Pricing; Contact link in header + footer;
Pricing buttons and header CTA -> #contact; CONTACT_ENDPOINT in lib/app-url.ts.
Verification: typecheck OK, `npm run build` OK (after real npm ci). `npm run lint` (next lint) is
broken in this Next version (pre-existing, unrelated).

Docs: release note entry + OPERATIONS.md (PYCARET_SALES_EMAIL, limits, CORS, unsent-leads query).
Deploy notes: run migrations; set PYCARET_TRUST_FORWARDED_FOR=true behind the proxy.
