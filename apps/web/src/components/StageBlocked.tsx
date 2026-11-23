/** A step that is not possible yet: why, and the button to the step to do first. */
import type { LucideIcon } from 'lucide-react';
import { ArrowRight } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export function StageBlocked({
  icon: Icon,
  title,
  body,
  action,
  onAction,
}: {
  icon: LucideIcon;
  title: string;
  body: string;
  action: string;
  onAction: () => void;
}) {
  return (
    <div
      data-testid="stage-blocked"
      className="rounded-[12px] border border-dashed border-ink-300 px-6 py-10 text-center dark:border-ink-700"
    >
      <Icon aria-hidden className="mx-auto h-7 w-7 text-ink-400" />
      <p className="mt-3 text-[15px] font-semibold text-ink-900 dark:text-ink-50">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-[13px] text-ink-600 dark:text-ink-300">{body}</p>
      <Button variant="primary" className="mt-4" onClick={onAction}>
        {action}
        <ArrowRight aria-hidden className="h-4 w-4 shrink-0" />
      </Button>
    </div>
  );
}
