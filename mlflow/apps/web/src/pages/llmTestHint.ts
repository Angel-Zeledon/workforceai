/**
 * Which fix to suggest for a failed "test connection": the provider's own
 * message is English and technical, so classify it and show a sentence that
 * says what to change. Returns a `llmSettings.testFix.<kind>` key suffix.
 */
export type LlmFixKind = 'auth' | 'model' | 'network' | 'limit' | 'other';

export function llmFixKind(error: string | null | undefined): LlmFixKind {
  const e = (error ?? '').toLowerCase();
  if (/401|403|unauthori[sz]ed|authentication|invalid.*(api[ -]?key|x-api-key)|incorrect api key|permission/.test(e)) return 'auth';
  if (/429|rate.?limit|quota|billing|credit|insufficient/.test(e)) return 'limit';
  if (/404|model.*(not found|does not exist|unknown)|no such model/.test(e)) return 'model';
  if (/connect|resolve|timed? ?out|timeout|econn|enotfound|dns|ssl|certificate|network|refused|unreachable|base.?url/.test(e)) return 'network';
  return 'other';
}
