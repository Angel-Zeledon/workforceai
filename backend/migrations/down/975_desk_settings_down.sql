-- Rollback of 975_desk_settings.sql: the desks of the departments (on/off, agent, published paths) are lost.
DROP TABLE IF EXISTS desk_settings;
