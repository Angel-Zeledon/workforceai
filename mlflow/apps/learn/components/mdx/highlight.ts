/**
 * Build-time syntax highlighting (Shiki, `github-light`).
 *
 * One highlighter per build process; the HTML is rendered on the server, so
 * no JavaScript ships for code blocks. The public sites are light mode only.
 *
 * Shared file: identical copy in apps/site and apps/learn (components/mdx).
 */
import { createHighlighter, type Highlighter } from 'shiki';

const LANGS = [
  'python',
  'bash',
  'powershell',
  'json',
  'yaml',
  'toml',
  'ini',
  'typescript',
  'tsx',
  'javascript',
  'sql',
  'http',
  'dockerfile',
  'nginx',
  'diff',
  'markdown',
] as const;

const ALIASES: Record<string, string> = {
  sh: 'bash',
  shell: 'bash',
  shellscript: 'bash',
  console: 'bash',
  zsh: 'bash',
  py: 'python',
  ps1: 'powershell',
  yml: 'yaml',
  ts: 'typescript',
  js: 'javascript',
  env: 'ini',
  caddy: 'nginx',
  caddyfile: 'nginx',
};

let highlighter: Promise<Highlighter> | null = null;

function getHighlighter(): Promise<Highlighter> {
  if (!highlighter) {
    highlighter = createHighlighter({ themes: ['github-light'], langs: [...LANGS] });
  }
  return highlighter;
}

/** Normalise a fence language to one Shiki has loaded (fallback: plain text). */
export function resolveLang(lang: string | undefined): string {
  const l = (lang ?? '').toLowerCase();
  const mapped = ALIASES[l] ?? l;
  return (LANGS as readonly string[]).includes(mapped) ? mapped : 'text';
}

export async function highlight(code: string, lang: string | undefined): Promise<string> {
  const h = await getHighlighter();
  return h.codeToHtml(code, { lang: resolveLang(lang), theme: 'github-light' });
}
