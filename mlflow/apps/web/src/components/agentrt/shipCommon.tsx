/** Small shared components of the Agents page: field row, table header, error line, pills, copy, once-shown secret. */
import { useState, type ReactNode } from 'react';
import { Check, Copy } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import type { ToolRisk } from '@/api/agentrt';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { RISK_PILL, STATUS_TONE, useShipT } from './shipHelpers';
import { copyText } from '@/lib/copyText';

/** A labelled control with its "?" next to the label (never inside the `<label>`). */
export function Field({
  label,
  htmlFor,
  help,
  hint,
  children,
}: {
  label: string;
  htmlFor?: string;
  help: HelpId;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5">
        {htmlFor ? (
          <label htmlFor={htmlFor} className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
            {label}
          </label>
        ) : (
          <span className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">{label}</span>
        )}
        <HelpTip id={help} />
      </div>
      {children}
      {hint ? <p className="text-[11.5px] text-ink-500 dark:text-ink-400">{hint}</p> : null}
    </div>
  );
}

/** A table header cell with its "?" beside the text. */
export function Th({ children, help, right = false }: { children: ReactNode; help: HelpId; right?: boolean }) {
  return (
    <th scope="col" className={`px-2 py-1.5 font-medium ${right ? 'text-right' : 'text-left'}`}>
      <span className={`inline-flex items-center gap-1 ${right ? 'justify-end' : ''}`}>
        {children}
        <HelpTip id={help} />
      </span>
    </th>
  );
}

export function ErrorLine({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
      {errorMessage(error)}
    </p>
  );
}

export function RiskPill({ risk }: { risk: ToolRisk }) {
  const tt = useShipT();
  return <span className={RISK_PILL[risk]}>{tt(`risk.${risk}`)}</span>;
}

/** Status of a run, step or evaluation as a coloured pill with text. */
export function StatusText({ status }: { status: string }) {
  const tt = useShipT();
  return <span className={STATUS_TONE[status] ?? 'pill-neutral'}>{tt(`status.${status}`, { defaultValue: status })}</span>;
}

export function Pre({ children }: { children: ReactNode }) {
  return (
    <pre
      data-i18n-ignore
      className="max-h-60 overflow-auto whitespace-pre-wrap break-words rounded bg-ink-50 p-2 font-mono text-[11.5px] text-ink-800 dark:bg-ink-950 dark:text-ink-100"
    >
      {children}
    </pre>
  );
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const tt = useShipT();
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="btn-secondary inline-flex items-center gap-1"
      onClick={() => {
        void copyText(value).then(setCopied);
      }}
    >
      {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
      {copied ? tt('common.copied') : label}
    </button>
  );
}

/** A secret shown once: the value, a copy button and the warning that it will not be shown again. */
export function OnceSecret({ title, value, onDone }: { title: string; value: string; onDone: () => void }) {
  const tt = useShipT();
  return (
    <div
      role="status"
      className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-[13px] dark:border-amber-500/40 dark:bg-amber-500/10"
    >
      <p className="font-medium">{title}</p>
      <p className="text-ink-700 dark:text-ink-200">{tt('common.shownOnce')}</p>
      <code data-i18n-ignore className="block break-all rounded bg-white p-2 font-mono text-[12px] dark:bg-ink-950">
        {value}
      </code>
      <div className="flex gap-2">
        <CopyButton value={value} label={tt('common.copy')} />
        <button type="button" className="btn-ghost" onClick={onDone}>
          {tt('common.done')}
        </button>
      </div>
    </div>
  );
}
