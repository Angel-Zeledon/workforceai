'use client';

/** Open the public page, download the PDF and copy the verification link of one certificate. */
import { useState } from 'react';
import { Award, Check, Copy, Download, LoaderCircle } from 'lucide-react';

import { downloadCertificatePdf, isAcademyError } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { verifyHref } from '@/lib/course-links';
import type { Locale } from '@/lib/i18n';
import { LEARN_URL } from '@/lib/urls';

export function CertificateActions({ code, locale, compact = false }: { code: string; locale: Locale; compact?: boolean }) {
  const a = ta(locale);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const publicPath = verifyHref(locale, code);
  const publicUrl = `${LEARN_URL}${publicPath}`;

  const download = async () => {
    setBusy(true);
    setError(null);
    try {
      await downloadCertificatePdf(code, locale);
    } catch (e) {
      setError(isAcademyError(e) && e.status === 0 ? a.errorNetwork : a.errorGeneric);
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(publicUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      window.prompt(a.copyVerify, publicUrl);
    }
  };

  const secondary =
    'inline-flex items-center gap-1.5 rounded-[9px] border border-line bg-surface px-3 py-1.5 text-sm text-ink-800 transition-colors hover:border-ink-300';
  return (
    <div>
      <div className={`flex flex-wrap items-center gap-2 ${compact ? '' : 'mt-1'}`}>
        {/* A plain link: nginx answers every ID with one static page, so there is no route to prefetch. */}
        <a
          href={publicPath}
          className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-700"
        >
          <Award className="h-4 w-4" aria-hidden />
          {a.viewCertificate}
        </a>
        <button
          type="button"
          onClick={download}
          disabled={busy}
          className={`${secondary} disabled:cursor-not-allowed disabled:opacity-60`}
        >
          {busy ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden /> : <Download className="h-4 w-4 text-ink-400" aria-hidden />}
          {busy ? a.downloading : a.downloadPdf}
        </button>
        <button type="button" onClick={copy} className={secondary}>
          {copied ? <Check className="h-4 w-4 text-emerald-600" aria-hidden /> : <Copy className="h-4 w-4 text-ink-400" aria-hidden />}
          <span aria-live="polite">{copied ? a.linkCopied : a.copyVerify}</span>
        </button>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}
