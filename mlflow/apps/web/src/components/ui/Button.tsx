import type { ButtonHTMLAttributes, ComponentType, ReactNode } from 'react';
import { buttonClass, type ButtonVariant } from '@/components/ui/buttonStyles';

export type { ButtonVariant };

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  /** Optional lucide icon component rendered before the label. */
  icon?: ComponentType<{ className?: string }>;
  children?: ReactNode;
}

export function Button({
  variant = 'secondary',
  icon: Icon,
  className = '',
  type = 'button',
  children,
  ...rest
}: ButtonProps) {
  return (
    <button type={type} className={buttonClass(variant, className)} {...rest}>
      {Icon ? <Icon className="h-4 w-4 shrink-0" /> : null}
      {children}
    </button>
  );
}
