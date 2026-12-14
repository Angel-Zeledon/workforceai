-- Rollback of 1420_my_tasks.sql: the personal scheduled tasks are dropped; the requests they already started stay.
DROP TABLE IF EXISTS my_tasks;
