'use client';

/**
 * Identity step: name + email -> a 6-digit code by mail -> enter the code.
 * No password and no course progress. Rendered inline on the certification
 * exam page and inside the sign-in dialog. The server applies the name only
 * once the code is right, and answers the same for new and known addresses.
 */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { LoaderCircle, Mail } from 'lucide-react';

import { api, isAcademyError, saveSession, uploadLocalProgress, waitLabel, type Session } from '@/lib/academy';
import { ta, type AcademyDict } from '@/lib/academy-i18n';
import { fmt, type Locale } from '@/lib/i18n';

const COOLDOWN_S = 60;

function errorText(e: unknown, a: AcademyDict): string {
  if (!isAcademyError(e)) return a.errorGeneric;
  if (e.status === 0) return a.errorNetwork;
  if (e.status === 429) return fmt(a.errorRateLimit, { wait: waitLabel(e.retryAfter ?? COOLDOWN_S) });
  if (e.status === 503 || e.code === 'email_unavailable') return a.emailUnavailable;
  if (e.code === 'email_failed') return a.emailFailed;
  if (e.code === 'invalid_code') return a.wrongCode;
  if (e.status === 422 || e.code === 'validation') return a.invalidInput;
  return a.errorGeneric;
}

export function EmailCodeForm({
  locale,
  onDone,
  autoFocus = false,
  intro,
}: {
  locale: Locale;
  /** Called once the code was right and the session is stored. */
  onDone?: () => void;
  autoFocus?: boolean;
  /** Extra line under the first form (for example, "already took the exam?"). */
  intro?: string;
}) {
  const a = ta(locale);
  const id = useId();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [phase, setPhase] = useState<'form' | 'code'>('form');
  const [minutes, setMinutes] = useState(10);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  /** Seconds before "Resend" works again. */
  const [cooldown, setCooldown] = useState(0);
  /** Seconds before the form may be sent again after a 429. */
  const [blocked, setBlocked] = useState(0);
  const nameRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (phase === 'form' && !autoFocus) return;
    const t = window.setTimeout(() => (phase === 'form' ? nameRef : codeRef).current?.focus(), 0);
    return () => window.clearTimeout(t);
  }, [phase, autoFocus]);

  useEffect(() => {
    if (cooldown <= 0 && blocked <= 0) return;
    const t = window.setTimeout(() => {
      setCooldown((c) => Math.max(0, c - 1));
      setBlocked((c) => Math.max(0, c - 1));
    }, 1000);
    return () => window.clearTimeout(t);
  }, [cooldown, blocked]);

  const request = async () => {
    const r = await api<{ expires_in_minutes?: number }>('/auth/code', {
      method: 'POST',
      json: { name: name.trim(), email: email.trim(), locale },
    });
    setMinutes(r?.expires_in_minutes ?? 10);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);
    setBusy(true);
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
    if (busy || code.length < 6) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const s = await api<Session>('/auth/verify', { method: 'POST', json: { email: email.trim(), code } });
      saveSession(s);
      onDone?.();
      // Steps marked while signed out move to the account; a failure keeps them here.
      void uploadLocalProgress().catch(() => undefined);
    } catch (err) {
      setError(errorText(err, a));
      setCode('');
      codeRef.current?.focus();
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
      setCode('');
      setNotice(a.resent);
      setCooldown(COOLDOWN_S);
    } catch (err) {
      setError(errorText(err, a));
      if (isAcademyError(err) && err.status === 429) setCooldown(err.retryAfter ?? COOLDOWN_S);
    } finally {
      setBusy(false);
    }
  };

  const input =
    'mt-1 block w-full rounded-[9px] border border-line bg-surface px-3 py-2 text-sm text-ink-900 placeholder:text-ink-400 focus:border-accent-500 focus:outline-none focus:ring-2 focus:ring-accent-100';
  const primary =
    'inline-flex w-full items-center justify-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60';
  const errorBox = error && (
    <p role="alert" className="rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
      {error}
    </p>
  );

  if (phase === 'form') {
    return (
      <form onSubmit={submit} className="space-y-3">
        <label htmlFor={`${id}-name`} className="block text-sm font-medium text-ink-800">
          {a.name}
          <input
            id={`${id}-name`}
            ref={nameRef}
            type="text"
            required
            maxLength={120}
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-describedby={`${id}-hint`}
            className={input}
          />
          <span id={`${id}-hint`} className="mt-1 block text-xs font-normal text-ink-500">
            {a.nameHint}
          </span>
        </label>
        <label htmlFor={`${id}-email`} className="block text-sm font-medium text-ink-800">
          {a.email}
          <input
            id={`${id}-email`}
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
        {errorBox}
        <button type="submit" disabled={busy || blocked > 0 || !name.trim() || !email.trim()} className={primary}>
          {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
          {busy ? a.sending : a.sendLink}
        </button>
        {intro && <p className="text-xs leading-5 text-ink-600">{intro}</p>}
        <p className="text-xs leading-5 text-ink-500">{a.privacy}</p>
      </form>
    );
  }

  return (
    <div>
      <span className="flex h-10 w-10 items-center justify-center rounded-full bg-accent-50 text-accent-600">
        <Mail className="h-5 w-5" aria-hidden />
      </span>
      <h3 className="mt-3 text-base font-semibold text-ink-900">{a.checkInbox}</h3>
      <p className="mt-1 break-words text-sm leading-6 text-ink-700" role="status">
        {fmt(a.sentSignin, { email: email.trim(), minutes })}
      </p>
      <p className="mt-1 text-sm text-ink-500">{a.linkExpires}</p>
      <form onSubmit={confirm} className="mt-4 space-y-3">
        <label htmlFor={`${id}-code`} className="block text-sm font-medium text-ink-800">
          {a.codeField}
          {/* No maxLength: a code pasted with spaces must not be cut before the digits are kept. */}
          <input
            id={`${id}-code`}
            ref={codeRef}
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            required
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            className={`${input} text-center font-mono text-lg tracking-[0.4em]`}
          />
        </label>
        {errorBox}
        {notice && !error && (
          <p role="status" className="text-sm text-emerald-700">
            {notice}
          </p>
        )}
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
  );
}
