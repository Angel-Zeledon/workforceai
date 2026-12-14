"use client";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { academyApi } from "@/lib/capacitacion/api";
import { normalizeCode } from "@/lib/capacitacion/logic";
import type { PublicCertificate } from "@/lib/capacitacion/types";
import { ErrorBox, LearnShell, Skeleton, btnGhost, btnPrimary, fmtDate } from "./LearnShell";
import { AgentMark } from "../brand/AgentMark";
import { Icon } from "../icons";

/** The certificate: a page to read and to print (the header and buttons disappear on paper). */
export function CertificateView({ code }: { code: string }) {
  const { t } = useT();
  const [cert, setCert] = useState<PublicCertificate | null | undefined>(undefined);
  const [failed, setFailed] = useState<unknown>(null);
  const load = useCallback(() => {
    setFailed(null);
    const c = normalizeCode(code);
    if (!c) { setCert(null); return; }
    academyApi.certificate(c).then(setCert).catch(setFailed);
  }, [code]);
  useEffect(load, [load]);

  if (failed) return <LearnShell><ErrorBox error={failed} onRetry={load} /></LearnShell>;
  if (cert === undefined) return <LearnShell width="max-w-3xl"><Skeleton /></LearnShell>;
  if (!cert || !cert.valid) {
    return (
      <LearnShell width="max-w-3xl">
        <div data-testid="cert-notfound" className="rounded-[10px] border border-line bg-panel2 p-6">
          <h1 className="text-[20px] font-semibold">{t("learn.cert.notfound")}</h1>
          <p className="mt-2 text-[14px] text-ink2">{t("learn.cert.notfound.body")}</p>
          <Link href="/capacitacion/verificar" className={`${btnGhost} mt-4`}>{t("learn.nav.verify")}</Link>
        </div>
      </LearnShell>
    );
  }
  const url = `${typeof window !== "undefined" ? window.location.origin : ""}/capacitacion/verificar?codigo=${cert.code}`;
  return (
    <LearnShell width="max-w-4xl">
      <div className="learn-chrome mb-4 flex flex-wrap items-center justify-between gap-3">
        <Link href="/capacitacion" className="text-[13px] font-medium text-accent hover:underline">{t("learn.back.home")}</Link>
        <button type="button" className={btnPrimary} onClick={() => window.print()} data-testid="cert-print"><Icon name="doc" size={15} />{t("learn.cert.print")}</button>
      </div>
      <article data-testid="cert-page" className="relative rounded-[12px] border-2 border-accent bg-panel p-6 text-center sm:p-12">
        <div className="rounded-[8px] border border-line px-4 py-8 sm:px-10 sm:py-12">
          <div className="mx-auto flex w-fit items-center gap-2.5"><AgentMark size={30} tone="dark" /><span className="text-[15px] font-semibold tracking-tight">{t("brand.name")}</span></div>
          <p className="mt-8 text-[12px] font-semibold uppercase tracking-[0.18em] text-accent">{t("learn.cert.of")}</p>
          <p className="mt-6 text-[14px] text-ink2">{t("learn.cert.awarded")}</p>
          <h1 className="mt-2 break-words text-[30px] font-semibold leading-tight tracking-tight sm:text-[40px]" data-testid="cert-name">{cert.full_name}</h1>
          <p className="mt-5 text-[14px] text-ink2">{t("learn.cert.passedExam")}</p>
          <h2 className="mt-2 text-[22px] font-semibold text-ink sm:text-[26px]" data-testid="cert-title">{cert.title}</h2>
          <p className="mt-2 inline-block rounded-full bg-accent-soft px-3 py-0.5 text-[12px] font-semibold text-accent">{t(`learn.level.${cert.level}`)}</p>
          <dl className="mt-10 grid gap-4 text-left text-[13px] sm:grid-cols-2">
            <div><dt className="text-mute">{t("learn.cert.date")}</dt><dd className="mt-0.5 text-[15px] font-medium text-ink">{fmtDate(cert.issued_at)}</dd></div>
            <div><dt className="text-mute">{t("learn.cert.code")}</dt><dd className="mt-0.5 font-mono text-[15px] font-medium tracking-wide text-ink" data-testid="cert-code">{cert.code}</dd></div>
          </dl>
          <p className="mt-6 break-all text-[12px] text-mute">{t("learn.cert.verifyAt")} {url}</p>
        </div>
      </article>
    </LearnShell>
  );
}

/** Public check of a code: name, certification, level, date and whether it is valid (never the e-mail or the company). */
export function VerifyScreen() {
  const { t } = useT();
  const [value, setValue] = useState("");
  const [state, setState] = useState<"idle" | "busy" | "found" | "notfound" | "invalid" | "error">("idle");
  const [cert, setCert] = useState<PublicCertificate | null>(null);
  const [error, setError] = useState<unknown>(null);

  const check = useCallback(async (raw: string) => {
    const code = normalizeCode(raw);
    if (!code) { setState("invalid"); return; }
    setState("busy"); setError(null);
    try {
      const c = await academyApi.certificate(code);
      setCert(c); setState(c && c.valid ? "found" : "notfound");
    } catch (e) { setError(e); setState("error"); }
  }, []);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("codigo");
    if (q) { setValue(q); void check(q); }
  }, [check]);

  const submit = (e: FormEvent) => { e.preventDefault(); void check(value); };
  return (
    <LearnShell width="max-w-2xl">
      <h1 className="text-[26px] font-semibold tracking-tight" data-testid="verify-title">{t("learn.verify.title")}</h1>
      <p className="mt-2 text-[15px] text-ink2">{t("learn.verify.lead")}</p>
      <form onSubmit={submit} className="mt-6 flex flex-col gap-3 sm:flex-row">
        <label className="sr-only" htmlFor="verify-code">{t("learn.cert.code")}</label>
        <input id="verify-code" data-testid="verify-input" value={value} onChange={(e) => setValue(e.target.value)} placeholder="WFA-XXXX-XXXX" autoComplete="off" autoCapitalize="characters" spellCheck={false}
          className="min-h-11 flex-1 rounded-md border border-line-strong bg-panel px-3 font-mono text-[15px] uppercase tracking-wide text-ink outline-none focus:border-accent" />
        <button type="submit" disabled={state === "busy" || !value.trim()} className={btnPrimary} data-testid="verify-btn">{state === "busy" ? t("learn.verify.checking") : t("learn.verify.btn")}</button>
      </form>
      <div className="mt-6" aria-live="polite">
        {state === "invalid" && <p role="alert" data-testid="verify-invalid" className="rounded-[10px] border border-line bg-panel2 p-4 text-[14px] text-ink2">{t("learn.verify.invalid")}</p>}
        {state === "notfound" && <p data-testid="verify-notfound" className="rounded-[10px] border border-err/30 bg-err/5 p-4 text-[14px] text-ink">{t("learn.verify.notfound")}</p>}
        {state === "error" && <ErrorBox error={error} onRetry={() => void check(value)} />}
        {state === "found" && cert && (
          <div data-testid="verify-found" className="rounded-[10px] border border-ok/30 bg-ok/5 p-5">
            <p className="flex items-center gap-2 text-[14px] font-semibold text-ok"><Icon name="check" size={16} />{t("learn.verify.valid")}</p>
            <dl className="mt-3 grid gap-3 text-[14px] sm:grid-cols-2">
              <div><dt className="text-[12px] text-mute">{t("learn.verify.person")}</dt><dd className="font-medium text-ink">{cert.full_name}</dd></div>
              <div><dt className="text-[12px] text-mute">{t("learn.verify.cert")}</dt><dd className="font-medium text-ink">{cert.title}</dd></div>
              <div><dt className="text-[12px] text-mute">{t("learn.verify.level")}</dt><dd className="font-medium text-ink">{t(`learn.level.${cert.level}`)}</dd></div>
              <div><dt className="text-[12px] text-mute">{t("learn.cert.date")}</dt><dd className="font-medium text-ink">{fmtDate(cert.issued_at)}</dd></div>
            </dl>
            <Link href={`/capacitacion/certificado/${cert.code}`} className="mt-4 inline-block text-[13px] font-medium text-accent hover:underline">{t("learn.verify.open")}</Link>
          </div>
        )}
      </div>
    </LearnShell>
  );
}
