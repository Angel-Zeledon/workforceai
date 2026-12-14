import type {
  BandStats,
  ExtractFieldInput,
  ExtractMode,
  ExtractSpecInput,
} from '@/api/extractTypes';

export interface FieldRow extends ExtractFieldInput {
  key: number;
  optionsText: string;
}

function lines(text: string): string[] {
  return text
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
}

export function buildSpec(args: {
  mode: ExtractMode;
  column: string;
  labelsText: string;
  examplesText: string;
  fields: FieldRow[];
  instruction: string;
  maskPii: boolean;
  truth: string;
}): ExtractSpecInput {
  const base: ExtractSpecInput = {
    mode: args.mode,
    text_column: args.column,
    mask_pii: args.maskPii,
    ...(args.instruction.trim() ? { instruction: args.instruction.trim() } : {}),
  };
  if (args.mode === 'classify') {
    const examples = lines(args.examplesText)
      .map((l) => l.split('=>'))
      .filter((p) => p.length === 2 && p[0].trim() && p[1].trim())
      .map((p) => ({ text: p[0].trim(), label: p[1].trim() }));
    return {
      ...base,
      labels: lines(args.labelsText),
      ...(examples.length ? { examples } : {}),
      ...(args.truth ? { true_label_column: args.truth } : {}),
    };
  }
  return {
    ...base,
    fields: args.fields
      .filter((f) => f.name.trim())
      .map((f) => ({
        name: f.name.trim(),
        type: f.type,
        ...(f.description?.trim() ? { description: f.description.trim() } : {}),
        ...(f.type === 'enum'
          ? { options: f.optionsText.split(',').map((o) => o.trim()).filter(Boolean) }
          : {}),
      })),
  };
}


/** Shares offered for the second, independent reading of the rows (0 = none, 1 = all). */
export function agreementChoices(defaultFraction: number): number[] {
  const set = new Set<number>([0, 0.2, 0.5, 1, defaultFraction]);
  return [...set].sort((a, b) => a - b);
}

/** Tokens the second reading adds for `fraction` of the rows. */
export function extraTokens(fullPassTokens: number, fraction: number): number {
  return Math.ceil(fullPassTokens * Math.min(1, Math.max(0, fraction)));
}

/** Budget to suggest: the first pass plus the chosen second pass, with 20% room. */
export function suggestedBudget(totalTokens: number, fullPassTokens: number, fraction: number, floor = 5000): number {
  return Math.max(floor, Math.ceil((totalTokens + extraTokens(fullPassTokens, fraction)) * 1.2));
}

export interface BandSummary {
  pct: string;
  reviewed: number;
  correct: number;
  low: string;
  high: string;
}

/** Numbers for "rows marked high were right 94% of the time in 50 reviewed", or null if none reviewed. */
export function bandSummary(b: BandStats): BandSummary | null {
  if (b.reviewed === 0 || b.accuracy === null || b.low === null || b.high === null) return null;
  const pct = (x: number) => `${Math.round(x * 100)}%`;
  return { pct: pct(b.accuracy), reviewed: b.reviewed, correct: b.correct, low: pct(b.low), high: pct(b.high) };
}
