-- Rollback of 978_cross_department_requests.sql: the published request types and the requests between departments are lost.
DROP TABLE IF EXISTS xreq_requests;
DROP TABLE IF EXISTS xreq_types;
