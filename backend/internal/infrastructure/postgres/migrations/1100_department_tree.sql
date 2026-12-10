-- Department tree (docs/superpowers/specs/2026-12-07-arbol-de-departamentos-y-escala.md, pieces M1 and A).
--
-- The tree already lives in departments.parent_id (750_departments.sql: '' = a department of the first level, a child
-- of General). What changes:
--   * the name is unique AMONG SIBLINGS, no longer in the whole company: two «Proveedores nacionales» under different
--     branches are normal in a large corporation. It is a relaxation: whatever met the old index meets the new one.
--   * indexes to walk the tree and to ask «which offices is this person in / who is in this office» without scanning
--     the table of the whole company.
-- Nothing is moved or recomputed: the depth, the path and the descendants are computed from parent_id by the
-- application (the tree of a company is small), and every existing department stays where it is.
-- Idempotent.

DROP INDEX IF EXISTS departments_name_uq;
CREATE UNIQUE INDEX IF NOT EXISTS departments_sibling_name_uq ON departments (org_id, parent_id, lower(name));
CREATE INDEX IF NOT EXISTS departments_parent_idx ON departments (org_id, parent_id);
CREATE INDEX IF NOT EXISTS office_members_office_idx ON office_members (org_id, office_id, role);
