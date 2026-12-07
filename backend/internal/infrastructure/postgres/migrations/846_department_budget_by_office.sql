-- Monthly budget per department = per office. department_limits.department used to hold the free-text tag
-- typed on each agent; it now holds the id of the department of the org chart ('general' = the General office),
-- so a rename of the department keeps its budget and the spend follows the agent's real office.
--
-- Nothing is deleted: a row whose text matches the name of a department (case-insensitive) or "General" is
-- rewritten to that id; any other row stays as it was (it simply no longer matches an office). agents.department
-- is untouched (the org chart keeps it in sync; it is just no longer edited from the console).
-- Idempotent: a second run finds ids, not names.

UPDATE department_limits l SET department = d.id
FROM departments d
WHERE d.org_id = l.org_id
  AND lower(btrim(d.name)) = lower(btrim(l.department))
  AND l.department <> d.id
  AND NOT EXISTS (SELECT 1 FROM department_limits x WHERE x.org_id = l.org_id AND x.department = d.id);

UPDATE department_limits l SET department = 'general'
WHERE lower(btrim(l.department)) = 'general'
  AND l.department <> 'general'
  AND NOT EXISTS (SELECT 1 FROM department_limits x WHERE x.org_id = l.org_id AND x.department = 'general');
