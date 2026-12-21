-- Rollback of 1674_local_only_folders.sql: which folders, files and chats only reach a local model is LOST. From then on their
-- content may reach an external model again.
DROP TABLE IF EXISTS local_only_marks;
