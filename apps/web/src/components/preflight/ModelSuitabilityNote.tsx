/** Why an algorithm fits this data badly, right under its name in the Models step. */
import { TriangleAlert } from 'lucide-react';
import { issueText } from './issueText';
import { usePreflightStore } from './preflightStore';

const NONE: never[] = [];

export function ModelSuitabilityNote({ modelId, className = '' }: { modelId: string; className?: string }) {
  const issues = usePreflightStore((s) => s.suitability[modelId] ?? NONE);
  if (issues.length === 0) return null;
  return (
    <span
      className={`flex items-start gap-1 text-[12px] font-normal leading-snug text-warn-700 dark:text-warn-400 ${className}`}
    >
      <TriangleAlert size={12} className="mt-0.5 shrink-0" aria-hidden />
      <span>{issues.map(issueText).join(' ')}</span>
    </span>
  );
}
