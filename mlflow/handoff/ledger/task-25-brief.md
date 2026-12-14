## Task 25: Email: password reset and notifications (no verification)

**Do:** SMTP settings (`PYCARET_SMTP_*`; feature disabled when host unset),
plain-text + HTML templates in the Studio v2 look. When enabled: (owner 2026-11-11: NO email
verification — sign-up does not send or require one) "Forgot password" sends a single-use, 30-minute reset link
(hashed token, rate-limited, generic responses that do not reveal whether an
email exists); per-user notification preferences (run finished / failed,
drift alert). Web pages: forgot-password, reset-password,
notification preferences section in `/account`. Tests with a fake SMTP.
**Depends on:** Tasks 8, 9, 13.

