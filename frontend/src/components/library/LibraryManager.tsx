"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { errorText } from "@/lib/errors";
import { officesApi } from "@/lib/officesApi";
import { requestLibraryApi } from "@/lib/requestLibraryApi";
import { GENERAL, MAX_TEXT, MAX_TITLE, sortForManager, unused, validate, type LibItem } from "@/lib/requestLibraryLogic";
import { PageHeader } from "../nav/ui2";
import { Icon } from "../icons";
import { Loading, useAgentName } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

// Gestión de la biblioteca de pedidos (leads: their department; direction: the company and every department).
// Server: GET /request-library?manage=1 and the writes of backend/internal/api/request_library.go; the server decides
// who manages what, this screen only offers it.

const input = "w-full rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";
const primary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const ghost = "rounded-md border border-line-strong px-3 py-1.5 text-[13px] font-medium text-ink2 hover:bg-panel2";

interface Dest { id: string; name: string }

export function LibraryManager() {
  const { t } = useT();
  const [items, setItems] = useState<LibItem[] | null>(null);
  const [dests, setDests] = useState<Dest[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [filter, setFilter] = useState("");
  const [edit, setEdit] = useState<LibItem | "new" | null>(null);
  const [busy, setBusy] = useState("");
  const [fail, setFail] = useState("");

  const load = useCallback(async () => {
    setErr(null);
    try {
      const [rows, offs] = await Promise.all([requestLibraryApi.manage(), officesApi.list()]);
      setItems(rows);
      setDests(offs.offices.filter((o) => o.can_manage && o.can_enter).map((o) => ({ id: o.id, name: o.name })));
    } catch (e) { setErr(e); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const nameOf = useCallback((id: string) => dests?.find((d) => d.id === id)?.name ?? (id === GENERAL ? "General" : id), [dests]);
  const shown = useMemo(() => sortForManager((items ?? []).filter((i) => !filter || i.office_id === filter)), [items, filter]);
  const waiting = (items ?? []).filter((i) => i.status === "proposed").length;
  const idle = unused(items ?? []);

  const act = async (id: string, run: () => Promise<unknown>) => {
    setBusy(id); setFail("");
    try { await run(); await load(); } catch (e) { setFail(errorText(e, { fallbackKey: "biblio.err.save" })); }
    setBusy("");
  };

  return (
    <div data-testid="library-manager" className="h-full overflow-y-auto bg-bg">
      <PageHeader testid="library-header" title={t("biblio.title")} description={t("biblio.manage.sub")}
        actions={dests && dests.length > 0 ? (
          <button type="button" data-testid="library-create" onClick={() => setEdit("new")} className={`${primary} inline-flex min-h-9 items-center gap-1.5`}><Icon name="plus" size={14} />{t("biblio.manage.new")}</button>
        ) : undefined} />
      <div className="mx-auto max-w-4xl space-y-3 px-4 py-4 sm:px-6">
        {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "biblio.err.load" }} />}
        {!items && err == null && <Loading rows={4} />}
        {dests && dests.length === 0 && <p data-testid="library-norights" className="text-[13px] text-mute">{t("biblio.manage.noRights")}</p>}
        {items && dests && dests.length > 0 && (
          <>
            <div className="flex flex-wrap items-center gap-3">
              {dests.length > 1 && (
                <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label={t("biblio.manage.all")} data-testid="library-filter" className={`${input} !w-auto`}>
                  <option value="">{t("biblio.manage.all")}</option>
                  {dests.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
              )}
              {waiting > 0 && <span data-testid="library-waiting" className="rounded-full bg-warn/15 px-2.5 py-0.5 text-[12px] font-medium text-warn">{t("biblio.manage.waiting", { n: waiting })}</span>}
              {idle > 0 && <span className="text-[12px] text-mute">{t("biblio.manage.unused", { n: idle })}</span>}
            </div>
            {fail && <p role="alert" className="text-[12.5px] text-err">{fail}</p>}
            {shown.length === 0 && <p className="py-6 text-[13px] text-mute">{t("biblio.manage.empty")}</p>}
            <ul className="space-y-2">
              {shown.map((it) => (
                <li key={it.id} data-testid="library-row" data-status={it.status} className={`rounded-[10px] border bg-panel p-4 ${it.status === "proposed" ? "border-warn/50" : "border-line"} ${it.status === "archived" ? "opacity-70" : ""}`}>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="min-w-0 flex-1 truncate text-[14px] font-semibold text-ink">{it.title}</h2>
                    <span className="shrink-0 rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2">{nameOf(it.office_id)}</span>
                    {it.status !== "published" && <span className="shrink-0 rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent">{t(`biblio.status.${it.status}`)}</span>}
                  </div>
                  <p className="mt-1 line-clamp-3 text-[12.5px] leading-relaxed text-ink2">{it.text}</p>
                  <AgentLine id={it.agent_id} />
                  <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
                    <span data-testid="library-uses" className="text-[12px] text-mute">{it.uses > 0 ? t("biblio.uses", { n: it.uses }) : t("biblio.uses.none")}</span>
                    <span className="flex-1" />
                    {it.status === "proposed" && <button type="button" disabled={busy === it.id} onClick={() => void act(it.id, () => requestLibraryApi.publish(it.id))} data-testid="library-publish" className={primary}>{t("biblio.publish")}</button>}
                    {it.status === "archived" && <button type="button" disabled={busy === it.id} onClick={() => void act(it.id, () => requestLibraryApi.publish(it.id))} className={ghost}>{t("biblio.publish.again")}</button>}
                    {it.can_edit && it.status !== "archived" && <button type="button" onClick={() => setEdit(it)} data-testid="library-edit" className="text-[12.5px] font-medium text-accent hover:underline">{t("biblio.manage.edit")}</button>}
                    {it.can_edit && it.status !== "archived" && <button type="button" disabled={busy === it.id} onClick={() => void act(it.id, () => requestLibraryApi.archive(it.id))} data-testid="library-archive" className="text-[12.5px] font-medium text-ink2 hover:underline">{t("biblio.archive")}</button>}
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      {edit && dests && <EditDialog item={edit === "new" ? null : edit} dests={dests} initialOffice={filter} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); void load(); }} />}
    </div>
  );
}

function AgentLine({ id }: { id: string }) {
  const { t } = useT();
  const name = useAgentName()(id);
  if (!id) return null;
  return <p className="mt-1 text-[11.5px] text-mute">{t("biblio.agentHint", { name })}</p>;
}

function EditDialog({ item, dests, initialOffice, onClose, onSaved }: { item: LibItem | null; dests: Dest[]; initialOffice: string; onClose: () => void; onSaved: () => void }) {
  const { t } = useT();
  const agents = useStore((s) => s.agents);
  const order = useStore((s) => s.agentOrder);
  const agentName = useAgentName();
  const [title, setTitle] = useState(item?.title ?? "");
  const [text, setText] = useState(item?.text ?? "");
  const [agent, setAgent] = useState(item?.agent_id ?? "");
  const [office, setOffice] = useState(item?.office_id || initialOffice || dests.find((d) => d.id !== GENERAL)?.id || dests[0]?.id || "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const ids = order.length ? order : Object.keys(agents);
  const save = async () => {
    const problem = validate({ title, text });
    if (problem) { setErr(t(`biblio.problem.${problem}`)); return; }
    setBusy(true); setErr("");
    try {
      if (item) await requestLibraryApi.update(item.id, { title, text, agent_id: agent });
      else await requestLibraryApi.create({ title, text, agent_id: agent, office_id: office });
      onSaved();
    } catch (e) { setErr(errorText(e, { fallbackKey: "biblio.err.save" })); setBusy(false); }
  };
  return (
    <div role="dialog" aria-modal="true" aria-label={t(item ? "biblio.manage.edit" : "biblio.manage.new")} data-testid="library-dialog" className="fixed inset-0 z-[90] flex items-end justify-center sm:items-center sm:p-4">
      <button type="button" aria-label={t("biblio.close")} className="absolute inset-0 bg-navy/40" onClick={onClose} />
      <form onSubmit={(e) => { e.preventDefault(); void save(); }} className="relative flex max-h-[90vh] w-full max-w-lg flex-col rounded-t-[10px] border border-line bg-panel shadow-float sm:rounded-[10px]">
        <h2 className="px-4 pb-2 pt-4 text-[15px] font-semibold text-ink">{t(item ? "biblio.manage.edit" : "biblio.manage.new")}</h2>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 pb-3">
          {!item && (
            <label className="block text-[12px] font-medium text-ink2">{t("biblio.f.office")}
              <select value={office} onChange={(e) => setOffice(e.target.value)} data-testid="library-office" className={`${input} mt-1`}>
                {dests.map((d) => <option key={d.id} value={d.id}>{d.id === GENERAL ? t("biblio.f.company") : d.name}</option>)}
              </select>
            </label>
          )}
          <label className="block text-[12px] font-medium text-ink2">{t("biblio.f.title")}
            <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={MAX_TITLE} placeholder={t("biblio.f.titlePh")} data-testid="library-title" autoFocus className={`${input} mt-1`} />
          </label>
          <label className="block text-[12px] font-medium text-ink2">{t("biblio.f.text")}
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={6} maxLength={MAX_TEXT} data-testid="library-text" className={`${input} mt-1 resize-none`} />
          </label>
          <p className="text-[11.5px] text-mute">{t("biblio.f.textHint", { ex: "{{cliente}}" })}</p>
          <label className="block text-[12px] font-medium text-ink2">{t("biblio.f.agent")}
            <select value={agent} onChange={(e) => setAgent(e.target.value)} className={`${input} mt-1`}>
              <option value="">{t("biblio.f.agentAny")}</option>
              {ids.map((id) => <option key={id} value={id}>{agentName(id)}</option>)}
            </select>
          </label>
          {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
        </div>
        <div className="flex justify-end gap-2 border-t border-line px-4 py-3">
          <button type="button" onClick={onClose} className={ghost}>{t("biblio.fill.cancel")}</button>
          <button type="submit" disabled={busy} data-testid="library-save" className={primary}>{t(busy ? "biblio.saving" : "biblio.save")}</button>
        </div>
      </form>
    </div>
  );
}
