-- Rollback of 1510_sales_service_docs.sql: the price lists, cases, complaints and the rest of sales and service are lost.
DROP TABLE IF EXISTS sales_docs;
