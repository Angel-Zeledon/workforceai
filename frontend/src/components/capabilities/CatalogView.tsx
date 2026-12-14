"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useCan } from "@/lib/session";
import { errorText } from "@/lib/errors";
import { capabilitiesApi } from "@/lib/capabilitiesApi";
import { filterEntries, needsApproval, worstRisk, type CapEntry, type CapTool } from "@/lib/capabilitiesLogic";
import { toolLabel } from "@/lib/toolLabel";
import { ConceptHelp } from "../concepts/ConceptHelp";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

const KINDS = ["erp", "crm", "itsm", "support", "hris", "esign", "procurement", "documents", "generic"] as const;

/** «Catálogo de habilidades y conexiones»: curated profiles of systems a company can add in one click. Adding one only
 * registers the company's own endpoint: an administrator approves it, a person connects it with their own credentials,
 * and every tool that changes something still needs a person's approval. */
export function CatalogView() {
  const { t, locale } = useT();
  const canAdd = useCan("connections:manage");
  const [entries, setEntries] = useState<CapEntry[] | null>(null);
  const [professions, setProfessions] = useState<string[]>([]);
  const [q, setQ] = useState("");
  const [profession, setProfession] = useState("");
  const [kind, setKind] = useState("");
  const [err, setErr] = useState("");
  const [adding, setAdding] = useState<CapEntry | null>(null);

  useEffect(() => {
    let live = true;
    capabilitiesApi.catalog("", "", "", locale).then((r) => { if (live) { setEntries(r.entries); setProfessions(r.professions); } }).catch((e) => setErr(errorText(e)));
    return () => { live = false; };
  }, [locale]);
  const shown = useMemo(() => filterEntries(entries ?? [], q, profession, kind), [entries, q, profession, kind]);

  return (
    <div className="grid gap-4 p-4" data-testid="capability-catalog">
      <header>
        <h1 className="text-[18px] font-semibold text-ink">{t("capcat.title")}<ConceptHelp id="kit" className="ml-1.5" /></h1>
        <p className="mt-1 max-w-2xl text-[12.5px] text-mute">{t("capcat.help")}</p>
      </header>
      <div className="flex flex-wrap gap-2">
        <input className={inputCls} placeholder={t("capcat.search")} aria-label={t("capcat.search")} value={q} onChange={(e) => setQ(e.target.value)} data-testid="catalog-search" />
        <select className={inputCls} aria-label={t("capcat.filter.profession")} value={profession} onChange={(e) => setProfession(e.target.value)}>
          <option value="">{t("capcat.filter.allProfessions")}</option>
          {professions.map((p) => <option key={p} value={p}>{t(`cap.profession.${p}`)}</option>)}
        </select>
        <select className={inputCls} aria-label={t("capcat.filter.kind")} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">{t("capcat.filter.allKinds")}</option>
          {KINDS.map((k) => <option key={k} value={k}>{t(`cap.entryKind.${k}`)}</option>)}
        </select>
      </div>
      {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
      {entries === null ? <div className="text-xs text-mute">{t("cap.loading")}</div> : shown.length === 0 ? <p className="text-[13px] text-mute">{t("capcat.none")}</p> : (
        <ul className="grid gap-3 md:grid-cols-2">
          {shown.map((e) => (
            <li key={e.id} data-testid={`catalog-${e.id}`} className="rounded-[10px] border border-line bg-white p-3">
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <div className="text-[14px] font-semibold text-ink">{e.name}</div>
                  <div className="text-[11px] text-mute">{e.vendor} · {t(`cap.entryKind.${e.kind}`)}</div>
                </div>
                {e.tools.length > 0 && <span className="shrink-0 rounded border border-line px-1.5 py-0.5 text-[10px] text-ink2">{needsApproval(worstRisk(e.tools)) ? t("capcat.approvalNeeded") : t("capcat.readOnly")}</span>}
              </div>
              <p className="mt-1.5 text-[12.5px] text-ink2">{e.what}</p>
              <p className="mt-1 text-[11.5px] text-mute"><strong className="font-semibold">{t("capcat.data")}</strong> {e.data}</p>
              {e.tools.length > 0 && <ToolChips tools={e.tools} showIds={canAdd} />}
              <p className="mt-1.5 text-[11px] text-mute">{t("capcat.for", { list: e.professions.map((p) => t(`cap.profession.${p}`)).join(", ") })}</p>
              <div className="mt-2">
                {e.addable
                  ? <button type="button" disabled={!canAdd} className={btnPrimary} onClick={() => setAdding(e)} data-testid={`catalog-add-${e.id}`}>{t("capcat.add")}</button>
                  : <span className="text-[11px] text-mute">{t("capcat.ownScreen")}</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {adding && <AddDialog entry={adding} onClose={() => setAdding(null)} />}
    </div>
  );
}

const RISKS: CapTool["risk"][] = ["READ", "DRAFT", "WRITE", "DESTRUCTIVE"];
const SHOWN = 6;

/** What the system can do, in words and grouped by how much it can change; at most a few at first, the rest under «Ver todas».
 * The raw ids of the tools are only for IT, inside «Detalles técnicos». */
function ToolChips({ tools, showIds }: { tools: CapTool[]; showIds: boolean }) {
  const { t, locale } = useT();
  const [all, setAll] = useState(false);
  const ordered = RISKS.flatMap((r) => tools.filter((x) => x.risk === r));
  const visible = all ? ordered : ordered.slice(0, SHOWN);
  return (
    <div className="mt-1.5 grid gap-1.5" data-testid="catalog-tools">
      {RISKS.map((r) => {
        const list = visible.filter((x) => x.risk === r);
        if (list.length === 0) return null;
        return (
          <div key={r}>
            <div className="text-[10.5px] font-semibold text-mute">{t(`capcat.riskGroup.${r}`)}</div>
            <ul className="mt-0.5 flex flex-wrap gap-1">
              {list.map((tl) => <li key={tl.name} className="rounded bg-panel2 px-1.5 py-0.5 text-[10.5px] text-ink2" title={tl.about}>{toolLabel(tl.name, locale)}</li>)}
            </ul>
          </div>
        );
      })}
      {ordered.length > SHOWN && <button type="button" onClick={() => setAll(!all)} className="w-fit text-[11px] font-medium text-accent hover:underline">{all ? t("capcat.seeLess") : t("capcat.seeAll", { n: ordered.length })}</button>}
      {showIds && (
        <details className="text-[10.5px] text-mute">
          <summary className="cursor-pointer">{t("capcat.techDetails")}</summary>
          <p className="mt-1 break-words font-mono">{tools.map((x) => x.name).join(", ")}</p>
        </details>
      )}
    </div>
  );
}

function AddDialog({ entry, onClose }: { entry: CapEntry; onClose: () => void }) {
  const { t } = useT();
  const [label, setLabel] = useState(entry.name);
  const [url, setUrl] = useState("");
  const [secret, setSecret] = useState("");
  const [err, setErr] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true); setErr("");
    try { await capabilitiesApi.add(entry.id, { label, base_url: url, office_id: "", secret: secret || undefined }); setDone(true); setSecret(""); }
    catch (e) { setErr(errorText(e)); }
    finally { setBusy(false); }
  };
  return (
    <div role="dialog" aria-modal="true" aria-label={t("capcat.add")} className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4">
      <div className="grid w-full max-w-md gap-3 rounded-[10px] bg-white p-4 shadow-xl">
        <h2 className="text-[15px] font-semibold text-ink">{t("capcat.add.title", { name: entry.name })}</h2>
        {done ? <p className="text-[13px] text-ink2" data-testid="catalog-added">{t("capcat.add.done")}</p> : <>
          <p className="text-[12px] text-mute">{t("capcat.add.help")}</p>
          <label className="grid gap-1 text-[12px] font-medium">{t("capcat.add.label")}<input className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} /></label>
          <label className="grid gap-1 text-[12px] font-medium">{t("capcat.add.url")}<input className={inputCls} value={url} placeholder="https://" onChange={(e) => setUrl(e.target.value)} /></label>
          <label className="grid gap-1 text-[12px] font-medium">{t("capcat.add.secret")}<input className={inputCls} type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
          {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
        </>}
        <div className="flex justify-end gap-2">
          <button type="button" className={btnGhost} onClick={onClose}>{done ? t("capcat.add.close") : t("capcat.add.cancel")}</button>
          {!done && <button type="button" className={btnPrimary} disabled={busy || !label.trim() || !url.trim()} onClick={submit}>{t("capcat.add")}</button>}
        </div>
      </div>
    </div>
  );
}
