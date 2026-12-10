## Task 8: API — public sign-up and terms acceptance

**Do:**
1. Settings (`config.py`): `allow_public_signup: bool = False`
   (`PYCARET_ALLOW_PUBLIC_SIGNUP`), `terms_version: str = "2026-11-11"`. Set
   `PYCARET_ALLOW_PUBLIC_SIGNUP=true` in `.env.example` and the dev compose
   service env (not the prod compose).
2. `User`: add `terms_accepted_at: datetime | None`, `terms_version: str | None`
   (String(32)). Alembic migration (dialect-neutral; nullable; down-migration
   drops them).
3. `GET /api/v1/auth/config` (public): `{allow_public_signup, terms_version}`.
4. `POST /api/v1/auth/signup` (public): body `{email, password, display_name?,
   accept_terms: bool}`. 403 when signup disabled; 422 when `accept_terms` is
   not true, email invalid, or password shorter than 10 chars; 409 when the
   email exists (case-insensitive). Creates the user (reuse the existing
   bcrypt helper and whatever user-creation path `AdminUsers`/setup use),
   stamps `terms_accepted_at=now`, `terms_version=settings.terms_version`,
   creates a personal workspace "<display_name or email local-part>'s
   workspace" with the user as owner (reuse the workspace-creation code path
   so membership/roles match), writes an audit-log entry if the audit module
   offers a helper, and returns the same token pair as `/auth/login`. Apply
   the same rate limiting `/auth/login` uses, if any.
5. Expose `terms_accepted_at`/`terms_version` on `UserResponse`.
6. Tests: each status code above; successful signup logs in (token works on
   `/auth/me`) and owns a workspace; config endpoint reflects the setting;
   migration upgrade/downgrade on SQLite.
7. Release-notes entry (ADDED).

---

