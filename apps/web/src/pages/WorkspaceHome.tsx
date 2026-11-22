/**
 * `/workspaces/:wsId/home` used to be a separate dashboard. It is merged into
 * the Projects page (`WorkspaceDetail`, which also reads `:wsId`); this alias
 * keeps the old route working until N2 turns it into a redirect to
 * `/workspaces/:id`.
 */
export { WorkspaceDetail as WorkspaceHome } from '@/pages/WorkspaceDetail';
