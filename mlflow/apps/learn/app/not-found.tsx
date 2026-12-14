import Link from 'next/link';

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl px-6 py-32 text-center">
      <div className="font-mono text-xs uppercase tracking-wider text-accent-600">404</div>
      <h1 className="mt-3 text-4xl font-semibold tracking-tight text-ink-900">Page not found.</h1>
      <p className="mt-4 text-ink-600">This lesson does not exist or has moved.</p>
      <div className="mt-8">
        <Link href="/" className="rounded-[9px] bg-accent-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-700">
          All lessons
        </Link>
      </div>
    </div>
  );
}
