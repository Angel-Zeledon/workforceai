'use client';

/**
 * "Talk to sales": posts to the public contact endpoint on the app API.
 * Honeypot field is visually hidden; the form records when it was shown and
 * when it was submitted so the server can reject instant bot posts.
 */
import { useRef, useState, type FormEvent } from 'react';
import { ArrowRight, CheckCircle2, Loader2 } from 'lucide-react';

import { labsCopy, type LabsCopy } from '@/lib/labs-copy';
import type { Locale } from '@/lib/i18n';
import { CONTACT_ENDPOINT, SALES_EMAIL, type Product } from '@/lib/app-url';

const TEAM_SIZES = ['1-5', '6-20', '21-100', '101-500', '500+'] as const;

type Errors = Partial<Record<'name' | 'company' | 'email' | 'team_size' | 'message' | 'consent', string>>;
type Status = 'idle' | 'sending' | 'sent' | 'error';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const FIELD =
  'mt-1 block w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink-900 placeholder:text-ink-400 focus:border-accent-500 focus:outline-none focus:ring-2 focus:ring-accent-200 disabled:opacity-60';

function validate(data: FormData, c: LabsCopy['contact']): Errors {
  const get = (k: string) => String(data.get(k) ?? '').trim();
  const errors: Errors = {};
  if (!get('name')) errors.name = c.errName;
  if (!get('company')) errors.company = c.errCompany;
  if (!EMAIL_RE.test(get('email'))) errors.email = c.errEmail;
  if (!TEAM_SIZES.includes(get('team_size') as (typeof TEAM_SIZES)[number]))
    errors.team_size = c.errTeam;
  const message = get('message');
  if (!message) errors.message = c.errMessage;
  else if (message.length > 1980) errors.message = c.errMessageLong;
  if (data.get('consent') !== 'on') errors.consent = c.errConsent;
  return errors;
}

const PRODUCT_TAG: Record<Product, string> = { office: '[mymlflow Office] ', labs: '[mymlflow Labs] ' };

/** `product` tells sales which app the enquiry is about; the home page leaves it out. */
export function Contact({ locale, product }: { locale: Locale; product?: Product }) {
  const c = labsCopy(locale).contact;
  const shownAt = useRef<number>(Date.now());
  const [status, setStatus] = useState<Status>('idle');
  const [errors, setErrors] = useState<Errors>({});
  const [serverError, setServerError] = useState('');

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (status === 'sending') return;
    const form = e.currentTarget;
    const data = new FormData(form);
    const found = validate(data, c);
    setErrors(found);
    if (Object.keys(found).length > 0) {
      const first = Object.keys(found)[0];
      form.querySelector<HTMLElement>(`[name="${first}"]`)?.focus();
      return;
    }
    const text = (k: string) => String(data.get(k) ?? '').trim();
    setStatus('sending');
    setServerError('');
    try {
      const res = await fetch(CONTACT_ENDPOINT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: text('name'),
          company: text('company'),
          email: text('email'),
          role: text('role') || null,
          team_size: text('team_size'),
          country: text('country') || null,
          message: `${product ? PRODUCT_TAG[product] : ''}${text('message')}`,
          consent: true,
          website: text('website'),
          started_at: shownAt.current,
          submitted_at: Date.now(),
        }),
      });
      if (res.status === 201) {
        setStatus('sent');
        return;
      }
      setServerError(
        res.status === 429
          ? c.srvRate
          : res.status === 400 || res.status === 422
            ? c.srvInvalid
            : c.srvFail,
      );
    } catch {
      setServerError(c.srvNet);
    }
    setStatus('error');
  }

  const sending = status === 'sending';
  const err = (k: keyof Errors) =>
    errors[k] ? (
      <p id={`${k}-error`} className="mt-1 text-xs text-red-600">
        {errors[k]}
      </p>
    ) : null;
  const a11y = (k: keyof Errors) => ({
    'aria-invalid': errors[k] ? true : undefined,
    'aria-describedby': errors[k] ? `${k}-error` : undefined,
  });

  return (
    <section id="contact" className="scroll-mt-16 border-t border-ink-100 bg-canvas py-16 md:py-20">
      <div className="mx-auto grid max-w-5xl gap-10 px-4 sm:px-6 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            {c.eyebrow}
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            {c.title}
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-ink-600">
            {c.intro}
          </p>
          <ol className="mt-5 space-y-2 text-sm text-ink-700">
            <li>{c.step1}</li>
            <li>{c.step2}</li>
          </ol>
          <p className="mt-6 text-sm text-ink-600">
            {c.preferEmail}{' '}
            <a href={`mailto:${SALES_EMAIL}`} className="font-medium text-accent-600 hover:underline">
              {SALES_EMAIL}
            </a>
          </p>
        </div>

        <div className="rounded-2xl border border-line bg-surface p-6 shadow-sm md:p-8">
          {status === 'sent' ? (
            <div role="status" className="flex flex-col items-start gap-3">
              <CheckCircle2 className="h-8 w-8 text-accent-600" aria-hidden />
              <h3 className="text-lg font-semibold text-ink-900">{c.thanksTitle}</h3>
              <p className="text-sm text-ink-600">
                {c.thanksBody}
              </p>
            </div>
          ) : (
            <form onSubmit={onSubmit} noValidate className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="c-name" className="text-sm font-medium text-ink-800">
                    {c.name}
                  </label>
                  <input
                    id="c-name"
                    name="name"
                    autoComplete="name"
                    maxLength={120}
                    disabled={sending}
                    className={FIELD}
                    {...a11y('name')}
                  />
                  {err('name')}
                </div>
                <div>
                  <label htmlFor="c-company" className="text-sm font-medium text-ink-800">
                    {c.company}
                  </label>
                  <input
                    id="c-company"
                    name="company"
                    autoComplete="organization"
                    maxLength={160}
                    disabled={sending}
                    className={FIELD}
                    {...a11y('company')}
                  />
                  {err('company')}
                </div>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="c-email" className="text-sm font-medium text-ink-800">
                    {c.email}
                  </label>
                  <input
                    id="c-email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    maxLength={254}
                    disabled={sending}
                    className={FIELD}
                    {...a11y('email')}
                  />
                  {err('email')}
                </div>
                <div>
                  <label htmlFor="c-team" className="text-sm font-medium text-ink-800">
                    {c.team}
                  </label>
                  <select
                    id="c-team"
                    name="team_size"
                    defaultValue=""
                    disabled={sending}
                    className={FIELD}
                    {...a11y('team_size')}
                  >
                    <option value="" disabled>
                      {c.select}
                    </option>
                    {TEAM_SIZES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                  {err('team_size')}
                </div>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="c-role" className="text-sm font-medium text-ink-800">
                    {c.role} <span className="font-normal text-ink-500">{c.optional}</span>
                  </label>
                  <input
                    id="c-role"
                    name="role"
                    autoComplete="organization-title"
                    maxLength={120}
                    disabled={sending}
                    className={FIELD}
                  />
                </div>
                <div>
                  <label htmlFor="c-country" className="text-sm font-medium text-ink-800">
                    {c.country} <span className="font-normal text-ink-500">{c.optional}</span>
                  </label>
                  <input
                    id="c-country"
                    name="country"
                    autoComplete="country-name"
                    maxLength={80}
                    disabled={sending}
                    className={FIELD}
                  />
                </div>
              </div>
              <div>
                <label htmlFor="c-message" className="text-sm font-medium text-ink-800">
                  {c.message}
                </label>
                <textarea
                  id="c-message"
                  name="message"
                  rows={4}
                  maxLength={1980}
                  disabled={sending}
                  className={FIELD}
                  {...a11y('message')}
                />
                {err('message')}
              </div>

              {/* Honeypot: hidden from sight and assistive tech; bots fill it. */}
              <div
                aria-hidden="true"
                style={{ position: 'absolute', left: '-10000px', width: 1, height: 1, overflow: 'hidden' }}
              >
                <label htmlFor="c-website">Website</label>
                <input id="c-website" name="website" tabIndex={-1} autoComplete="off" />
              </div>

              <div>
                <label className="flex items-start gap-2 text-sm text-ink-700">
                  <input
                    type="checkbox"
                    name="consent"
                    disabled={sending}
                    className="mt-0.5 h-4 w-4 rounded border-line text-accent-600"
                    {...a11y('consent')}
                  />
                  <span>
                    {c.consent}
                  </span>
                </label>
                {err('consent')}
              </div>

              {status === 'error' && (
                <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                  {serverError}{' '}
                  <a href={`mailto:${SALES_EMAIL}`} className="font-medium underline">
                    {SALES_EMAIL}
                  </a>
                </p>
              )}

              <button
                type="submit"
                disabled={sending}
                className="inline-flex items-center justify-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-70"
              >
                {sending ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                    {c.sending}
                  </>
                ) : (
                  <>
                    {c.send}
                    <ArrowRight className="h-4 w-4" aria-hidden />
                  </>
                )}
              </button>
            </form>
          )}
        </div>
      </div>
    </section>
  );
}
