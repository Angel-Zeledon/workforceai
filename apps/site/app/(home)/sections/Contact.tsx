'use client';

/**
 * "Talk to sales": posts to the public contact endpoint on the app API.
 * Honeypot field is visually hidden; the form records when it was shown and
 * when it was submitted so the server can reject instant bot posts.
 */
import { useRef, useState, type FormEvent } from 'react';
import { ArrowRight, CheckCircle2, Loader2 } from 'lucide-react';

import { CONTACT_ENDPOINT, SALES_EMAIL } from '@/lib/app-url';

const TEAM_SIZES = ['1-5', '6-20', '21-100', '101-500', '500+'] as const;

type Errors = Partial<Record<'name' | 'company' | 'email' | 'team_size' | 'message' | 'consent', string>>;
type Status = 'idle' | 'sending' | 'sent' | 'error';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const FIELD =
  'mt-1 block w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink-900 placeholder:text-ink-400 focus:border-accent-500 focus:outline-none focus:ring-2 focus:ring-accent-200 disabled:opacity-60';

function validate(data: FormData): Errors {
  const get = (k: string) => String(data.get(k) ?? '').trim();
  const errors: Errors = {};
  if (!get('name')) errors.name = 'Enter your name.';
  if (!get('company')) errors.company = 'Enter your company.';
  if (!EMAIL_RE.test(get('email'))) errors.email = 'Enter a valid work email.';
  if (!TEAM_SIZES.includes(get('team_size') as (typeof TEAM_SIZES)[number]))
    errors.team_size = 'Choose a team size.';
  const message = get('message');
  if (!message) errors.message = 'Tell us what you need.';
  else if (message.length > 2000) errors.message = 'Keep the message under 2000 characters.';
  if (data.get('consent') !== 'on') errors.consent = 'Please accept to continue.';
  return errors;
}

export function Contact() {
  const shownAt = useRef<number>(Date.now());
  const [status, setStatus] = useState<Status>('idle');
  const [errors, setErrors] = useState<Errors>({});
  const [serverError, setServerError] = useState('');

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (status === 'sending') return;
    const form = e.currentTarget;
    const data = new FormData(form);
    const found = validate(data);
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
          message: text('message'),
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
          ? 'Too many requests from your network. Please try again later or email us.'
          : res.status === 400 || res.status === 422
            ? 'Something in the form was not accepted. Please check it and try again.'
            : 'We could not send your message. Please try again or email us.',
      );
    } catch {
      setServerError('We could not reach the server. Please try again or email us.');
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
            Contact
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            Talk to sales
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-ink-600">
            Tell us about your team and what you want to build. The platform is sold by license.
          </p>
          <ol className="mt-5 space-y-2 text-sm text-ink-700">
            <li>1. Send the form.</li>
            <li>2. Our sales team replies by email within one business day.</li>
          </ol>
          <p className="mt-6 text-sm text-ink-600">
            Prefer email?{' '}
            <a href={`mailto:${SALES_EMAIL}`} className="font-medium text-accent-600 hover:underline">
              {SALES_EMAIL}
            </a>
          </p>
        </div>

        <div className="rounded-2xl border border-line bg-surface p-6 shadow-sm md:p-8">
          {status === 'sent' ? (
            <div role="status" className="flex flex-col items-start gap-3">
              <CheckCircle2 className="h-8 w-8 text-accent-600" aria-hidden />
              <h3 className="text-lg font-semibold text-ink-900">Thanks, we got your message</h3>
              <p className="text-sm text-ink-600">
                Our sales team will reply within one business day. We also sent a confirmation to
                your email.
              </p>
            </div>
          ) : (
            <form onSubmit={onSubmit} noValidate className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="c-name" className="text-sm font-medium text-ink-800">
                    Name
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
                    Company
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
                    Work email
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
                    Team size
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
                      Select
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
                    Role <span className="font-normal text-ink-500">(optional)</span>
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
                    Country <span className="font-normal text-ink-500">(optional)</span>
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
                  Message
                </label>
                <textarea
                  id="c-message"
                  name="message"
                  rows={4}
                  maxLength={2000}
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
                    I agree that mlflow may use these details to reply to my enquiry.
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
                    Sending
                  </>
                ) : (
                  <>
                    Send message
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
