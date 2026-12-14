# task-pol-g3 report (branch feat/studio-v2-polg3)

Commits: 0dbc2406 (G3-1, G3-6), 702df0df (G3-2, G3-4), 12a885a4 (G3-3), 11c12296 (G3-5).

- G3-1 fixed: Setup has confirm field, shared eye toggle, min 10 (UI + BootstrapRequest min_length=10), 72-byte check client + server (422). New shared `components/PasswordInput.tsx` + `passwordRules.ts`. Tests: web Setup.test (3), API test_api (weak/overlong -> 422).
- G3-2 fixed: AccountSettings byte check with localized `account:password.tooLong`, maxLength removed; eye toggles on Account, Login, ResetPassword. Tests added.
- G3-3 fixed: Demo always uses `demo.alreadyUsed` (branches on code only); test asserts server text never shown.
- G3-4 fixed: delete dialog mentions sole-member workspaces deletion; notification switches disabled when email_enabled=false. Tests added.
- G3-5 partial by design: page titles translated (`common:legal.titles.*`, es: Términos de uso / Política de privacidad / Política de cookies), note "La versión en inglés es la legalmente vinculante". Full es body text not written (needs owner/lawyer sign-off).
- G3-6 fixed: submit label "Crear cuenta de administrador" / "Create administrator account".

No new error codes. Tests: Setup, AccountSettings, Demo, shell.i18n pass; API test_api.py 22 passed; tsc + eslint clean.
Note: 3 AuthPages.test signup tests (409 email-exists, 403 disabled, 422 array) fail; Signup.tsx is untouched by me, caused by ERRS error-localisation change (tests expect English server text) - not in G3 scope.
