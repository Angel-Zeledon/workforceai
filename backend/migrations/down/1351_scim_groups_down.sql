-- Rollback of 1351_scim_groups.sql: the custom groups and their mappings are lost; the access they granted stays as it is
-- (offices and functions are not touched), it is simply no longer managed by the identity provider.
DROP TABLE IF EXISTS scim_group_members;
DROP TABLE IF EXISTS scim_groups;
