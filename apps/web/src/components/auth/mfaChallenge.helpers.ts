/** Parsing of the second-step challenge (401 `mfa_required` and the Google callback fragment). */
import { parseApiError } from '@/api/errors';

/** The 401 `mfa_required` body's params. */
export interface MfaChallengeData {
  mfaToken: string;
  methods: string[];
}

/** Codes that mean "the first step is no longer valid: start again". */
export type MfaRestartCode = 'mfa_token_invalid' | 'mfa_token_expired';

/** The challenge carried by an API error, when it is a 401 `mfa_required`; else null. */
export function mfaChallengeFrom(err: unknown): MfaChallengeData | null {
  const p = parseApiError(err);
  if (p.code !== 'mfa_required') return null;
  const token = p.params.mfa_token;
  if (typeof token !== 'string' || !token) return null;
  const methods = Array.isArray(p.params.methods)
    ? p.params.methods.filter((m): m is string => typeof m === 'string')
    : ['totp', 'recovery'];
  return { mfaToken: token, methods };
}

/** Parse `#mfa_token=...&methods=totp,recovery` (Google sign-in with a second factor). */
export function mfaChallengeFromHash(hash: string): MfaChallengeData | null {
  const params = new URLSearchParams(hash.replace(/^#/, ''));
  const token = params.get('mfa_token');
  if (!token) return null;
  const methods = (params.get('methods') ?? 'totp,recovery')
    .split(',')
    .map((m) => m.trim())
    .filter(Boolean);
  return { mfaToken: token, methods };
}
