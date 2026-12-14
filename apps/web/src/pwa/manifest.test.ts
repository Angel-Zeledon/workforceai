// @vitest-environment node
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { GO_SECTIONS } from '@/nav/go';

const PUBLIC = resolve(__dirname, '../../public');
const manifest = JSON.parse(readFileSync(resolve(PUBLIC, 'site.webmanifest'), 'utf8')) as {
  display: string;
  start_url: string;
  scope: string;
  theme_color: string;
  background_color: string;
  icons: Array<{ src: string; sizes: string; purpose?: string }>;
  shortcuts: Array<{ name: string; url: string }>;
};

describe('web app manifest', () => {
  it('is installable: standalone, scope, start_url, colours', () => {
    expect(manifest.display).toBe('standalone');
    expect(manifest.scope).toBe('/');
    expect(manifest.start_url.startsWith('/')).toBe(true);
    expect(manifest.theme_color).toMatch(/^#[0-9a-f]{6}$/i);
    expect(manifest.background_color).toMatch(/^#[0-9a-f]{6}$/i);
  });

  it('has 192 and 512 icons, any and maskable, and the files exist', () => {
    for (const purpose of ['any', 'maskable']) {
      for (const size of ['192x192', '512x512']) {
        expect(manifest.icons.some((i) => i.sizes === size && (i.purpose ?? 'any') === purpose)).toBe(true);
      }
    }
    for (const i of manifest.icons) expect(existsSync(resolve(PUBLIC, `.${i.src}`))).toBe(true);
  });

  it('shortcuts point at /go sections the app knows', () => {
    expect(manifest.shortcuts.length).toBeGreaterThan(0);
    for (const s of manifest.shortcuts) {
      const section = new URL(s.url, 'https://x').pathname.replace('/go/', '');
      const alias = ['monitoring', 'approvals'];
      expect([...GO_SECTIONS, ...alias]).toContain(section);
    }
  });

  it('ships the offline page in English and Spanish', () => {
    const html = readFileSync(resolve(PUBLIC, 'offline.html'), 'utf8');
    expect(html).toContain('You are offline');
    expect(html).toContain('Sin conexión');
  });
});
