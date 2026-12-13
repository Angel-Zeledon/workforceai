-- Rollback of 1242: the pilots, their criteria, decisions and reminders are lost, and no pilot restricts access any more.
DROP TABLE IF EXISTS pilot_reminders;
DROP TABLE IF EXISTS pilots;
