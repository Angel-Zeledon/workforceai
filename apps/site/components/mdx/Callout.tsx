/** Note / tip / warning boxes for MDX. Shared file (site + learn). */
import { Info, Lightbulb, TriangleAlert } from 'lucide-react';
import type { ReactNode } from 'react';

export type CalloutType = 'note' | 'tip' | 'warning';

const STYLES: Record<CalloutType, { box: string; icon: string; Icon: typeof Info }> = {
  note: { box: 'border-accent-200 bg-accent-50/60', icon: 'text-accent-600', Icon: Info },
  tip: { box: 'border-emerald-200 bg-emerald-50/60', icon: 'text-emerald-600', Icon: Lightbulb },
  warning: { box: 'border-amber-200 bg-amber-50/70', icon: 'text-amber-600', Icon: TriangleAlert },
};

export function Callout({
  type = 'note',
  title,
  children,
}: {
  type?: CalloutType;
  title?: string;
  children?: ReactNode;
}) {
  const s = STYLES[type] ?? STYLES.note;
  const Icon = s.Icon;
  return (
    <div className={`docs-callout my-5 flex gap-3 rounded-xl border px-4 py-3 ${s.box}`}>
      <Icon className={`mt-1 h-4 w-4 shrink-0 ${s.icon}`} aria-hidden />
      <div className="min-w-0 text-sm leading-6 text-ink-700">
        {title && <p className="docs-callout-title font-medium text-ink-900">{title}</p>}
        {children}
      </div>
    </div>
  );
}

export const Note = (p: { title?: string; children?: ReactNode }) => <Callout type="note" {...p} />;
export const Tip = (p: { title?: string; children?: ReactNode }) => <Callout type="tip" {...p} />;
export const Warning = (p: { title?: string; children?: ReactNode }) => <Callout type="warning" {...p} />;
