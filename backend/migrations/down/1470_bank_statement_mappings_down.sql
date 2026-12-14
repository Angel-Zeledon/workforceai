-- Rollback of 1470_bank_statement_mappings.sql: the remembered column mappings and the reconciliations kept for review
-- are lost (people map the columns again and run the reconciliation again).
DROP TABLE IF EXISTS recon_reviews;
DROP TABLE IF EXISTS bank_statement_mappings;
