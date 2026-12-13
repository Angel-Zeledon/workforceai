-- Rollback of 1311_secondary_affiliations.sql: the roles and end dates of secondary memberships are lost (the office memberships stay).
DROP TABLE IF EXISTS secondary_affiliations;
