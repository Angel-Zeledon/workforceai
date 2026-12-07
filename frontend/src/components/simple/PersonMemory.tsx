"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { errorText } from "@/lib/errors";
import { personMemoryApi } from "@/lib/personMemoryApi";
import { MEMORY_MAX, memoryIssue, savedBy, stripLeadIn, type PersonMemory as Mem, type PersonNote } from "@/lib/personMemoryLogic";
import { Modal } from "../templates/Modal";

const btn = "rounded-md border border-line-strong px-2.5 py-1.5 text-[12.5px] font-medium text-ink2 hover:bg-panel2 disabled:opacity-60";
const btnPrimary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const field = "w-full resize-none rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";

/** «Lo que recuerda tu agente»: what the agents keep about the person (read, correct, delete, add, switch off), and, apart
 *  and read-only, what their department and the company know. Only the person's own: the server decides, this presents. */
export function PersonMemory({ agentId, onClose }: { agentId: string; onClose: () => void }) {
  const { t } = useT();
  const [mem, setMem] = useState<Mem | null>(null);
  const [text, setText] = useState("");
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    personMemoryApi.get().then(setMem).catch((e) => setError(errorText(e, { fallbackKey: "pmem.loadError" })));
  }, []);
  useEffect(load, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); load(); return true; } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      setError(status === 400 ? t("pmem.unsafe") : status === 409 ? t("pmem.refusedOff") : errorText(e, { fallbackKey: "pmem.saveError" }));
      return false;
    } finally { setBusy(false); }
  };

  const clean = stripLeadIn(text);
  const issue = memoryIssue(clean);
  const off = mem ? !mem.enabled : false;
  const canWrite = mem?.can_write ?? false;

  const saved = (n: PersonNote) => {
    const who = savedBy(n);
    return who ? t("pmem.savedBy", { name: who, date: fmtDateTime(n.created_at) }) : t("pmem.savedByYou", { date: fmtDateTime(n.created_at) });
  };

  return (
    <Modal title={t("pmem.title")} onClose={onClose} testid="pmem">
      <div className="grid gap-4">
        <p className="text-[12.5px] leading-relaxed text-mute">{t("pmem.intro")}</p>

        {mem && (
          <label className="flex items-start gap-3 rounded-[10px] border border-line px-3 py-2.5">
            <input type="checkbox" role="switch" checked={mem.enabled} disabled={busy || !canWrite} data-testid="pmem-switch" className="mt-0.5 h-4 w-4 accent-[#0A66C2]"
              onChange={(e) => void act(() => personMemoryApi.setEnabled(e.target.checked))} />
            <span className="min-w-0">
              <span className="block text-[13px] font-medium text-ink">{t("pmem.switch")}</span>
              <span className="block text-[12px] leading-relaxed text-mute">{t(off ? "pmem.switch.off" : "pmem.switch.on")}</span>
            </span>
          </label>
        )}

        {error && <div role="alert" data-testid="pmem-error" className="rounded-md border border-err/30 px-3 py-2 text-[12.5px] text-err">{error}</div>}
        {!mem && !error && <p className="text-[12.5px] text-mute">{t("pmem.loading")}</p>}

        {mem && canWrite && (
          <div className="grid gap-2">
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={MEMORY_MAX + 50} disabled={off} data-testid="pmem-text"
              placeholder={t("pmem.placeholder")} aria-label={t("pmem.placeholder")} className={field} />
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11.5px] text-mute">{issue === "long" ? t("pmem.long") : ""}</span>
              <button type="button" disabled={!!issue || busy || off} data-testid="pmem-add" className={btnPrimary}
                onClick={() => void act(async () => { await personMemoryApi.add(clean, agentId); setText(""); })}>{t("pmem.add")}</button>
            </div>
          </div>
        )}

        {mem && (
          <section aria-label={t("pmem.mine")}>
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-mute">{t("pmem.mine")}</h3>
              {mem.notes.length > 0 && !confirmAll && (
                <button type="button" disabled={busy} data-testid="pmem-clear" onClick={() => setConfirmAll(true)} className="text-[12px] font-medium text-err hover:underline">{t("pmem.clear")}</button>
              )}
            </div>
            {confirmAll && (
              <div role="alertdialog" aria-label={t("pmem.clear.ask")} data-testid="pmem-clear-ask" className="mt-2 rounded-[10px] border border-err/30 px-3 py-2.5">
                <p className="text-[12.5px] text-ink">{t("pmem.clear.ask")}</p>
                <div className="mt-2 flex justify-end gap-2">
                  <button type="button" className={btn} onClick={() => setConfirmAll(false)}>{t("pmem.cancel")}</button>
                  <button type="button" disabled={busy} data-testid="pmem-clear-yes" className="rounded-md bg-err px-3 py-1.5 text-[12.5px] font-semibold text-white disabled:opacity-60"
                    onClick={() => void act(async () => { await personMemoryApi.clear(); setConfirmAll(false); })}>{t("pmem.clear.yes")}</button>
                </div>
              </div>
            )}
            {mem.notes.length === 0 && <p data-testid="pmem-empty" className="mt-2 text-[12.5px] text-mute">{t("pmem.empty")}</p>}
            <ul className="mt-2 grid gap-2">
              {mem.notes.map((n) => (
                <li key={n.id} data-testid="pmem-note" className="rounded-[10px] border border-line px-3 py-2.5">
                  {editing?.id === n.id ? (
                    <div className="grid gap-2">
                      <textarea value={editing.text} onChange={(e) => setEditing({ id: n.id, text: e.target.value })} rows={3} maxLength={MEMORY_MAX + 50}
                        aria-label={t("pmem.edit")} data-testid="pmem-edit-text" className={field} />
                      <div className="flex justify-end gap-2">
                        <button type="button" className={btn} onClick={() => setEditing(null)}>{t("pmem.cancel")}</button>
                        <button type="button" disabled={!!memoryIssue(editing.text) || busy} data-testid="pmem-edit-save" className={btnPrimary}
                          onClick={() => void act(async () => { await personMemoryApi.edit(n.id, editing.text.trim()); setEditing(null); })}>{t("pmem.save")}</button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <p className="whitespace-pre-wrap break-words text-[13px] leading-relaxed text-ink">{n.text}</p>
                      <p className="mt-1 text-[11.5px] text-mute">{saved(n)}{n.edited_at ? ` · ${t("pmem.edited")}` : ""}</p>
                      {canWrite && (
                        <div className="mt-1.5 flex gap-3 text-[12px] font-medium">
                          <button type="button" disabled={busy} data-testid="pmem-edit" className="text-accent hover:underline" onClick={() => setEditing({ id: n.id, text: n.text })}>{t("pmem.edit")}</button>
                          <button type="button" disabled={busy} data-testid="pmem-delete" className="text-err hover:underline" onClick={() => void act(() => personMemoryApi.remove(n.id))}>{t("pmem.delete")}</button>
                        </div>
                      )}
                    </>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        {mem && mem.shared.length > 0 && (
          <section aria-label={t("pmem.shared")} data-testid="pmem-shared" className="border-t border-line pt-3">
            <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-mute">{t("pmem.shared")}</h3>
            <p className="mt-1 text-[12px] text-mute">{t("pmem.shared.hint")}</p>
            {mem.shared.map((s) => (
              <div key={`${s.scope}-${s.office_id ?? ""}`} className="mt-2">
                <h4 className="text-[12.5px] font-semibold text-ink">{s.scope === "company" ? t("pmem.shared.company") : s.office_name}</h4>
                <ul className="mt-1 grid gap-1.5">
                  {s.notes.map((n) => (
                    <li key={n.id} className="rounded-[10px] bg-panel2 px-3 py-2 text-[12.5px] leading-relaxed text-ink2">{n.text}</li>
                  ))}
                </ul>
              </div>
            ))}
          </section>
        )}
      </div>
    </Modal>
  );
}
