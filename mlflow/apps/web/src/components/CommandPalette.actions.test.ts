import { describe, expect, it, vi } from 'vitest';
import { i18n } from '@/i18n';
import { buildActionCommands, buildCommands, type PaletteActions } from './CommandPalette.helpers';

const t = i18n.getFixedT('en', 'nav');
const tes = i18n.getFixedT('es', 'nav');

const actions = (over: Partial<PaletteActions> = {}): PaletteActions => ({
  wsId: 'w1',
  canWrite: true,
  theme: 'light',
  language: 'en',
  signOut: vi.fn(),
  setTheme: vi.fn(),
  setLanguage: vi.fn(),
  ...over,
});

describe('buildActionCommands', () => {
  it('offers new project, theme, language and sign out', () => {
    const cmds = buildActionCommands(actions(), t);
    expect(cmds.map((c) => c.id)).toEqual(['action.newProject', 'action.theme', 'action.language', 'action.signOut']);
    // nav-personas: the project list lives at /projects now.
    expect(cmds[0]!.to).toBe('/workspaces/w1/projects?new=project');
  });

  it('leaves out "New project" for read-only roles and outside a workspace', () => {
    expect(buildActionCommands(actions({ canWrite: false }), t).some((c) => c.id === 'action.newProject')).toBe(false);
    expect(buildActionCommands(actions({ wsId: undefined }), t).some((c) => c.id === 'action.newProject')).toBe(false);
  });

  it('runs the actions with the opposite theme and language', () => {
    const a = actions({ theme: 'dark', language: 'es' });
    const cmds = buildActionCommands(a, t);
    cmds.find((c) => c.id === 'action.theme')!.action!();
    cmds.find((c) => c.id === 'action.language')!.action!();
    cmds.find((c) => c.id === 'action.signOut')!.action!();
    expect(a.setTheme).toHaveBeenCalledWith('light');
    expect(a.setLanguage).toHaveBeenCalledWith('en');
    expect(a.signOut).toHaveBeenCalled();
  });

  it('is localised in Spanish', () => {
    const labels = buildActionCommands(actions(), tes).map((c) => c.label);
    expect(labels[0]).toBe('Nuevo proyecto');
    expect(labels).toContain('Cerrar sesión');
  });
});

describe('Spanish search keywords', () => {
  it('lets Spanish words find the English-labelled pages', () => {
    const cmds = buildCommands(
      { level: 'workspace', wsId: 'w1', isSuperuser: true },
      t,
    );
    const kw = (id: string) => cmds.find((c) => c.id === id)?.keywords ?? '';
    expect(kw('settings:members')).toContain('miembros');
    expect(kw('settings:connections')).toContain('claves');
    expect(kw('admin.audit')).toContain('auditoria');
  });
});
