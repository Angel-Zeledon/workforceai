import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

export interface SliderProps {
  min: number;
  max: number;
  step?: number;
  /** `null` renders the unset state: empty number box, muted thumb. */
  value: number | null;
  onChange: (value: number) => void;
  /** Round to integers (step defaults to 1 and typed values are rounded). */
  integer?: boolean;
  /**
   * Let the number box accept any finite number (the range is then only a
   * hint). The range input still clamps its own position.
   */
  allowOutOfRange?: boolean;
  /** Called when the number box is cleared (only meaningful with `placeholder`). */
  onClear?: () => void;
  /** Shown in the number box while `value` is null. */
  placeholder?: string;
  disabled?: boolean;
  'aria-label'?: string;
  className?: string;
}

export function Slider({
  min,
  max,
  step,
  value,
  onChange,
  integer = false,
  allowOutOfRange = false,
  disabled,
  onClear,
  placeholder,
  className = '',
  'aria-label': ariaLabel,
}: SliderProps) {
  const { t } = useTranslation();
  const effStep = step ?? (integer ? 1 : 0.01);
  const [text, setText] = useState(value === null ? '' : String(value));
  useEffect(() => setText(value === null ? '' : String(value)), [value]);

  const clamp = (n: number) => {
    const c = Math.min(max, Math.max(min, n));
    return integer ? Math.round(c) : c;
  };

  const normalize = (n: number) => (allowOutOfRange ? (integer ? Math.round(n) : n) : clamp(n));

  const commit = (raw: string) => {
    const n = Number(raw);
    if (raw.trim() === '' && onClear) {
      if (value !== null) onClear();
      else setText('');
      return;
    }
    if (raw.trim() === '' || !Number.isFinite(n)) {
      setText(value === null ? '' : String(value));
      return;
    }
    const next = normalize(n);
    setText(String(next));
    if (next !== value) onChange(next);
  };

  return (
    <div className={`flex items-center gap-3 ${className}`}>
      <input
        type="range"
        min={min}
        max={max}
        step={effStep}
        value={clamp(value ?? min)}
        disabled={disabled}
        aria-label={ariaLabel}
        onChange={(e) => onChange(clamp(Number(e.target.value)))}
        onClick={(e) => {
          // Unset thumb sits on the minimum: a click there fires no change event.
          if (value === null) onChange(clamp(Number(e.currentTarget.value)));
        }}
        className={`h-1 flex-1 cursor-pointer accent-accent-600 disabled:cursor-not-allowed disabled:opacity-50 ${value === null ? 'opacity-40' : ''}`}
      />
      <input
        type="number"
        min={min}
        max={max}
        step={effStep}
        value={text}
        placeholder={placeholder}
        disabled={disabled}
        aria-label={ariaLabel ? t('slider.valueOf', { label: ariaLabel }) : t('slider.value')}
        onChange={(e) => setText(e.target.value)}
        onBlur={(e) => commit(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') commit((e.target as HTMLInputElement).value);
        }}
        className="w-[60px] rounded-[7px] border border-ink-200 bg-white px-1 py-1 text-center font-mono text-[12.5px] font-medium text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:opacity-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
      />
    </div>
  );
}
