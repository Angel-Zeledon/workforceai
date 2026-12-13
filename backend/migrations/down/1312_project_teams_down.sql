-- Rollback of 1312_project_teams.sql: project teams, their members, agents and notes are lost.
DROP TABLE IF EXISTS project_team_notes;
DROP TABLE IF EXISTS project_team_agents;
DROP TABLE IF EXISTS project_team_members;
DROP TABLE IF EXISTS project_teams;
