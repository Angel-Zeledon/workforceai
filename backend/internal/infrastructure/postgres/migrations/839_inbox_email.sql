-- Email mode of a data inbox (internal/inboxes/email.go): a provider (Postmark, Mailgun, SendGrid) posts the inbound
-- parse of each email to POST /inbox/{id}/email and it becomes a drive file (plus its attachments) that may start a
-- tainted request, exactly like a normal push. We run no mail server: the address/domain lives at the provider.
--
-- mode               'data' (default: JSON/CSV/files pushes) or 'email'. Fixed at creation.
-- email_provider     'auto' (detected by the shape of the payload), 'postmark', 'mailgun' or 'sendgrid'.
-- email_sender_allow JSON array of exact addresses ("ana@x.com") and domains ("@x.com"); empty = everyone. Mail from
--                    others is stored but starts no work.
-- email_signing_key  Mailgun HTTP webhook signing key, SEALED with the organization's data key (vault); NULL = none.
--
-- Additive and idempotent; RLS is untouched (data_inboxes already carries the tenant policy of 803_data_inboxes.sql).
-- Down: backend/migrations/down/839_inbox_email_down.sql.

ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS mode               TEXT  NOT NULL DEFAULT 'data' CHECK (mode IN ('data', 'email'));
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS email_provider     TEXT  NOT NULL DEFAULT 'auto' CHECK (email_provider IN ('auto', 'postmark', 'mailgun', 'sendgrid'));
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS email_sender_allow JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE data_inboxes ADD COLUMN IF NOT EXISTS email_signing_key  BYTEA;
