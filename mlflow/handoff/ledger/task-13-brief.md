## Task 13: Account settings (API + web)

**Do:** `/account` page (inside Layout, linked from the user menu) in the
Studio v2 style with sections: Profile (display name, email read-only),
Password (current + new, min 10), Theme (light/dark/system, same control as
the user menu), API keys (link to the existing `/account/api-keys`),
Your data: "Download my data" (JSON export of the user's profile, workspace
memberships, and the list of their datasets/experiments/runs metadata, not
the raw files) and "Delete my account" (type-your-email confirmation; refuse
with a clear message if the user is the sole owner of a workspace that has
other members; otherwise deactivate the user, revoke sessions, anonymise
email to `deleted-<id>@invalid`, delete their sole-member workspaces).
API: `PATCH /auth/me`, `POST /auth/change-password` (revokes other
sessions), `GET /auth/me/export`, `DELETE /auth/me`, each with tests.
These back the user rights promised in the Privacy Policy.
**Depends on:** Tasks 3, 4, 8.

---

