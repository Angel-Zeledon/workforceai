/** Lowercase text wordmark: gradient mark + "mlflow". */
export function Wordmark({ className = '' }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2 ${className}`}>
      <span
        aria-hidden
        className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-[linear-gradient(135deg,#2563eb,#06b6d4)] text-sm font-bold leading-none text-white"
      >
        m
      </span>
      <span className="text-lg font-semibold tracking-tight text-ink-900">mlflow</span>
    </span>
  );
}
