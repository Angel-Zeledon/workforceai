/**
 * Status chip for deployments, drift and monitoring (WCAG 1.4.1, 1.4.3).
 *
 * Every chip carries a text label and, for the coloured tones, an icon,
 * so the state never relies on colour alone. The `pill-*` text colour is
 * the 600 shade (3.1 to 3.6:1 on its 50 tint), so light mode uses the
 * 700 shade here; dark mode keeps the pill's own colour, which passes.
 */

import type { ReactNode } from 'react';
import { CircleAlert, CircleCheck, TriangleAlert, type LucideIcon } from 'lucide-react';

export type ChipTone = 'success' | 'warn' | 'danger' | 'accent' | 'neutral';

const TONE_PILL: Record<ChipTone, string> = {
  success: 'pill-success text-success-700 dark:text-success-500',
  warn: 'pill-warn text-warn-700 dark:text-warn-500',
  danger: 'pill-danger text-danger-700 dark:text-danger-500',
  accent: 'pill-accent',
  neutral: 'pill-neutral',
};

const TONE_ICON: Record<ChipTone, LucideIcon | null> = {
  success: CircleCheck,
  warn: TriangleAlert,
  danger: CircleAlert,
  accent: null,
  neutral: null,
};

export interface StatusChipProps {
  tone: ChipTone;
  children: ReactNode;
  /** Overrides the tone's default icon; `null` hides it. */
  icon?: LucideIcon | null;
  className?: string;
}

export function StatusChip({ tone, children, icon, className = '' }: StatusChipProps) {
  const Icon = icon === undefined ? TONE_ICON[tone] : icon;
  return (
    <span className={`${TONE_PILL[tone]} gap-1 ${className}`.trim()}>
      {Icon && <Icon className="h-3 w-3 shrink-0" aria-hidden />}
      {children}
    </span>
  );
}
