import type { ExtractFieldInput, ExtractMode, ExtractSpecInput } from '@/api/extractTypes';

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

