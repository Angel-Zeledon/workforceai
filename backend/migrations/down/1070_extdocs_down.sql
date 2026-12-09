-- Rollback of 1070: the connections to Microsoft 365 and Google Drive and everything indexed from them are lost
-- (the documents themselves stay where they are: nothing was ever copied).
DROP TABLE IF EXISTS extdocs_office_groups;
DROP TABLE IF EXISTS extdocs_passages;
DROP TABLE IF EXISTS extdocs_documents;
DROP TABLE IF EXISTS extdocs_cursors;
DROP TABLE IF EXISTS extdocs_connections;
