'use client';

/**
 * Sign-up / sign-in dialog (magic link, no password). Mounted once in the
 * header and opened from anywhere with `openSignIn(tab)`. Both requests
 * answer 202 whatever the address, so the copy never says whether an
 * account exists.
 */
import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { LoaderCircle, Mail, X } from 'lucide-react';

import { api, isAcademyError, onOpenSignIn, saveReturnPath, type SignInTab } from '@/lib/academy';
import { ta, type AcademyDict } from '@/lib/academy-i18n';
import { fmt, localeFromPath } from '@/lib/i18n';

const COOLDOWN_S = 60;

function errorText(e: unknown, a: AcademyDict): string {
  if (!isAcademyError(e)) return a.errorGeneric;
  if (e.status === 0) return a.errorNetwork;
  if (e.status === 429) return fmt(a.errorRateLimit, { n: e.retryAfter ?? COOLDOWN_S });
  if (e.status === 503 || e.code === 'email_unavailable') return a.emailUnavailable;
  if (e.status === 422 || e.code === 'validation') return a.invalidInput;
  return a.errorGeneric;
}

export function SignInDialog() {
  const pathname = usePathname();
  const locale = localeFromPath(pathname);
  const a = ta(locale);
  const id = useId();

  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<SignInTab>('signin');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [phase, setPhase] = useState<'form' | 'sent'>('form');
  const [sentMode, setSentMode] = useState<SignInTab>('signin');
  const [sending, setSending] = useState(false);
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
      onOpenSignIn((t) => {
        restoreRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setTab(t);
        setPhase('form');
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

  // focus the first field when the dialog opens or the view changes
  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => {
      if (phase === 'form') firstFieldRef.current?.focus();
      else dialogRef.current?.querySelector<HTMLElement>('[data-autofocus]')?.focus();
    }, 0);
    return () => window.clearTimeout(t);
  }, [open, tab, phase]);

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

  const request = async (mode: SignInTab) => {
    const body = mode === 'signup' ? { name: name.trim(), email: email.trim(), locale } : { email: email.trim(), locale };
    await api(`/auth/${mode}`, { method: 'POST', json: body });
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (sending) return;
    setError(null);
    setNotice(null);
    setSending(true);
    saveReturnPath(`${window.location.pathname}${window.location.search}`);
    try {
      await request(tab);
      setSentMode(tab);
      setPhase('sent');
      setCooldown(COOLDOWN_S);
    } catch (err) {
      setError(errorText(err, a));
      if (isAcademyError(err) && err.status === 429) setBlocked(err.retryAfter ?? COOLDOWN_S);
    } finally {
      setSending(false);
    }
  };

  const resend = async () => {
    if (sending || cooldown > 0) return;
    setError(null);
    setNotice(null);
    setSending(true);
    try {
      await request(sentMode);
      setNotice(a.resent);
      setCooldown(COOLDOWN_S);
    } catch (err) {
      setError(errorText(err, a));
      if (isAcademyError(err) && err.status === 429) setCooldown(err.retryAfter ?? COOLDOWN_S);
    } finally {
      setSending(false);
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
  const tabCls = (active: boolean) =>
    `flex-1 rounded-[7px] px-3 py-1.5 text-sm font-medium transition-colors ${
      active ? 'bg-surface text-ink-900 shadow-sm' : 'text-ink-500 hover:text-ink-900'
    }`;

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
              {tab === 'signup' ? a.dialogSignup : a.dialogSignin}
            </h2>
            <p className="mt-1 text-sm text-ink-500">{a.noPassword}</p>
            <div role="tablist" aria-label={a.account} className="mt-4 flex gap-1 rounded-[9px] bg-ink-100 p-1">
              {(['signup', 'signin'] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  role="tab"
                  aria-selected={tab === t}
                  className={tabCls(tab === t)}
                  onClick={() => {
                    setTab(t);
                    setError(null);
                  }}
                >
                  {t === 'signup' ? a.tabSignup : a.tabSignin}
                </button>
              ))}
            </div>
            <form onSubmit={submit} className="mt-4 space-y-3" noValidate={false}>
              {tab === 'signup' && (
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
              )}
              <label className="block text-sm font-medium text-ink-800">
                {a.email}
                <input
                  ref={tab === 'signin' ? firstFieldRef : undefined}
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
              {error && (
                <p role="alert" className="rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                  {error}
                </p>
              )}
              <button
                type="submit"
                disabled={sending || blocked > 0}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {sending && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
                {sending ? a.sending : a.sendLink}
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
            <p className="mt-2 break-words text-sm leading-6 text-ink-700">
              {fmt(sentMode === 'signup' ? a.sentSignup : a.sentSignin, { email: email.trim() })}{' '}
              {sentMode === 'signin' && (
                <>
                  {a.newHere}{' '}
                  <button
                    type="button"
                    className="font-medium text-accent-700 hover:underline"
                    onClick={() => {
                      setTab('signup');
                      setPhase('form');
                      setError(null);
                    }}
                  >
                    {a.createAnAccount}
                  </button>
                </>
              )}
            </p>
            <p className="mt-1 text-sm text-ink-500">{a.linkExpires}</p>
            {error && (
              <p role="alert" className="mt-3 rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                {error}
              </p>
            )}
            {notice && !error && <p className="mt-3 text-sm text-emerald-700">{notice}</p>}
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <button
                type="button"
                data-autofocus
                onClick={resend}
                disabled={sending || cooldown > 0}
                className="inline-flex items-center gap-1.5 rounded-[9px] border border-line px-3 py-1.5 text-sm font-medium text-ink-800 hover:border-ink-300 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {sending && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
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
