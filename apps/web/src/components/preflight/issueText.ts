import { localizeCode, noteText } from '@/api/errors';
import type { PreflightIssue } from '@/api/preflight';

/** A preflight issue as a sentence in the interface language. */
export function issueText(issue: PreflightIssue): string {
  return (
    noteText(issue.code, issue.params) ??
    localizeCode(issue.code, issue.params, issue.message || null) ??
    issue.code
  );
}
