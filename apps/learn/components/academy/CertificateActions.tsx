'use client';

/** Download PDF, copy the verification link and open the public page of one certificate. */
import Link from 'next/link';
import { useState } from 'react';
import { Check, Copy, Download, ExternalLink, LoaderCircle } from 'lucide-react';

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
    'inline-flex items-center gap-1.5 rounded-[9px] border border-line px-3 py-1.5 text-sm text-ink-800 transition-colors hover:border-ink-300';
  return (
    <div>
      <div className={`flex flex-wrap items-center gap-2 ${compact ? '' : 'mt-1'}`}>
        <button
          type="button"
          onClick={download}
          disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {busy ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden /> : <Download className="h-4 w-4" aria-hidden />}
          {busy ? a.downloading : a.downloadPdf}
        </button>
        <button type="button" onClick={copy} className={secondary}>
          {copied ? <Check className="h-4 w-4 text-emerald-600" aria-hidden /> : <Copy className="h-4 w-4 text-ink-400" aria-hidden />}
          <span aria-live="polite">{copied ? a.linkCopied : a.copyVerify}</span>
        </button>
        <Link href={publicPath} className={secondary}>
          <ExternalLink className="h-4 w-4 text-ink-400" aria-hidden />
          {a.viewPublic}
        </Link>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}
