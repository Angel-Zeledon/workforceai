import type { EvalCheck } from '@/api/llmEval';
import { readNumber } from '@/lib/numberText';

export type CheckType = EvalCheck['type'];

/** Build the check list from the form; returns an error key when something is missing. */
export function buildChecks(
  types: Set<CheckType>,
  form: { pattern: string; contains: string; schema: string; absTol: string; relTol: string },
  labels: { absTol: string; relTol: string } = { absTol: 'abs_tol', relTol: 'rel_tol' },
): { checks: EvalCheck[]; error?: 'schema' | 'pattern' } {
  const checks: EvalCheck[] = [];
  for (const type of ['exact', 'contains', 'regex', 'json_valid', 'json_schema', 'numeric'] as CheckType[]) {
    if (!types.has(type)) continue;
    if (type === 'regex') {
      if (!form.pattern.trim()) return { checks, error: 'pattern' };
      checks.push({ type, pattern: form.pattern });
    } else if (type === 'contains') {
      checks.push(form.contains.trim() ? { type, value: form.contains } : { type });
    } else if (type === 'json_schema') {
      try {
        const schema = JSON.parse(form.schema) as Record<string, unknown>;
        checks.push({ type, schema });
      } catch {
        return { checks, error: 'schema' };
      }
    } else if (type === 'numeric') {
      checks.push({ type, abs_tol: readNumber(form.absTol, labels.absTol) ?? 0, rel_tol: readNumber(form.relTol, labels.relTol) ?? 0 });
    } else {
      checks.push({ type });
    }
  }
  return { checks };
}
