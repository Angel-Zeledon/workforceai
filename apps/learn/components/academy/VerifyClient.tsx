'use client';

/**
 * Public certificate page (/training/certificate/<ID>, /capacitacion/certificado/<ID>;
 * the older `/verify/?code=...` works too). Reads the ID from window.location
 * on mount, so the page stays a plain static file. A valid ID shows only the
 * certificate (PDF download and copy link); without one, or when it is revoked,
 * unknown or could not be checked, the lookup form. The API returns the holder's email too
 * (owner decision), shown on the sheet.
 */
import { useEffect, useState, type FormEvent } from 'react';
import { BadgeCheck, Check, Copy, Download, LoaderCircle, SearchX, ShieldAlert } from 'lucide-react';

import { Wordmark } from '@/components/Wordmark';
import { api, downloadCertificatePdf, formatDate, isAcademyError, normalizeCode, percent, type PublicCertificate } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { verifyHref } from '@/lib/course-links';
import { fmt, type Locale } from '@/lib/i18n';
import { LEARN_URL } from '@/lib/urls';

type Result = { kind: 'found'; cert: PublicCertificate } | { kind: 'missing' } | { kind: 'error'; message: string };

export function VerifyClient({ locale }: { locale: Locale }) {
  const a = ta(locale);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [copied, setCopied] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [pdfError, setPdfError] = useState<string | null>(null);
  /** An ID came in the address: wait for the answer before showing the form. */
  const [direct, setDirect] = useState(false);

  const check = async (raw: string) => {
    const code = normalizeCode(raw);
    setFormError(null);
    if (!code) {
      setResult(null);
      setFormError(a.invalidCode);
      return;
    }
    setInput(code);
    setBusy(true);
    try {
      const cert = await api<PublicCertificate>(`/certificates/${encodeURIComponent(code)}`);
      setResult({ kind: 'found', cert });
    } catch (e) {
      if (isAcademyError(e) && e.status === 404) setResult({ kind: 'missing' });
      else setResult({ kind: 'error', message: isAcademyError(e) && e.status === 0 ? a.errorNetwork : a.lookupError });
    } finally {
      setBusy(false);
      setDirect(false);
    }
    window.history.replaceState(null, '', verifyHref(locale, code));
  };

  useEffect(() => {
    // /training/certificate/<ID>/ or /capacitacion/certificado/<ID>/ (nginx serves one page
    // for every ID); the older ?code= form keeps working.
    const fromPath = /\/(?:certificate|certificado)\/([^/]+)\/?$/.exec(window.location.pathname)?.[1];
    const code = fromPath ? decodeURIComponent(fromPath) : new URLSearchParams(window.location.search).get('code');
    if (code) {
      setInput(code);
      setDirect(normalizeCode(code) !== null);
      void check(code);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!busy) void check(input);
  };

  const shareUrl = result?.kind === 'found' ? `${LEARN_URL}${verifyHref(locale, result.cert.code)}` : '';
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      window.prompt(a.copyLink, shareUrl);
    }
  };

  const download = async (code: string) => {
    setDownloading(true);
    setPdfError(null);
    try {
      await downloadCertificatePdf(code, locale);
    } catch (e) {
      setPdfError(isAcademyError(e) && e.status === 0 ? a.errorNetwork : a.errorGeneric);
    } finally {
      setDownloading(false);
    }
  };

  const lookAnother = () => {
    setResult(null);
    setInput('');
    setFormError(null);
    window.history.replaceState(null, '', verifyHref(locale));
  };

  const cert = result?.kind === 'found' ? result.cert : null;
  const secondary =
    'inline-flex items-center gap-1.5 rounded-[9px] border border-line bg-surface px-3 py-1.5 text-sm text-ink-800 hover:border-ink-300';

  if (direct) {
    return (
      <p className="mx-auto flex max-w-4xl items-center gap-2 px-4 py-14 text-sm text-ink-500 sm:px-6" role="status">
        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />
        {a.verifying}
      </p>
    );
  }

  return (
    <div className="mx-auto max-w-4xl px-4 py-10 sm:px-6 sm:py-14 print:max-w-none print:p-0">
      <div className={`mx-auto max-w-xl print:hidden ${cert?.status === 'valid' ? 'hidden' : ''}`}>
        <h1 className="text-3xl font-semibold tracking-tight text-ink-900">{a.verifyTitle}</h1>
        <p className="mt-3 text-[17px] leading-7 text-ink-600">{a.verifyLead}</p>
        <form onSubmit={submit} className="mt-6" noValidate>
          <label htmlFor="verify-code" className="block text-sm font-medium text-ink-800">
            {a.codeLabel}
          </label>
          <div className="mt-1 flex gap-2">
            <input
              id="verify-code"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={a.codePlaceholder}
              autoCapitalize="characters"
              autoComplete="off"
              spellCheck={false}
              aria-invalid={formError ? true : undefined}
              aria-describedby={formError ? 'verify-error' : undefined}
              className="block min-w-0 flex-1 rounded-[9px] border border-line bg-surface px-3 py-2 font-mono text-sm uppercase text-ink-900 placeholder:normal-case placeholder:text-ink-400 focus:border-accent-500 focus:outline-none focus:ring-2 focus:ring-accent-100"
            />
            <button
              type="submit"
              disabled={busy || !input.trim()}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
              {busy ? a.verifying : a.verify}
            </button>
          </div>
          {formError && (
            <p id="verify-error" role="alert" className="mt-2 text-sm text-red-700">
              {formError}
            </p>
          )}
        </form>
      </div>

      <div className="mt-8 print:mt-0" aria-live="polite">
        {cert?.status === 'valid' && (
          <>
            <div className="mb-4 flex justify-center print:hidden">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-sm font-medium text-emerald-700">
                <BadgeCheck className="h-4 w-4" aria-hidden />
                {a.valid}
              </span>
            </div>
            <article
              aria-label={a.sheetHeading}
              className="relative mx-auto max-w-[860px] rounded-[18px] border border-ink-300 bg-surface px-5 py-10 text-center sm:px-11 sm:py-12 print:border-ink-400"
            >
              <span className="pointer-events-none absolute inset-2.5 rounded-[12px] border border-accent-200" aria-hidden />
              <span className="relative inline-flex items-center gap-2.5 text-lg font-semibold text-ink-900">
                <Wordmark variant="tile" size={30} />
                Mymlflow Learning
              </span>
              <h2 className="relative mt-6 text-2xl font-semibold tracking-tight text-ink-900 sm:text-[2rem]">{a.sheetHeading}</h2>
              <p className="relative mt-4 text-[15px] text-ink-500">{a.sheetIntro}</p>
              <p className="relative mt-2 break-words text-3xl font-bold tracking-tight text-accent-700 sm:text-[2.5rem] sm:leading-tight">
                {cert.name}
              </p>
              {cert.email && <p className="relative mt-1 break-all text-sm text-ink-500">{cert.email}</p>}
              <p className="relative mx-auto mt-3 max-w-[56ch] text-base leading-7 text-ink-700">
                {a.sheetBody}
              </p>
              <p className="relative mt-2 text-base font-semibold text-ink-900">{cert.course_title[locale] ?? cert.course_title.en}</p>
              <div className="relative mt-6 flex flex-wrap justify-center gap-x-7 gap-y-2 text-sm font-semibold text-ink-900">
                {cert.score !== undefined && <span>{fmt(a.scoreLabel, { n: percent(cert.score) })}</span>}
                <span>{fmt(a.issuedOn, { date: formatDate(cert.issued_at, locale) })}</span>
                <span>
                  {a.code}: <span className="font-mono">{cert.code}</span>
                </span>
              </div>
              <p className="relative mt-7 text-[13px] leading-6 text-ink-500">
                {fmt(a.verifyAt, { url: shareUrl.replace(/[/]$/, '').replace(/^https?:\/\//, '') })}
                <br />
                {a.honestyNote}
              </p>
            </article>
            <div className="mt-5 flex flex-wrap justify-center gap-2 print:hidden">
              <button
                type="button"
                onClick={() => void download(cert.code)}
                disabled={downloading}
                className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {downloading ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden /> : <Download className="h-4 w-4" aria-hidden />}
                {downloading ? a.downloading : a.downloadPdf}
              </button>
              <button type="button" onClick={copy} className={secondary}>
                {copied ? <Check className="h-4 w-4 text-emerald-600" aria-hidden /> : <Copy className="h-4 w-4 text-ink-400" aria-hidden />}
                {copied ? a.linkCopied : a.copyLink}
              </button>
            </div>
            {pdfError && (
              <p role="alert" className="mt-3 text-center text-sm text-red-700 print:hidden">
                {pdfError}
              </p>
            )}
            <p className="mt-6 text-center text-sm print:hidden">
              <button type="button" onClick={lookAnother} className="text-accent-700 hover:underline">
                {a.verifyAnother}
              </button>
            </p>
          </>
        )}

        {cert?.status === 'revoked' && (
          <section className="mx-auto max-w-xl rounded-[14px] border border-amber-200 bg-amber-50 p-5 print:hidden">
            <h2 className="flex items-center gap-2 text-base font-semibold text-amber-900">
              <ShieldAlert className="h-5 w-5" aria-hidden />
              {a.revoked}
            </h2>
            <p className="mt-1.5 text-sm leading-6 text-amber-900/80">{a.revokedBody}</p>
            <p className="mt-2 text-xs text-amber-900/70">
              {a.code}: <span className="font-mono">{cert.code}</span>
            </p>
          </section>
        )}

        {result?.kind === 'missing' && (
          <section className="mx-auto max-w-xl rounded-[14px] border border-line bg-canvas p-5 print:hidden">
            <h2 className="flex items-center gap-2 text-base font-semibold text-ink-900">
              <SearchX className="h-5 w-5 text-ink-400" aria-hidden />
              {a.notFound}
            </h2>
            <p className="mt-1.5 text-sm leading-6 text-ink-600">{a.notFoundBody}</p>
          </section>
        )}

        {result?.kind === 'error' && (
          <div role="alert" className="mx-auto max-w-xl rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 print:hidden">
            <p>{result.message}</p>
            <button type="button" disabled={busy} onClick={() => void check(input)} className="mt-1 font-medium underline">
              {a.tryAgain}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
