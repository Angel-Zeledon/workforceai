"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { cyclesApi, type CycleCountry, type CycleExtra, type CycleView } from "@/lib/cyclesApi";
import { addExtra, removeExtra } from "@/lib/cyclesLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";

const OTHER = "__other";

/** Country, region, time zone, kind of department and the company's own days off of one department (the branch below it
 *  inherits them). The admin or the leader picks; the server checks every value. */
export function CalendarSettings({ view, onSaved }: { view: CycleView; onSaved: () => void }) {
  const { t, locale } = useT();
  const s = view.settings;
  const [countries, setCountries] = useState<CycleCountry[]>([]);
  const [professions, setProfessions] = useState<string[]>([]);
  const known = (c: string) => countries.some((x) => x.country === c);
  const [country, setCountry] = useState(s.country);
  const [other, setOther] = useState("");
  const [region, setRegion] = useState(s.region ?? "");
  const [zone, setZone] = useState(s.timezone ?? "");
  const [prof, setProf] = useState(s.profession ?? "");
  const [extra, setExtra] = useState<CycleExtra[]>(s.extra ?? []);
  const [date, setDate] = useState("");
  const [name, setName] = useState("");
  const [problem, setProblem] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { cyclesApi.countries(locale).then((r) => { setCountries(r.countries); setProfessions(r.professions); }).catch(() => undefined); }, [locale]);
  const picked = countries.find((c) => c.country === country);
  const isOther = country !== "" && countries.length > 0 && !known(country);
  const select = isOther ? OTHER : country;
  const regions = useMemo(() => picked?.regions ?? [], [picked]);

  const add = () => {
    const r = addExtra(extra, date, name);
    if (r.error) { setProblem(r.error); return; }
    setProblem(""); setExtra(r.list); setDate(""); setName("");
  };
  const save = async () => {
    if (isOther && other.trim().length !== 2) { setProblem("cyc.set.otherBad"); return; }
    setProblem("");
    setBusy(true);
    try {
      await cyclesApi.saveSettings(view.office_id, { country: isOther && other ? other.trim().toUpperCase() : country, region: regions.some((r) => r.id === region) ? region : "", timezone: zone.trim(), profession: prof, extra });
      setErr(null); onSaved();
    } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const lbl = "grid gap-1 text-[12px] font-semibold text-ink2";
  return (
    <div className="mt-3 grid gap-3 border-t border-line pt-3" data-testid="cyc-settings">
      <div className="grid gap-2 sm:grid-cols-2">
        <label className={lbl}>{t("cyc.set.country")}
          <select data-testid="cyc-country-select" className={inputCls} value={select} onChange={(e) => { const v = e.target.value; setCountry(v === OTHER ? "XX" : v); setRegion(""); if (v !== OTHER) setOther(""); }}>
            <option value="">{t("cyc.set.noCountry")}</option>
            {countries.map((c) => <option key={c.country} value={c.country}>{c.name}</option>)}
            <option value={OTHER}>{t("cyc.set.other")}</option>
          </select>
        </label>
        {regions.length > 0 && (
          <label className={lbl}>{t("cyc.set.region")}
            <select className={inputCls} value={region} onChange={(e) => setRegion(e.target.value)}>
              <option value="">{t("cyc.set.national")}</option>
              {regions.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </label>
        )}
        {isOther && (
          <label className={lbl}>{t("cyc.set.otherCode")}
            <input className={inputCls} maxLength={2} value={other} placeholder="BR" onChange={(e) => setOther(e.target.value.toUpperCase())} />
            <span className="text-[11.5px] font-normal text-mute">{t("cyc.set.otherHint")}</span>
          </label>
        )}
        <label className={lbl}>{t("cyc.set.zone")}
          <input className={inputCls} value={zone} placeholder={picked?.timezone ?? "America/Mexico_City"} onChange={(e) => setZone(e.target.value)} />
          <span className="text-[11.5px] font-normal text-mute">{t("cyc.set.zoneHint")}</span>
        </label>
        <label className={lbl}>{t("cyc.set.kind")}
          <select className={inputCls} value={prof} onChange={(e) => setProf(e.target.value)}>
            <option value="">{t("cyc.set.kindAuto")}</option>
            {professions.map((p) => <option key={p} value={p}>{t(`cyc.kind.${p}`)}</option>)}
          </select>
        </label>
      </div>

      <div className="grid gap-2">
        <p className="text-[12px] font-semibold text-ink2">{t("cyc.set.extra")}</p>
        <p className="text-[11.5px] text-mute">{t("cyc.set.extraHint")}</p>
        {extra.length > 0 && (
          <ul className="grid gap-1 text-[12.5px] text-ink2" data-testid="cyc-extra-list">
            {extra.map((e) => (
              <li key={e.date} className="flex items-center justify-between gap-2 rounded-md bg-panel2 px-2.5 py-1">
                <span><span className="font-semibold">{e.date}</span> {e.name}</span>
                <button type="button" className="text-[11.5px] font-semibold text-red-600 hover:underline" onClick={() => setExtra(removeExtra(extra, e.date))}>{t("cyc.remove")}</button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <label className={lbl}>{t("cyc.set.extraDate")}<input type="date" data-testid="cyc-extra-date" className={inputCls} value={date} onChange={(e) => setDate(e.target.value)} /></label>
          <label className={`${lbl} min-w-[180px] flex-1`}>{t("cyc.set.extraName")}<input data-testid="cyc-extra-name" className={inputCls} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} /></label>
          <button type="button" data-testid="cyc-extra-add" className={btnGhost} onClick={add}>{t("cyc.set.extraAdd")}</button>
        </div>
        {problem && <p role="alert" className="text-[12px] font-semibold text-red-600">{t(problem)}</p>}
      </div>

      <ErrorNote err={err} />
      <div><button type="button" data-testid="cyc-save" className={btnPrimary} disabled={busy} onClick={save}>{t("cyc.save")}</button></div>
    </div>
  );
}
