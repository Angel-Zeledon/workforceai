-- Rollback of 1521_glossary.sql. The glossaries of the company and of each department are dropped.
DROP TABLE IF EXISTS glossary_terms;
DROP TABLE IF EXISTS glossary_countries;
