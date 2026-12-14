"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { tradesApi } from "@/lib/tradesApi";
import { opsitApi, type Sop } from "@/lib/opsitApi";
import { base64Of } from "@/lib/salesLogic";
import {
  FLAG_DECISIONS, INSPECTION_TEMPLATES, checklistFromSop, checklistFromTemplate, flagKindKey, flagNeedsNote, flagReady, inspectionBody, inspectionComplete,
  inspectionFails, photoOf, sopUsable, sortFlags, tone, type Answer, type ChecklistItem, type ScanFlag,
} from "@/lib/tradesLogic";
import type { PersonRef } from "@/lib/officesLogic";
import { btnGhost } from "../../org/shared";
import { Badge, Notice, card, field, useRun } from "../sales/shared";

const money = (cents: number, locale: string) => new Intl.NumberFormat(locale, { style: "currency", currency: "MXN" }).format(cents / 100);

/** Photo of an incident: it is kept in the department's own folder and read (text only, through the usual file policy); the
 *  person sees what was read and may correct it before saving the report. */
export function PhotoInput({ office, value, set }: { office: string; value: unknown; set: (x: unknown) => void }) {
  const { t } = useT();
  const p = photoOf(value);
  const { busy, err, run } = useRun();
  const pick = (f: File | undefined) => {
    if (!f) return;
    void run("photo", async () => {
      const r = await tradesApi.post("/quality/photos", { office_id: office, name: f.name, data_base64: base64Of(await f.arrayBuffer()) }) as { path: string; text?: string; reason?: string };
      set({ path: r.path, text: r.text ?? "", reason: r.reason ?? "" });
    });
  };
  return (
    <div className="grid gap-1.5" data-testid="tr-photo">
      <input type="file" accept="image/*" capture="environment" disabled={busy === "photo"} onChange={(e) => pick(e.target.files?.[0])} data-testid="tr-photo-file" />
      {busy === "photo" && <span className="text-[12px] text-mute">{t("tr.photo.reading")}</span>}
      <Notice err={err} />
      {p.path && (
        <>
          <span className="text-[12px] text-ok">{t("tr.photo.saved")}</span>
          {p.reason && <span className="text-[12px] text-mute">{t(`tr.photo.why.${["ocr_unavailable", "ocr_failed", "budget"].includes(p.reason) ? p.reason : "ocr_failed"}`)}</span>}
          <textarea className={field} rows={2} value={p.text} placeholder={t("tr.photo.text")} onChange={(e) => set({ ...p, text: e.target.value })} />
        </>
      )}
    </div>
  );
}

/** Unusual movements of a statement: each flag is reviewed (reviewed, set aside, or escalated); setting aside or escalating asks
 *  for the reason, and the server keeps who decided and why in the audit. */
export function ScanReview({ rows, reload, locale }: { rows: Record<string, unknown>[]; reload: () => void; locale: string }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [pick, setPick] = useState<{ scan: string; index: number; d: string } | null>(null);
  const [note, setNote] = useState("");
  const decide = (scan: string, index: number, d: string) => run(`${scan}:${index}`, () => tradesApi.post(`/treasury/scans/${encodeURIComponent(scan)}/flags/${index}`, { status: d, note: note.trim() }), () => { setPick(null); setNote(""); reload(); });
  return (
    <div className="grid gap-3" data-testid="tr-scans">
      <Notice err={err} />
      {rows.map((r) => {
        const flags = sortFlags(r.flags as ScanFlag[] | null);
        const open = flags.filter((f) => f.status === "open").length;
        const id = String(r.id);
        return (
          <section key={id} className={card} data-testid="tr-scan">
            <div className="flex flex-wrap items-center gap-2 text-[13.5px] font-medium text-ink">
              <span>{[r.account, r.from && r.to ? `${r.from} – ${r.to}` : ""].filter(Boolean).join(" · ") || t("tr.untitled")}</span>
              <Badge tone={open ? "warn" : "ok"}>{open ? t("tr.scan.open", { n: open }) : t("tr.scan.allReviewed")}</Badge>
            </div>
            <div className="text-[12px] text-mute">{t("tr.scan.movements", { n: Number(r.movements) || 0 })}</div>
            {flags.length === 0 && <p className="mt-2 text-[12.5px] text-mute">{t("tr.scan.none")}</p>}
            <ul className="mt-2 grid gap-2">
              {flags.map((f) => {
                const k = `${id}:${f.index}`;
                const choosing = pick?.scan === id && pick.index === f.index;
                return (
                  <li key={f.index} className="rounded-lg border border-line p-2" data-testid="tr-flag">
                    <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                      <Badge tone={f.status === "open" ? "warn" : tone(f.status)}>{t(`tr.flag.s.${f.status}`)}</Badge>
                      <span className="font-medium text-ink">{t(flagKindKey(f.kind))}</span>
                      <span className="text-ink2">{f.date} · {money(f.amount, locale)}{f.counterparty ? ` · ${f.counterparty}` : ""}{f.reference ? ` · ${f.reference}` : ""}</span>
                    </div>
                    {f.note && <p className="mt-1 text-[12px] text-mute">{f.note}</p>}
                    {f.status === "open" && !choosing && (
                      <div className="mt-1.5 flex flex-wrap gap-2">
                        {FLAG_DECISIONS.map((d) => (
                          <button key={d} type="button" className={btnGhost} disabled={busy === k} data-testid={`tr-flag-${d}`}
                            onClick={() => (flagNeedsNote(d) ? (setPick({ scan: id, index: f.index, d }), setNote("")) : void decide(id, f.index, d))}>{t(`tr.flag.a.${d}`)}</button>
                        ))}
                      </div>
                    )}
                    {choosing && pick && (
                      <div className="mt-1.5 grid gap-1.5">
                        <label className="grid gap-1 text-[12px] text-ink2">{t("tr.flag.reason")}
                          <textarea className={field} rows={2} value={note} onChange={(e) => setNote(e.target.value)} data-testid="tr-flag-note" />
                        </label>
                        <div className="flex gap-2">
                          <button type="button" className="min-h-9 rounded-lg bg-accent px-3 text-[13px] font-semibold text-white disabled:opacity-50" disabled={busy === k || !flagReady(pick.d, note)} data-testid="tr-flag-confirm" onClick={() => void decide(id, f.index, pick.d)}>{t(`tr.flag.a.${pick.d}`)}</button>
                          <button type="button" className={btnGhost} onClick={() => setPick(null)}>{t("tr.cancel")}</button>
                        </div>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

interface Checklist { id: string; name: string; items: { id: string; text: string; critical?: boolean }[] }

/** Inspections: pick a checklist (or make one from a ready template or from a published, current procedure), answer every
 *  item, and save. A failed item needs a note; the server also refuses an incomplete inspection and can raise the
 *  nonconformity. */
export function InspectionCreate({ office, people, done }: { office: string; people: PersonRef[]; done: () => void }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [lists, setLists] = useState<Checklist[]>([]);
  const [sel, setSel] = useState("");
  const [mode, setMode] = useState<"answer" | "new">("answer");
  const [place, setPlace] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [ans, setAns] = useState<Record<string, Answer>>({});
  const [raise, setRaise] = useState(false);
  const [owner, setOwner] = useState("");
  const [tpl, setTpl] = useState(INSPECTION_TEMPLATES[0].key);
  const [name, setName] = useState("");
  const [sops, setSops] = useState<Sop[]>([]);
  const [sopId, setSopId] = useState("");
  const loadLists = useCallback(() => { tradesApi.list("/quality/checklists", office, "checklists").then((r) => setLists(r as unknown as Checklist[])).catch(() => setLists([])); }, [office]);
  useEffect(loadLists, [loadLists]);
  useEffect(() => { opsitApi.sops(office).then((r) => setSops(r.sops.filter(sopUsable))).catch(() => setSops([])); }, [office]);
  const cl = lists.find((l) => l.id === sel);
  const items = cl?.items ?? [];
  const setA = (id: string, p: Partial<Answer>) => setAns((c) => ({ ...c, [id]: { ...(c[id] ?? { result: "" as const, note: "" }), ...p } }));
  const fails = inspectionFails(items, ans);
  const ready = !!cl && place.trim().length > 1 && inspectionComplete(items, ans) && (!raise || !!owner);
  const saveList = (list: ChecklistItem[], nm: string) => run("list", () => tradesApi.post("/quality/checklists", { office_id: office, name: nm.trim(), items: list }), () => { setName(""); setMode("answer"); loadLists(); });
  const fromSop = async () => {
    const s = await opsitApi.sop(sopId);
    await saveList(checklistFromSop(s.steps), name.trim() || s.title);
  };
  return (
    <div className={`${card} mb-3 grid gap-3`} data-testid="tr-inspection-form">
      <Notice err={err} />
      <div className="flex gap-2 text-[12.5px]">
        <button type="button" className={btnGhost} aria-pressed={mode === "answer"} onClick={() => setMode("answer")}>{t("tr.insp.answer")}</button>
        <button type="button" className={btnGhost} aria-pressed={mode === "new"} data-testid="tr-checklist-new" onClick={() => setMode("new")}>{t("tr.insp.newList")}</button>
      </div>
      {mode === "new" ? (
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="grid gap-1 text-[12px] text-ink2">{t("tr.insp.listName")}<input className={field} value={name} onChange={(e) => setName(e.target.value)} /></label>
          <div />
          <label className="grid gap-1 text-[12px] text-ink2">{t("tr.insp.fromTemplate")}
            <select className={field} value={tpl} onChange={(e) => setTpl(e.target.value)}>{INSPECTION_TEMPLATES.map((x) => <option key={x.key} value={x.key}>{t(`tr.tpl.${x.key}`)}</option>)}</select>
          </label>
          <label className="grid gap-1 text-[12px] text-ink2">{t("tr.insp.fromSop")}
            <select className={field} value={sopId} onChange={(e) => setSopId(e.target.value)} data-testid="tr-sop-pick"><option value="" />{sops.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}</select>
          </label>
          <button type="button" className="min-h-10 rounded-lg bg-accent px-4 text-[13px] font-semibold text-white disabled:opacity-50" disabled={busy === "list" || !(name.trim() || sopId)} data-testid="tr-checklist-from-template"
            onClick={() => void saveList(checklistFromTemplate(tpl, t), name.trim() || t(`tr.tpl.${tpl}`))}>{t("tr.insp.useTemplate")}</button>
          <button type="button" className="min-h-10 rounded-lg bg-accent px-4 text-[13px] font-semibold text-white disabled:opacity-50" disabled={busy === "list" || !sopId} data-testid="tr-checklist-from-sop"
            onClick={() => void run("list", fromSop)}>{t("tr.insp.useSop")}</button>
          {sops.length === 0 && <p className="text-[12px] text-mute sm:col-span-2">{t("tr.insp.noSops")}</p>}
        </div>
      ) : (
        <>
          <div className="grid gap-2 sm:grid-cols-3">
            <label className="grid gap-1 text-[12px] text-ink2">{t("tr.insp.list")}
              <select className={field} value={sel} onChange={(e) => { setSel(e.target.value); setAns({}); }} data-testid="tr-insp-list"><option value="" />{lists.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</select>
            </label>
            <label className="grid gap-1 text-[12px] text-ink2">{t("tr.f.place")} *<input className={field} value={place} onChange={(e) => setPlace(e.target.value)} /></label>
            <label className="grid gap-1 text-[12px] text-ink2">{t("tr.f.date")} *<input className={field} type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
          </div>
          {lists.length === 0 && <p className="text-[12.5px] text-mute">{t("tr.insp.noLists")}</p>}
          <ul className="grid gap-2">
            {items.map((i, n) => {
              const a = ans[i.id] ?? { result: "", note: "" };
              return (
                <li key={i.id} className="rounded-lg border border-line p-2" data-testid="tr-insp-item">
                  <div className="text-[13px] text-ink">{n + 1}. {i.text}{i.critical && <span className="ml-2"><Badge tone="err">{t("tr.insp.critical")}</Badge></span>}</div>
                  <div className="mt-1 flex flex-wrap gap-3 text-[12.5px]">
                    {(["ok", "fail", "na"] as const).map((r) => (
                      <label key={r} className="flex items-center gap-1"><input type="radio" name={`a-${i.id}`} checked={a.result === r} onChange={() => setA(i.id, { result: r })} />{t(`tr.insp.r.${r}`)}</label>
                    ))}
                  </div>
                  {a.result === "fail" && <input className={`${field} mt-1`} value={a.note} placeholder={t("tr.insp.failNote")} onChange={(e) => setA(i.id, { note: e.target.value })} />}
                </li>
              );
            })}
          </ul>
          {items.length > 0 && fails > 0 && (
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="flex items-center gap-2 text-[12.5px]"><input type="checkbox" checked={raise} onChange={(e) => setRaise(e.target.checked)} />{t("tr.insp.raise")}</label>
              {raise && <select className={field} value={owner} onChange={(e) => setOwner(e.target.value)}><option value="" />{people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}</select>}
            </div>
          )}
          <div><button type="button" className="min-h-10 rounded-lg bg-accent px-4 text-[13px] font-semibold text-white disabled:opacity-50" disabled={!ready || busy === "insp"} data-testid="tr-insp-save"
            onClick={() => void run("insp", () => tradesApi.post("/quality/inspections", inspectionBody(sel, place, date, items, ans, raise && fails > 0, owner)), done)}>{t("tr.save")}</button></div>
        </>
      )}
    </div>
  );
}
