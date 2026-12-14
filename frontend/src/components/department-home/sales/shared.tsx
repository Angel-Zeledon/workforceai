"use client";
import type { ConceptId } from "@/lib/conceptRegistry";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useRef, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { base64Of } from "@/lib/salesLogic";
import type { Upload } from "@/lib/salesApi";
import { btnGhost } from "../../org/shared";
import { ErrorNote } from "../../ui/ErrorNote";

export const field = "w-full rounded-lg border border-line-strong bg-panel px-3 py-2 text-[13px] text-ink";
export const card = "rounded-[10px] border border-line bg-panel p-3";

/** Runs a call keeping `busy` and the error in one place, so each panel only says what to do. */
export function useRun() {
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const run = async (key: string, fn: () => Promise<unknown>, after?: () => void) => {
    setBusy(key); setErr(null);
    try { await fn(); after?.(); } catch (e) { setErr(e); }
    setBusy("");
  };
  return { busy, err, setErr, run };
}

/** A button that opens the file picker and hands the file over as the API takes it (CSV or Excel, read in the browser). */
export function FilePick({ label, accept = ".csv,.xlsx,.json,.tsv", onFile, disabled, testid }: { label: ReactNode; accept?: string; onFile: (f: Upload) => void; disabled?: boolean; testid?: string }) {
  const ref = useRef<HTMLInputElement>(null);
  const { t } = useT();
  const [err, setErr] = useState(false);
  return (
    <span className="inline-flex flex-col">
      <input ref={ref} type="file" accept={accept} className="hidden" data-testid={testid} onChange={async (e) => {
        const f = e.target.files?.[0]; e.target.value = "";
        if (!f) return;
        if (f.size > 15 << 20) { setErr(true); return; }
        setErr(false);
        onFile({ file_name: f.name, data_base64: base64Of(await f.arrayBuffer()) });
      }} />
      <button type="button" disabled={disabled} className={btnGhost} onClick={() => ref.current?.click()}>{label}</button>
      {err && <span className="mt-1 text-[11.5px] text-err">{t("sv.file.big")}</span>}
    </span>
  );
}

export function Notice({ err, onRetry }: { err: unknown; onRetry?: () => void }) {
  return <ErrorNote err={err} onRetry={onRetry} className="mb-3" />;
}

export function Badge({ tone, children }: { tone: "ok" | "warn" | "err" | "mute" | "accent"; children: ReactNode }) {
  const c = { ok: "bg-ok/10 text-ok", warn: "bg-amber-500/10 text-amber-700", err: "bg-err/10 text-err", mute: "bg-panel2 text-mute", accent: "bg-accent-soft text-accent" }[tone];
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold ${c}`}>{children}</span>;
}

export function Section({ title, hint, children, actions, help }: { title: string; hint?: string; children: ReactNode; actions?: ReactNode; help?: ConceptId }) {
  return (
    <section className="mb-5">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-[14px] font-semibold text-ink">{title}{help && <ConceptHelp id={help} className="ml-1.5" />}</h3>
        <div className="ml-auto flex flex-wrap gap-2">{actions}</div>
      </div>
      {hint && <p className="mb-2 text-[12.5px] text-mute">{hint}</p>}
      {children}
    </section>
  );
}
