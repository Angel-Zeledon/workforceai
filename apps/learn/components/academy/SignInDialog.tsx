'use client';

/**
 * Email verification dialog: name + email -> a 6-digit code by mail -> enter
 * the code. No password and no module progress needed; it is the identity
 * proof for the certification exam. Mounted once in the header and opened
 * from anywhere with `openSignIn()`. The request answers 202 whatever the
 * address, so the copy never says whether an account exists, and the name is
 * applied by the server only once the code is right.
 */
import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { LoaderCircle, Mail, X } from 'lucide-react';

import { api, isAcademyError, onOpenSignIn, saveReturnPath, saveSession, uploadLocalProgress, type Session } from '@/lib/academy';
import { ta, type AcademyDict } from '@/lib/academy-i18n';
import { fmt, localeFromPath } from '@/lib/i18n';

const COOLDOWN_S = 60;

function errorText(e: unknown, a: AcademyDict): string {
  if (!isAcademyError(e)) return a.errorGeneric;
  if (e.status === 0) return a.errorNetwork;
  if (e.status === 429) return fmt(a.errorRateLimit, { n: e.retryAfter ?? COOLDOWN_S });
  if (e.status === 503 || e.code === 'email_unavailable') return a.emailUnavailable;
  if (e.code === 'invalid_code') return a.wrongCode;
  if (e.status === 422 || e.code === 'validation') return a.invalidInput;
  return a.errorGeneric;
}

export function SignInDialog() {
  const pathname = usePathname();
  const locale = localeFromPath(pathname);
  const a = ta(locale);
  const id = useId();

  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [phase, setPhase] = useState<'form' | 'code'>('form');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  /** Seconds before "Resend" works again. */
  const [cooldown, setCooldown] = useState(0);
  /** Seconds before the form may be sent again after a 429. */
  const [blocked, setBlocked] = useState(0);

  const dialogRef = useRef<HTMLDivElement>(null);
  const firstFieldRef = useRef<HTMLInputElement>(null);
  const restoreRef = useRef<HTMLElement | null>(null);

  useEffect(
    () =>
      onOpenSignIn(() => {
        restoreRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setPhase('form');
        setCode('');
        setError(null);
        setNotice(null);
        setOpen(true);
      }),
    [],
  );

  const close = useCallback(() => {
    setOpen(false);
    const el = restoreRef.current;
    restoreRef.current = null;
    window.setTimeout(() => el?.focus(), 0);
  }, []);

  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => {
      if (phase === 'form') firstFieldRef.current?.focus();
      else dialogRef.current?.querySelector<HTMLElement>('[data-autofocus]')?.focus();
    }, 0);
    return () => window.clearTimeout(t);
  }, [open, phase]);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = window.setTimeout(() => setCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => window.clearTimeout(t);
  }, [cooldown]);

  useEffect(() => {
    if (blocked <= 0) return;
    const t = window.setTimeout(() => setBlocked((c) => Math.max(0, c - 1)), 1000);
    return () => window.clearTimeout(t);
  }, [blocked]);

  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prev;
    };
  }, [open]);

  const request = async () => {
    await api('/auth/code', { method: 'POST', json: { name: name.trim(), email: email.trim(), locale } });
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    saveReturnPath(`${window.location.pathname}${window.location.search}`);
    try {
      await request();
      setPhase('code');
      setCode('');
      setCooldown(COOLDOWN_S);
    } catch (err) {
      setError(errorText(err, a));
      if (isAcademyError(err) && err.status === 429) setBlocked(err.retryAfter ?? COOLDOWN_S);
    } finally {
      setBusy(false);
    }
  };

  const confirm = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || code.trim().length < 6) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const s = await api<Session>('/auth/verify', { method: 'POST', json: { email: email.trim(), code: code.trim() } });
      saveSession(s);
      try {
        await uploadLocalProgress();
      } catch {
        // progress stays local and is retried on the next course page
      }
      close();
    } catch (err) {
      setError(errorText(err, a));
    } finally {
      setBusy(false);
    }
  };

  const resend = async () => {
    if (busy || cooldown > 0) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await request();
      setNotice(a.resent);
      setCooldown(COOLDOWN_S);
    } catch (err) {
      setError(errorText(err, a));
      if (isAcademyError(err) && err.status === 429) setCooldown(err.retryAfter ?? COOLDOWN_S);
    } finally {
      setBusy(false);
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      e.stopPropagation();
      close();
      return;
    }
    if (e.key !== 'Tab' || !dialogRef.current) return;
    const items = Array.from(
      dialogRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'),
    );
    if (!items.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  if (!open) return null;

  const titleId = `${id}-title`;
  const input =
    'mt-1 block w-full rounded-[9px] border border-line bg-surface px-3 py-2 text-sm text-ink-900 placeholder:text-ink-400 focus:border-accent-500 focus:outline-none focus:ring-2 focus:ring-accent-100';
  const primary =
    'inline-flex w-full items-center justify-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60';
  const errorBox = (
    <p role="alert" className="rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
      {error}
    </p>
  );

  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center p-0 sm:items-center sm:p-4">
      <button type="button" tabIndex={-1} aria-label={a.close} className="absolute inset-0 bg-ink-950/40" onClick={close} />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
        className="relative w-full max-w-md rounded-t-[14px] border border-line bg-surface p-5 shadow-xl sm:rounded-[14px] sm:p-6"
      >
        <button
          type="button"
          onClick={close}
          aria-label={a.close}
          className="absolute right-3 top-3 rounded-md p-1.5 text-ink-500 hover:bg-ink-100 hover:text-ink-900"
        >
          <X className="h-4 w-4" aria-hidden />
        </button>

        {phase === 'form' ? (
          <>
            <h2 id={titleId} className="pr-8 text-lg font-semibold text-ink-900">
              {a.dialogSignup}
            </h2>
            <p className="mt-1 text-sm text-ink-500">{a.noPassword}</p>
            <form onSubmit={submit} className="mt-4 space-y-3">
              <label className="block text-sm font-medium text-ink-800">
                {a.name}
                <input
                  ref={firstFieldRef}
                  type="text"
                  required
                  maxLength={120}
                  autoComplete="name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className={input}
                />
                <span className="mt-1 block text-xs font-normal text-ink-500">{a.nameHint}</span>
              </label>
              <label className="block text-sm font-medium text-ink-800">
                {a.email}
                <input
                  type="email"
                  required
                  maxLength={254}
                  autoComplete="email"
                  inputMode="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className={input}
                />
              </label>
              {error && errorBox}
              <button type="submit" disabled={busy || blocked > 0} className={primary}>
                {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
                {busy ? a.sending : a.sendLink}
              </button>
              <p className="text-xs leading-5 text-ink-500">{a.privacy}</p>
            </form>
          </>
        ) : (
          <div aria-live="polite">
            <span className="flex h-10 w-10 items-center justify-center rounded-full bg-accent-50 text-accent-600">
              <Mail className="h-5 w-5" aria-hidden />
            </span>
            <h2 id={titleId} className="mt-3 text-lg font-semibold text-ink-900">
              {a.checkInbox}
            </h2>
            <p className="mt-2 break-words text-sm leading-6 text-ink-700">{fmt(a.sentSignin, { email: email.trim() })}</p>
            <p className="mt-1 text-sm text-ink-500">{a.linkExpires}</p>
            <form onSubmit={confirm} className="mt-4 space-y-3">
              <label className="block text-sm font-medium text-ink-800">
                {a.codeField}
                <input
                  data-autofocus
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  required
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  className={`${input} text-center font-mono text-lg tracking-[0.4em]`}
                />
              </label>
              {error && errorBox}
              {notice && !error && <p className="text-sm text-emerald-700">{notice}</p>}
              <button type="submit" disabled={busy || code.length < 6} className={primary}>
                {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
                {busy ? a.confirming : a.confirmCode}
              </button>
            </form>
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={resend}
                disabled={busy || cooldown > 0}
                className="inline-flex items-center gap-1.5 rounded-[9px] border border-line px-3 py-1.5 text-sm font-medium text-ink-800 hover:border-ink-300 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {cooldown > 0 ? fmt(a.resendIn, { n: cooldown }) : a.resend}
              </button>
              <button
                type="button"
                onClick={() => {
                  setPhase('form');
                  setError(null);
                  setNotice(null);
                }}
                className="text-sm text-accent-700 hover:underline"
              >
                {a.differentEmail}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
