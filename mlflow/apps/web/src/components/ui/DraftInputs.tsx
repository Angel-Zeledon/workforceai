/**
 * Fields whose value is not the text typed: a number, or a list written with
 * commas. They keep the text while it is being written; turning every key
 * press into the value and printing it back made "0.9" or "a, b" impossible.
 */
import { useState } from 'react';
import type { InputHTMLAttributes } from 'react';
import { listFrom, numberFrom } from '@/lib/numberText';

type Base = Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'type' | 'min' | 'max'>;

export interface NumberInputProps extends Base {
  value: number | null | undefined;
  onChange: (value: number) => void;
  /** Makes the empty box a value of its own ("no limit", "the default"); without it, leaving it empty restores the number. */
  onEmpty?: () => void;
  min?: number;
  max?: number;
  whole?: boolean;
}

export function NumberInput({ value, onChange, onEmpty, min, max, whole, onBlur, className = 'input', ...rest }: NumberInputProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const read = (text: string): number | null => {
    const n = numberFrom(text);
    if (n === null || Number.isNaN(n)) return null;
    return whole ? Math.round(n) : n;
  };
  const inside = (n: number) => Math.min(max ?? Infinity, Math.max(min ?? -Infinity, n));
  return (
    <input
      {...rest}
      type="text"
      inputMode={whole ? 'numeric' : 'decimal'}
      className={className}
      value={draft ?? String(value ?? '')}
      onChange={(e) => {
        setDraft(e.target.value);
        const n = read(e.target.value);
        if (e.target.value.trim() === '') onEmpty?.();
        if (n !== null && inside(n) === n) onChange(n);
      }}
      onBlur={(e) => {
        const n = draft === null ? null : read(draft);
        if (n !== null && inside(n) !== value) onChange(inside(n));
        setDraft(null);
        onBlur?.(e);
      }}
    />
  );
}

export interface ListInputProps extends Base {
  value: readonly string[];
  onChange: (value: string[]) => void;
}

export function ListInput({ value, onChange, className = 'input', ...rest }: ListInputProps) {
  const [draft, setDraft] = useState<string | null>(null);
  // The text stays only while it still means the current list.
  const text = draft !== null && listFrom(draft).join('\0') === value.join('\0') ? draft : value.join(', ');
  return (
    <input
      {...rest}
      type="text"
      className={className}
      value={text}
      onChange={(e) => {
        setDraft(e.target.value);
        onChange(listFrom(e.target.value));
      }}
    />
  );
}
