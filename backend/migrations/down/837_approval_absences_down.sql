-- Rollback of 837_approval_absences.sql. The delegations are dropped: every approval goes back to its own approvers
-- only. Decisions already taken by a substitute keep their audit entries.
DROP TABLE IF EXISTS approval_absences;
