/** Legal documents are authored once, with both languages side by side, so they cannot drift apart. */
export type T = { en: string; es: string };

export type Block =
  | { k: 'p'; t: T }
  | { k: 'ul'; items: T[] }
  | { k: 'table'; head: T[]; rows: T[][] }
  | { k: 'note'; t: T };

export interface Section {
  id: string;
  title: T;
  blocks: Block[];
}

export type DocSlug = 'terms' | 'privacy' | 'cookies' | 'imprint' | 'dpa' | 'ai';

export interface LegalDoc {
  slug: DocSlug;
  title: T;
  description: T;
  sections: Section[];
}

export const t = (en: string, es: string): T => ({ en, es });
export const p = (en: string, es: string): Block => ({ k: 'p', t: t(en, es) });
export const note = (en: string, es: string): Block => ({ k: 'note', t: t(en, es) });
export const ul = (...items: [string, string][]): Block => ({ k: 'ul', items: items.map(([e, s]) => t(e, s)) });
export const table = (head: [string, string][], ...rows: [string, string][][]): Block => ({
  k: 'table',
  head: head.map(([e, s]) => t(e, s)),
  rows: rows.map((r) => r.map(([e, s]) => t(e, s))),
});
export const sec = (id: string, en: string, es: string, ...blocks: Block[]): Section => ({
  id,
  title: t(en, es),
  blocks,
});
