/** Small form pieces shared by the semantic-model editor and its sub-editors. */
import type { ReactNode } from 'react';
import { Trash2 } from 'lucide-react';
import { HelpLabel } from '@/components/deploy/HelpLabel';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';

export function Row({ children, onRemove, label }: { children: ReactNode; onRemove: () => void; label: string }) {
  return (
    <div className="flex flex-wrap items-end gap-2 rounded-lg border border-ink-200 p-2 dark:border-ink-700">
      {children}
      <Button variant="ghost" icon={Trash2} aria-label={label} onClick={onRemove}>
        {label}
      </Button>
    </div>
  );
}

export function TextField({
  help,
  label,
  value,
  onChange,
  className = 'min-w-[9rem] flex-1',
  list,
  type,
}: {
  help: HelpId;
  label: string;
  value: string;
  onChange: (v: string) => void;
  className?: string;
  /** id of a `<datalist>` offering suggestions. */
  list?: string;
  type?: string;
}) {
  return (
    <HelpLabel help={help} label={<span className="field">{label}</span>} className={`${className} space-y-1`}>
      <input className="input w-full" value={value} list={list} type={type} onChange={(e) => onChange(e.target.value)} />
    </HelpLabel>
  );
}

export function SelectField({
  help,
  label,
  value,
  onChange,
  options,
  id,
}: {
  help: HelpId;
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: Array<{ value: string; label: string }>;
  id: string;
}) {
  return (
    <div className="min-w-[9rem] flex-1 space-y-1">
      <div className="flex items-center gap-1">
        <label htmlFor={id} className="field">
          {label}
        </label>
        <HelpTip id={help} />
      </div>
      <Select id={id} value={value} onChange={onChange} options={options} />
    </div>
  );
}
