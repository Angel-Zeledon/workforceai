-- Down of 1230_directory.sql: the departments and managers that came from the identity provider are forgotten (the
-- offices and memberships already changed stay as they are).
DROP TABLE IF EXISTS directory_people;
DROP TABLE IF EXISTS directory_mappings;
DROP TABLE IF EXISTS directory_settings;
