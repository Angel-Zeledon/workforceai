-- Rollback of 1310_member_kinds.sql: the kinds, sponsors and end dates of people are lost (everybody reads as employee).
DROP TABLE IF EXISTS member_kinds;
