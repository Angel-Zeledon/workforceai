# Task 40: Labeled navigation and a density pass (owner feedback 2026-11-11)

Owner, after using the running app: "I see gigantic scrolls of elements going
down — arrange everything better. The side menu doesn't even say what the
options are."

## Do

1. **Labeled sidebar** (`apps/web/src/components/Layout.tsx`): replace the
   icon-only rail with a labeled sidebar — 232px wide, white, right border
   `#ececef`; each item = lucide icon + text label (13.5px, Geist), active item
   `bg-accent-50 text-accent-700` (dark equivalents). Group items under small
   uppercase section headers, in this order (keep every existing destination
   and condition — workspace-scoped items need an active workspace,
   admin items need superuser; assign each existing destination to the closest
   group and say in the report where each went):
   - **Build**: Home, Datasets, Pipelines (Pipeline Studio), Experiments/Projects
   - **Models**: Models (registry), Deployments, Monitoring, Drift
   - **Automation**: Schedules, Templates, Webhooks, Approvals, Notebooks,
     Lineage, Git
   - **Workspace**: Members, Connections, Secrets, LLM settings, Integrations,
     Settings
   - **Admin** (superuser): Users, Audit log, Queues
   A collapse toggle (lucide `PanelLeftClose` / `PanelLeftOpen`) at the bottom
   shrinks it to the 56px icon rail with tooltips; persist the choice using the
   existing `sidebarCollapsed` in `state/uiPrefs.ts` (remove its deprecation
   note). Default: expanded on screens ≥ 1280px, collapsed between md and
   1280px. Groups are collapsible (chevron) and remember state in localStorage
   (wrapped in try/catch). The mobile drawer keeps working and shows the same
   groups. Keep the brand mark + "PyCaret Studio" wordmark at the top of the
   expanded sidebar; the user menu stays at the bottom.
2. **Density pass — no page should need giant vertical scrolls.** Audit every
   page under `apps/web/src/pages` (and the Pipeline Studio panels). Rules:
   - Content max width 1280px, consistent page header (title, one-line
     subtitle, actions on the right) — make a `PageHeader` component and use it.
   - Long stacked sections become **tabs** (`SegmentedControl` or a new `Tabs`
     primitive with role=tablist) or **collapsible cards**, with the most
     important section first.
   - Lists longer than ~20 rows paginate (or virtualize) with a count.
   - Side-by-side layouts on wide screens (two columns ≥ 1280px) where a page
     stacks independent cards.
   - Panels with their own long content (Pipeline Studio step catalog, step
     config, algorithm list, data profile column list) scroll **inside the
     panel** with a sticky panel header, so the page itself fits the viewport
     (`h-[calc(100vh-header)]` workspace layout for the Studio).
   - The Pipeline Studio step catalog becomes a compact list: category
     accordions (collapsed by default except the first), each step a single
     row (icon, name, one-line description truncated, "Add" icon button),
     with the existing search on top.
   - Data profile: the per-column cards become a compact sortable table with
     an expandable row for details.
   Report a before/after table of the pages you changed and why.
3. Tests: sidebar labels visible when expanded, collapse persists, groups
   collapse, superuser/workspace conditions; PageHeader; any pagination you
   add; the Studio catalog accordion + search. Pristine output.
4. Release-notes text in your report (don't edit docs/revamp).

## Constraints
Global constraints apply (tokens, Geist, lucide, no emojis/glyphs, light+dark,
usable at 375px, English copy). Don't change routes. Don't touch backend.
