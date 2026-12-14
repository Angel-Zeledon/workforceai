/** Change an operation for another one: a native select, grouped in plain words. */

import { useTranslation } from 'react-i18next';
import { OP_GROUPS, type OpGroup } from './columnBoard.helpers';
import type { OpText } from './useOpText';

export interface SelectableOperation {
  key: string;
  type: string;
  preset: Record<string, unknown>;
  group: OpGroup;
  /** Listed under "Across several columns" instead of its own group. */
  across?: boolean;
}

export interface OperationSelectProps {
  id: string;
  /** Current operation; always listed, even when it is not in `options`. */
  value: SelectableOperation;
  options: SelectableOperation[];
  text: OpText;
  disabled?: boolean;
  describedBy?: string;
  labelledBy?: string;
  onChange: (option: SelectableOperation) => void;
}

export function OperationSelect({
  id,
  value,
  options,
  text,
  disabled,
  describedBy,
  labelledBy,
  onChange,
}: OperationSelectProps) {
  const { t } = useTranslation('studio');
  const all = options.some((o) => o.key === value.key) ? options : [value, ...options];
  const name = (o: SelectableOperation) => text.name({ type: o.type, params: o.preset });
  const across = all.filter((o) => o.across);
  return (
    <select
      id={id}
      className="input text-[13.5px] font-medium"
      value={value.key}
      disabled={disabled}
      aria-describedby={describedBy}
      aria-labelledby={labelledBy}
      // On a closed select the arrows would apply every operation they pass:
      // open the list instead, so only the chosen one counts.
      onKeyDown={(e) => {
        const el = e.currentTarget as HTMLSelectElement & { showPicker?: () => void };
        if (!/^Arrow|^Home$|^End$|^Page/.test(e.key) || !el.showPicker) return;
        e.preventDefault();
        try {
          el.showPicker();
        } catch {
          // Already open, or not allowed here: the list keeps its own keys.
        }
      }}
      onChange={(e) => {
        const next = all.find((o) => o.key === e.target.value);
        if (next) onChange(next);
      }}
    >
      {OP_GROUPS.map((g) => {
        const list = all.filter((o) => o.group === g && !o.across);
        return list.length === 0 ? null : (
          <optgroup key={g} label={t(`picker.groups.${g}`)}>
            {list.map((o) => (
              <option key={o.key} value={o.key}>
                {name(o)}
              </option>
            ))}
          </optgroup>
        );
      })}
      {across.length > 0 && (
        <optgroup label={t('across.title')}>
          {across.map((o) => (
            <option key={o.key} value={o.key}>
              {name(o)}
            </option>
          ))}
        </optgroup>
      )}
    </select>
  );
}
