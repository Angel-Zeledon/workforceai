/** What every chart renderer receives: colours, locale, number format and the mark callback. */
import type { Tone } from '@/api/dashboardTypes';

export interface MarkInfo {
  /** The group label of the mark (a category, a region, a step, a heat row). */
  label: string;
  value: number | null;
  /** The label as shown on the x axis (the same as `label` except for heat maps). */
  index: number;
}

export interface ChartCtx {
  colors: string[];
  tones: Record<Tone, string>;
  locale: string;
  fmt: (v: number) => string;
  /** Present when marks do something: they are drawn as buttons. */
  onMark?: (m: MarkInfo) => void;
  picked: (label: string) => boolean;
  /** x labels that carry a note (annotations). */
  noted: ReadonlySet<string>;
  /** A short word for a tone (colour is never the only signal). */
  toneWord: (t: Tone) => string;
  noRows: string;
}

/** Enter and Space activate a mark like a click. */
export function activateKey(e: { key: string; preventDefault: () => void }, run: () => void): void {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault();
    run();
  }
}

export const TONE_GLYPH: Record<Tone, string> = { good: '✓', warn: '!', bad: '✕', info: 'i', muted: '–' };
