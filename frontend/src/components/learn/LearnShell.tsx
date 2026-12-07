"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { useT, intlLocale } from "@/lib/i18n";
import { describeError, errorText } from "@/lib/errors";
import { loginPath } from "@/lib/session";
import { useLearnAuth } from "@/lib/capacitacion/store";
import { Brand } from "../landing/Brand";
import { Icon } from "../icons";

/** A long date ("6 de diciembre de 2026") in the language of the interface. */
export function fmtDate(iso: string | undefined): string {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat(intlLocale(), { dateStyle: "long" }).format(d);
}
export function fmtDateTime(iso: string | undefined): string {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat(intlLocale(), { dateStyle: "medium", timeStyle: "short" }).format(d);
}

/** The frame of every training page: slim header, content column, footer. Printing hides everything but the content. */
export function LearnShell({ children, width = "max-w-4xl" }: { children: ReactNode; width?: string }) {
  const { t, locale } = useT();
  const { signedIn, role } = useLearnAuth();
  const showTeam = signedIn && role !== "viewer";
  const link = "inline-flex min-h-10 items-center whitespace-nowrap rounded-md px-2.5 text-[13px] font-medium text-ink2 hover:bg-panel2 hover:text-ink";
  return (
    <div className="min-h-screen bg-panel text-ink">
      <header className="learn-chrome z-30 sm:sticky sm:top-0 border-b border-line bg-panel/95 backdrop-blur">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-1 px-4 py-1.5 sm:py-2">
          <Link href="/capacitacion" aria-label={t("learn.title")} className="mr-auto inline-flex min-h-10 w-full items-center gap-3 sm:w-auto">
            <Brand />
            <span className="hidden border-l border-line pl-3 text-[13px] font-medium text-ink2 sm:inline">{t("learn.title")}</span>
          </Link>
          <Link href="/capacitacion/verificar" className={link} data-testid="learn-nav-verify">{t("learn.nav.verify")}</Link>
          {showTeam && <Link href="/capacitacion/equipo" className={link} data-testid="learn-nav-team">{t("learn.nav.team")}</Link>}
          <Link href="/" className={`${link} text-accent`} data-testid="learn-nav-app">{t("learn.nav.app")}</Link>
        </div>
      </header>
      <main className={`mx-auto w-full ${width} px-4 pb-16 pt-6 sm:pt-10`}>
        {locale !== "es" && <p data-testid="learn-es-notice" className="learn-chrome mb-5 rounded-[10px] border border-line bg-panel2 px-3 py-2 text-[12.5px] text-ink2">{t("learn.notice.es")}</p>}
        {children}
      </main>
      <style>{`@media print { .learn-chrome { display: none !important; } @page { margin: 12mm; } }`}</style>
    </div>
  );
}

/** A failed call as plain sentences, with "Reintentar" when trying again can help. Never a code or a status. */
export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useT();
  const d = describeError(error, { fallbackKey: "learn.err.load" });
  return (
    <div role="alert" data-testid="learn-error" className="rounded-[10px] border border-err/30 bg-err/5 p-4">
      <p className="text-[14px] leading-relaxed text-ink">{errorText(error, { fallbackKey: "learn.err.load" })}</p>
      {d.retry && onRetry && <button type="button" onClick={onRetry} className="mt-3 min-h-10 rounded-md border border-line-strong bg-panel px-3 text-[13px] font-medium text-ink hover:bg-panel2">{t("err.retry")}</button>}
    </div>
  );
}

export function Bar({ pct, label }: { pct: number; label?: string }) {
  return (
    <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={label} className="h-1.5 w-full overflow-hidden rounded-full bg-panel2">
      <div className="h-full rounded-full bg-accent transition-[width] duration-300" style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Skeleton() {
  return <div className="space-y-3" aria-hidden><div className="h-8 w-2/3 animate-pulse rounded-md bg-panel2" /><div className="h-24 animate-pulse rounded-[10px] bg-panel2" /><div className="h-24 animate-pulse rounded-[10px] bg-panel2" /></div>;
}

/** Asks to sign in (the exam and the team need the account), and comes back to this page afterwards. */
export function SignInCard({ title, body }: { title: string; body: string }) {
  const { t } = useT();
  const here = typeof window !== "undefined" ? window.location.pathname + window.location.search : "/capacitacion";
  return (
    <div data-testid="learn-signin" className="rounded-[10px] border border-line bg-panel2 p-5">
      <h2 className="text-[16px] font-semibold text-ink">{title}</h2>
      <p className="mt-1 text-[14px] leading-relaxed text-ink2">{body}</p>
      <Link href={loginPath(here)} data-testid="learn-signin-btn" className="mt-4 inline-flex min-h-10 items-center gap-2 rounded-md bg-accent px-4 text-[14px] font-semibold text-white hover:bg-accent-hover">
        {t("learn.signin.btn")}<Icon name="arrow" size={14} />
      </Link>
    </div>
  );
}

export const btnPrimary = "inline-flex min-h-11 items-center justify-center gap-2 rounded-md bg-accent px-4 text-[14px] font-semibold text-white hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50";
export const btnGhost = "inline-flex min-h-11 items-center justify-center gap-2 rounded-md border border-line-strong bg-panel px-4 text-[14px] font-medium text-ink hover:bg-panel2 disabled:cursor-not-allowed disabled:opacity-50";
