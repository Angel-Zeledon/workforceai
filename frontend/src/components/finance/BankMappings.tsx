"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { finReportApi } from "@/lib/finReportApi";
import { cleanAccount, mappingFromPicks, MAP_FIELDS, type MapField, type SavedMapping } from "@/lib/finReportLogic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

/** The columns remembered for each bank account of a department: when a bank file arrives, its columns are read without asking.
 * A person can add one by number (column 1, 2, 3…), see what is remembered, and remove it. */
export function BankMappings({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [items, setItems] = useState<SavedMapping[] | null>(null);
  const [account, setAccount] = useState("");
  const [role, setRole] = useState<"bank" | "ledger">("bank");
  const [cols, setCols] = useState<Partial<Record<MapField, string>>>({});
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { setItems(await finReportApi.mappings(officeId)); setErr(""); } catch (e) { setItems([]); setErr(errorText(e)); }
  }, [officeId]);
  useEffect(() => { void load(); }, [load]);

  const add = async () => {
    const acct = cleanAccount(account);
    const picks: Partial<Record<MapField, number | "">> = {};
    for (const f of MAP_FIELDS) {
      const raw = (cols[f] ?? "").trim();
      if (raw === "") continue;
      const n = Number(raw);
      if (!Number.isInteger(n) || n < 1 || n > 200) { setErr(t("finmap.err.col")); return; }
      picks[f] = n - 1;
    }
    const m = mappingFromPicks(picks);
    if (!acct || !m) { setErr(t(!acct ? "finmap.err.account" : "finreport.err.mapping")); return; }
    setBusy(true); setErr("");
    try { await finReportApi.saveMapping(officeId, acct, role, m); setAccount(""); setCols({}); await load(); } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };

  const remove = async (s: SavedMapping) => {
    setBusy(true); setErr("");
    try { await finReportApi.removeMapping(officeId, s.account, s.role); await load(); } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };

  return (
    <section className="rounded-[10px] border border-line bg-panel p-4" data-testid="bank-mappings">
      <h3 className="text-sm font-semibold text-ink">{t("finmap.title")}</h3>
      <p className="mt-1 text-xs text-muted">{t("finmap.hint")}</p>
      {err && <p role="alert" className="mt-2 text-xs text-red-600">{err}</p>}
      {items && items.length === 0 && <p className="mt-3 text-xs text-muted">{t("finmap.empty")}</p>}
      <ul className="mt-3 grid gap-1.5">
        {(items ?? []).map((s) => (
          <li key={s.account + s.role} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-[13px] text-ink">
            <span><span className="font-semibold">{s.account}</span> · {t(`finmap.role.${s.role}`)} · {MAP_FIELDS.filter((f) => typeof s.mapping.cols[f] === "number").map((f) => `${t(`finreport.field.${f}`)} ${(s.mapping.cols[f] ?? 0) + 1}`).join(", ")}</span>
            <button type="button" className={btnDanger} disabled={busy} onClick={() => void remove(s)}>{t("finmap.remove")}</button>
          </li>
        ))}
      </ul>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <label className="text-xs font-semibold text-ink">{t("finreport.account")}
          <input className={`${inputCls} mt-1`} value={account} maxLength={80} placeholder={t("finreport.account.ph")} onChange={(e) => setAccount(e.target.value)} />
        </label>
        <label className="text-xs font-semibold text-ink">{t("finmap.role")}
          <select className={`${inputCls} mt-1`} value={role} onChange={(e) => setRole(e.target.value as "bank" | "ledger")}>
            <option value="bank">{t("finmap.role.bank")}</option>
            <option value="ledger">{t("finmap.role.ledger")}</option>
          </select>
        </label>
        {MAP_FIELDS.map((f) => (
          <label key={f} className="text-xs text-ink">{t(`finreport.field.${f}`)} <span className="text-muted">({t("finmap.colno")})</span>
            <input className={`${inputCls} mt-1`} inputMode="numeric" value={cols[f] ?? ""} onChange={(e) => setCols({ ...cols, [f]: e.target.value })} />
          </label>
        ))}
      </div>
      <div className="mt-3 flex gap-2">
        <button type="button" className={btnPrimary} disabled={busy} onClick={() => void add()}>{t("finmap.save")}</button>
        <button type="button" className={btnGhost} onClick={() => { setAccount(""); setCols({}); setErr(""); }}>{t("finmap.clear")}</button>
      </div>
    </section>
  );
}
