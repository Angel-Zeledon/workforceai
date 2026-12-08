"use client";
import { useEffect, useId, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { MOCK } from "@/lib/config";
import { useStore } from "@/lib/store";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { positionsApi } from "@/lib/positions";
import type { Position } from "@/lib/positionsLogic";
import { reorgApi } from "@/lib/reorgApi";
import { EMPTY_MOVE, destinations, freePlaces, moveReady, reorgErrorKey, type MoveForm, type MovePlan } from "@/lib/reorgLogic";
import { ErrorNote } from "../ui/ErrorNote";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

/** A refusal of the server: its own sentence when it is one we know, the generic note otherwise. */
export function ReorgError({ err, className = "" }: { err: unknown; className?: string }) {
  const { t } = useT();
  if (err == null) return null;
  const key = reorgErrorKey(err);
  if (key) return <div role="alert" data-testid="reorg-error" className={`rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-xs text-ink2 ${className}`}>{t(key)}</div>;
  return <ErrorNote err={err} className={className} />;
}

function Block({ title, children, testid }: { title: string; children: React.ReactNode; testid?: string }) {
  return (
    <section className="grid gap-1 border-t border-line pt-3" data-testid={testid}>
      <h3 className="text-[13px] font-semibold text-ink">{title}</h3>
      {children}
    </section>
  );
}

/** The wizard: where it goes, what goes with the agent, what stays, its new place and who answers for it. */
function MoveDialog({ id, name, officeId, onClose, onDone }: { id: string; name: string; officeId: string; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const uid = useId();
  const [offices, setOffices] = useState<OfficeView[] | null>(null);
  const [positions, setPositions] = useState<Position[]>([]);
  const [form, setForm] = useState<MoveForm>(EMPTY_MOVE);
  const [plan, setPlan] = useState<MovePlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);

  useEffect(() => { officesApi.list().then((r) => setOffices(r.offices)).catch(setErr); }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [busy, onClose]);

  const options = useMemo(() => destinations(offices ?? [], officeId), [offices, officeId]);
  const dest = options.find((o) => o.id === form.to);
  const set = <K extends keyof MoveForm>(k: K, v: MoveForm[K]) => setForm((f) => ({ ...f, [k]: v }));

  // the positions of the destination (General has none)
  useEffect(() => {
    setPositions([]);
    if (!form.to || dest?.general) return;
    let live = true;
    positionsApi.list(form.to).then((v) => live && setPositions(v.positions)).catch(() => live && setPositions([]));
    return () => { live = false; };
  }, [form.to, dest?.general]);

  // the summary is asked from the server every time a decision changes: it says what would happen, nothing is written
  useEffect(() => {
    setPlan(null);
    if (!form.to) return;
    let live = true;
    setErr(null);
    reorgApi.movePreview(id, form).then((p) => live && setPlan(p)).catch((e) => live && setErr(e));
    return () => { live = false; };
  }, [id, form]);

  const go = async () => {
    setBusy(true); setErr(null);
    try { await reorgApi.move(id, form); await useStore.getState().loadAll().catch(() => {}); onDone(); }
    catch (e) { setErr(e); setBusy(false); }
  };
  const from = plan?.from.name ?? "";
  const people = dest?.members ?? [];

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div role="dialog" aria-modal="true" aria-labelledby={`${uid}-h`} data-testid="move-dialog" className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-t-[10px] border border-line bg-white p-4 shadow-xl sm:rounded-[10px]">
        <h2 id={`${uid}-h`} className="text-[15px] font-semibold text-ink">{t("reorg.move.title", { name })}</h2>
        <p className="mt-1 text-[12.5px] text-ink2">{t("reorg.move.intro")}</p>
        <div className="mt-3 grid gap-3">
          <label className="grid gap-1 text-[12px] font-semibold text-ink">
            {t("reorg.move.to")}
            <select value={form.to} onChange={(e) => setForm({ ...EMPTY_MOVE, to: e.target.value })} className={inputCls} data-testid="move-to" disabled={!offices}>
              <option value="">{t("reorg.move.pick")}</option>
              {options.map((o) => <option key={o.id} value={o.id}>{o.general ? t("offices.general") : o.name}</option>)}
            </select>
          </label>
          {offices && options.length === 0 && <p className="text-[12px] text-amber-700">{t("reorg.move.noDest")}</p>}
          {form.to && !plan && err == null && <p className="text-[13px] text-mute">{t("reorg.move.loading")}</p>}
          {plan && (
            <>
              <Block title={t("reorg.move.goes")} testid="move-goes"><p className="text-[13px] text-ink2">{t("reorg.move.goesConfig")}</p></Block>
              <Block title={t("reorg.move.stays", { office: from })} testid="move-stays">
                <p className="text-[13px] text-ink2">{t("reorg.move.staysMemory", { office: from })}</p>
                <p className="text-[13px] text-ink2">{t("reorg.move.staysFiles", { office: from, to: plan.to.name })}</p>
              </Block>
              <Block title={t("reorg.move.position")} testid="move-position">
                <p className="text-[13px] text-ink2">{plan.freed_position ? t("reorg.move.freed", { name: plan.freed_position.name, office: from }) : t("reorg.move.noPosition", { office: from })}</p>
                {!dest?.general && (
                  <label className="grid gap-1 text-[12px] text-mute">
                    {t("reorg.move.newPosition", { to: plan.to.name })}
                    <select value={form.positionId} onChange={(e) => set("positionId", e.target.value)} className={inputCls} data-testid="move-new-position">
                      <option value="">{t("reorg.move.noNewPosition")}</option>
                      {positions.map((p) => {
                        const free = freePlaces(p, id);
                        return <option key={p.id} value={p.id} disabled={free === 0}>{free === 0 ? t("reorg.move.full", { name: p.name }) : free === null ? p.name : `${p.name} · ${t("reorg.move.places", { n: free })}`}</option>;
                      })}
                    </select>
                  </label>
                )}
              </Block>
              <Block title={t("reorg.move.resp")} testid="move-resp">
                <p className="text-[13px] text-ink2">{t("reorg.move.respNow", { from: plan.responsible_from.name || t("reorg.move.nobody"), to: plan.responsible_to.name || t("reorg.move.nobody") })}</p>
                {people.length > 0 && (
                  <label className="grid gap-1 text-[12px] text-mute">
                    {t("reorg.move.respPick")}
                    <select value={form.responsibleId} onChange={(e) => set("responsibleId", e.target.value)} className={inputCls} data-testid="move-responsible">
                      <option value="">{t("reorg.move.respDefault", { to: plan.to.name })}</option>
                      {people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}
                    </select>
                  </label>
                )}
              </Block>
              <Block title={t("reorg.move.pending", { office: from })} testid="move-pending">
                {plan.pending_tasks === 0 ? <p className="text-[13px] text-ink2">{t("reorg.move.noPending")}</p> : (
                  <>
                    <p className="text-[13px] text-ink2">{t("reorg.move.pendingN", { n: plan.pending_tasks, office: from })}</p>
                    {(["cancel", "finish"] as const).map((c) => (
                      <label key={c} className="flex items-start gap-2 text-[13px] text-ink2">
                        <input type="radio" name={`${uid}-pending`} checked={form.pending === c} onChange={() => set("pending", c)} className="mt-1" data-testid={`move-pending-${c}`} />
                        <span>{t(`reorg.move.pending.${c}`)}</span>
                      </label>
                    ))}
                    {form.pending === "finish" && <p className="text-[12px] text-amber-700">{t("reorg.move.pendingWait")}</p>}
                  </>
                )}
              </Block>
            </>
          )}
        </div>
        <ReorgError err={err} className="mt-3" />
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className={btnGhost} data-testid="move-cancel">{t("reorg.cancel")}</button>
          <button type="button" onClick={() => void go()} disabled={busy || !moveReady(form, plan)} className={btnPrimary} data-testid="move-confirm">{t("reorg.move.confirm")}</button>
        </div>
      </div>
    </div>
  );
}

/** «Cambiar de departamento» of an agent: a small button that opens the wizard. The server decides who may. */
export function MoveAgentButton({ id, name, officeId, onDone }: { id: string; name: string; officeId: string; onDone: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  if (MOCK) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} data-testid={`agent-dir-move-${id}`} className="min-h-9 content-center text-ink2 hover:text-accent hover:underline sm:min-h-0">{t("reorg.move.action")}</button>
      {open && <MoveDialog id={id} name={name} officeId={officeId} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onDone(); }} />}
    </>
  );
}
