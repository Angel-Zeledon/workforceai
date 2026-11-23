import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * Layout contract for the settings / account / admin pages. These are class
 * rules a jsdom render cannot check, so the sources are read directly.
 */
const src = (rel: string) => readFileSync(resolve(__dirname, '..', rel), 'utf8');

const TABLE_PAGES = [
  'pages/WorkspaceMembers.tsx',
  'pages/Secrets.tsx',
  'pages/Webhooks.tsx',
  'pages/Schedules.tsx',
  'pages/ExperimentTemplates.tsx',
  'pages/AdminUsers.tsx',
  'pages/AuditLogViewer.tsx',
  'pages/ApiKeysScreen.tsx',
  'pages/QueueAdmin.tsx',
];

describe('settings page layout contract', () => {
  it.each(TABLE_PAGES)('%s scrolls its table sideways inside the card with .table-scroll', (file) => {
    const text = src(file);
    expect(text).toMatch(/overflow-x-auto table-scroll/);
    expect(text).not.toMatch(/className="overflow-x-auto"/);
  });

  it('the hub pages split into two columns only on 2xl (the settings menu already takes a third of xl)', () => {
    for (const file of ['pages/Webhooks.tsx', 'pages/Schedules.tsx', 'pages/ExperimentTemplates.tsx', 'pages/LLMSettings.tsx']) {
      expect(src(file), file).not.toMatch(/\bxl:grid-cols-/);
    }
  });

  it('the shell keeps room under the page for the floating AI button', () => {
    expect(src('components/Layout.tsx')).toMatch(/md:pb-20/);
  });

  it('the primary button is the accent blue everywhere (btn-primary included)', () => {
    const css = src('index.css');
    expect(css).toMatch(/\.table-scroll > table/);
    const primary = /\.btn-primary \{[^}]*\}/.exec(css)?.[0] ?? '';
    expect(primary).toContain('bg-accent-600');
  });

  it('page scroll is locked through the shared counter, never by touching body.style directly', () => {
    for (const file of ['components/Dialog.tsx', 'components/MobileTabBar.tsx', 'components/EventLogDrawer.tsx']) {
      expect(src(file), file).toContain('lockPageScroll');
      expect(src(file), file).not.toMatch(/body\.style\.overflow\s*=/);
    }
  });
});
