/**
 * Turn FastAPI's 422 validation list into one sentence the person can act on,
 * in the interface language ("Name can't be empty", "Expiry must be 1 or more").
 * Anything it does not recognise returns null and the generic sentence stays.
 */
import { i18n } from '@/i18n';

interface PydanticIssue {
  type?: unknown;
  loc?: unknown;
  msg?: unknown;
  ctx?: unknown;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === 'object' && !Array.isArray(v);
}

function fieldLabel(loc: unknown): string {
  const name = Array.isArray(loc) ? String(loc[loc.length - 1] ?? '') : '';
  const key = `errors:validation.fields.${name}`;
  return name && i18n.exists(key) ? i18n.t(key as 'errors:status.default') : name || '';
}

/** The sentence for the first recognised issue in a 422 `detail`, or null. */
export function validationMessage(detail: unknown): string | null {
  if (!Array.isArray(detail)) return null;
  for (const raw of detail) {
    if (!isRecord(raw)) continue;
    const issue = raw as PydanticIssue;
    const ctx = isRecord(issue.ctx) ? issue.ctx : {};
    const field = fieldLabel(issue.loc);
    if (!field) continue;
    const type = String(issue.type ?? '');
    let key: string | null = null;
    const params: Record<string, unknown> = { field };
    if (type === 'missing') key = 'missing';
    else if (type === 'string_too_short') {
      key = Number(ctx.min_length) <= 1 ? 'empty' : 'tooShort';
      params.min = ctx.min_length;
    } else if (type === 'string_too_long') {
      key = 'tooLong';
      params.max = ctx.max_length;
    } else if (type === 'greater_than_equal') {
      key = 'tooSmall';
      params.min = ctx.ge;
    } else if (type === 'less_than_equal') {
      key = 'tooBig';
      params.max = ctx.le;
    } else if (type === 'int_parsing' || type === 'int_from_float' || type === 'float_parsing') key = 'notNumber';
    else if (/email/i.test(String(issue.msg ?? ''))) key = 'email';
    if (key && i18n.exists(`errors:validation.${key}`)) {
      return i18n.t(`errors:validation.${key}` as 'errors:status.default', params);
    }
  }
  return null;
}
