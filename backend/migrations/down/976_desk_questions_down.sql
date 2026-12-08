-- Rollback of 976_desk_questions.sql: the questions people asked the departments, and their answers, are lost.
DROP TABLE IF EXISTS desk_questions;
