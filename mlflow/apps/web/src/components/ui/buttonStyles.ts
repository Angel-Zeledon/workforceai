/** Button look, shared by `<Button>` and links that must look like one. */
export type ButtonVariant = 'primary' | 'secondary' | 'ghost';

const base =
  'inline-flex items-center justify-center gap-[7px] rounded-[9px] px-[13px] py-[7px] text-[13px] font-medium ' +
  'transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ' +
  'focus-visible:ring-offset-2 dark:focus-visible:ring-offset-ink-950 disabled:cursor-not-allowed disabled:opacity-50';

const variants: Record<ButtonVariant, string> = {
  primary:
    'border border-accent-600 bg-accent-600 text-white shadow-[0_1px_2px_rgba(37,99,235,0.3)] hover:bg-accent-700 hover:border-accent-700',
  secondary:
    'border border-ink-200 bg-white text-ink-800 hover:bg-ink-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100 dark:hover:bg-ink-800',
  ghost:
    'border border-transparent bg-transparent text-ink-600 hover:bg-ink-100 dark:text-ink-300 dark:hover:bg-ink-800',
};

/** Button classes, for a `<Link>` that must look like a button. */
export function buttonClass(variant: ButtonVariant = 'secondary', className = ''): string {
  return `${base} ${variants[variant]} ${className}`;
}
