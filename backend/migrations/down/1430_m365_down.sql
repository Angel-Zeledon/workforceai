-- Rollback of 1430_m365.sql. The tenant bindings, the Teams links and conversation references and the dedupe rows are
-- lost: Teams and the add-ins stop answering until an administrator binds the tenant again.
DROP TABLE IF EXISTS m365_dedupe;
DROP TABLE IF EXISTS m365_refs;
DROP TABLE IF EXISTS m365_user_links;
DROP TABLE IF EXISTS m365_tenants;
