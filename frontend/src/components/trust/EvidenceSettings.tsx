"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { describeError } from "@/lib/errors";
import { trustApi, type TrustSettings } from "@/lib/trustApi";

/** The organization's evidence rules (the owner changes them; never below the platform's floors). */
export function EvidenceSettings({ onSaved }: { onSaved: () => void }) {
  const { t } = useT();
  const [s, setS] = useState<TrustSettings | null>(null);
  const [floors, setFloors] = useState<Record<string, number>>({});
  const [open, setOpen] = useState(false);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open && !s) trustApi.settings().then((r) => { setS(r.settings); setFloors(r.floors); }).catch((e) => setMsg(describeError(e).title)); }, [open, s]);
  const num = (k: keyof TrustSettings, min: number) => (
    <label className="flex items-center justify-between gap-2 text-[11.5px] text-ink2">{t(`evidence.settings.${k}`)}
      <input type="number" min={min} value={s?.[k] ?? ""} onChange={(e) => s && setS({ ...s, [k]: Number(e.target.value) })}
        className="w-20 rounded border border-line-strong bg-panel px-2 py-0.5 text-right" /></label>
  );
  const save = async () => {
    if (!s) return;
    setBusy(true); setMsg("");
    try { await trustApi.saveSettings(s); setMsg(t("evidence.settings.saved")); onSaved(); } catch (e) { setMsg(describeError(e).title); }
    setBusy(false);
  };
  return (
    <div className="mt-2">
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="text-[11px] font-medium text-accent hover:underline">{t("evidence.settings.open")}</button>
      {open && s && (
        <div className="mt-1 space-y-1 rounded-lg border border-line p-2">
          <p className="text-[10.5px] text-mute">{t("evidence.settings.intro")}</p>
          {num("min_cases", floors.min_cases ?? 20)}
          {num("shadow_tasks", floors.shadow_tasks ?? 10)}
          {num("hasty_seconds", floors.hasty_seconds ?? 1)}
          <button type="button" disabled={busy} onClick={save} className="min-h-[32px] rounded-lg bg-accent px-3 text-[12px] font-semibold text-white disabled:opacity-50">{t("evidence.settings.save")}</button>
        </div>
      )}
      {msg && <p role="status" className="mt-1 text-[11px] text-ink2">{msg}</p>}
    </div>
  );
}
