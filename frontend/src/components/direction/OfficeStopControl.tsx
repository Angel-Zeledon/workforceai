"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { officeStopApi } from "@/lib/riskApi";
import { chainOf, mayStop, stopFor, type OfficeStopList } from "@/lib/officeStopLogic";
import { Btn } from "../ui";
import { BranchModal } from "./BranchModal";

/** Loads the stops the viewer may see; one list per screen. */
export function useOfficeStops(): [OfficeStopList | null, (l: OfficeStopList) => void] {
  const [list, setList] = useState<OfficeStopList | null>(null);
  useEffect(() => { let live = true; officeStopApi.list().then((l) => { if (live) setList(l); }).catch(() => { if (live) setList({ stops: [], all: false, manageable: [] }); }); return () => { live = false; }; }, []);
  return [list, setList];
}

/**
 * The switch of a department: stops (or resumes) every agent of it and of the departments under it, at once. A reason is
 * asked and kept in the audit log. The server decides who may; the button only shows for those who can.
 */
export function OfficeStopButton({ officeId, name, general, rows, list, onList }: {
  officeId: string; name: string; general: boolean; rows: { id: string; parent_id?: string; general?: boolean }[];
  list: OfficeStopList | null; onList: (l: OfficeStopList) => void;
}) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (!list || !mayStop(list, officeId, general)) return null;
  const hit = stopFor(list.stops, chainOf(rows, officeId));
  const own = hit?.own === true;
  if (hit && !own) return <span data-testid={`office-stopped-above-${officeId}`} className="rounded-full bg-err/10 px-2 py-0.5 text-[11px] font-semibold text-err">{t("stop.above", { name: hit.stop.name })}</span>;
  const submit = async () => {
    setBusy(true);
    try { onList(own ? await officeStopApi.resume(officeId, reason) : await officeStopApi.stop(officeId, reason, name)); setOpen(false); setReason(""); setErr(null); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return (
    <>
      <Btn data-testid={`office-stop-${officeId}`} kind={own ? "ok" : "danger"} onClick={() => setOpen(true)}>{t(own ? "stop.resume" : "stop.stop")}</Btn>
      {open && (
        <BranchModal title={t(own ? "stop.resumeTitle" : "stop.stopTitle", { name })} testid="office-stop-dialog" err={err} onClose={() => { setOpen(false); setErr(null); }}
          actions={<Btn data-testid="office-stop-confirm" kind={own ? "primary" : "danger"} disabled={busy || reason.trim().length < 3} onClick={() => void submit()}>{t(own ? "stop.resume" : "stop.stop")}</Btn>}>
          <p className="text-[13px] text-ink2">{t(own ? "stop.resumeIntro" : "stop.stopIntro")}</p>
          <label className="block text-[12.5px] text-mute">{t("stop.reason")}
            <textarea data-testid="office-stop-reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={3}
              className="mt-1 w-full rounded-[10px] border border-line bg-panel px-3 py-2 text-[13.5px] text-ink" />
          </label>
        </BranchModal>
      )}
    </>
  );
}

/** At the top of a department: says it is stopped (by whom, why) and offers the switch to who may. */
export function OfficeStopBar({ officeId, name, general, rows }: { officeId: string; name: string; general: boolean; rows: { id: string; parent_id?: string; general?: boolean }[] }) {
  const { t } = useT();
  const [list, setList] = useOfficeStops();
  if (!list) return null;
  const hit = stopFor(list.stops, chainOf(rows, officeId));
  const can = mayStop(list, officeId, general);
  if (!hit && !can) return null;
  return (
    <div data-testid="office-stop-bar" className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2 text-[13px] ${hit ? "border-err/30 bg-err/5 text-ink" : "border-line bg-panel text-ink2"}`}>
      <span>{hit ? t("stop.banner", { name: hit.stop.name, reason: hit.stop.reason }) : t("stop.hint")}{!hit && <ConceptHelp id="killDept" className="ml-1.5" />}</span>
      <OfficeStopButton officeId={officeId} name={name} general={general} rows={rows} list={list} onList={setList} />
    </div>
  );
}
