-- Rollback of 839_inbox_email.sql. Email inboxes turn into plain data inboxes (their settings are lost); the files
-- the emails created stay in the drive.
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS email_signing_key;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS email_sender_allow;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS email_provider;
ALTER TABLE data_inboxes DROP COLUMN IF EXISTS mode;
