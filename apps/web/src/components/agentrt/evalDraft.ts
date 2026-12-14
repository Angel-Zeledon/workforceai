/** Editable drafts of evaluation tasks (form state) and their conversion to the API's case shape. */
import type { EvalCase, EvalCheck } from '@/api/agentrt';

export interface CaseDraft {
  inputText: string;
  inputJson: boolean;
  expected: string;
  checks: EvalCheck[];
  rubric: string;
  required: string;
  forbidden: string;
  maxSteps: string;
}

const names = (text: string) => [...new Set(text.split(',').map((s) => s.trim()).filter(Boolean))];

export function caseToDraft(c: EvalCase): CaseDraft {
  const isText = typeof c.input === 'string';
  return {
    inputText: isText ? (c.input as string) : JSON.stringify(c.input, null, 2),
    inputJson: !isText,
    expected: c.expected ?? '',
    checks: c.checks ?? [],
    rubric: c.rubric ?? '',
    required: (c.required_tools ?? []).join(', '),
    forbidden: (c.forbidden_tools ?? []).join(', '),
    maxSteps: c.max_steps != null ? String(c.max_steps) : '',
  };
}

/** A draft as the case the API takes; an Error when its JSON input does not parse. */
export function draftToCase(d: CaseDraft): EvalCase | Error {
  let input: unknown = d.inputText;
  if (d.inputJson) {
    try {
      input = JSON.parse(d.inputText) as unknown;
    } catch (e) {
      return e instanceof Error ? e : new Error(String(e));
    }
  }
  const out: EvalCase = { input };
  if (d.expected.trim()) out.expected = d.expected;
  if (d.checks.length) out.checks = d.checks;
  if (d.rubric.trim()) out.rubric = d.rubric.trim();
  const req = names(d.required);
  if (req.length) out.required_tools = req;
  const forb = names(d.forbidden);
  if (forb.length) out.forbidden_tools = forb;
  if (d.maxSteps.trim()) out.max_steps = Math.trunc(Number(d.maxSteps));
  return out;
}

export const emptyDraft = (): CaseDraft => ({
  inputText: '',
  inputJson: false,
  expected: '',
  checks: [],
  rubric: '',
  required: '',
  forbidden: '',
  maxSteps: '',
});
