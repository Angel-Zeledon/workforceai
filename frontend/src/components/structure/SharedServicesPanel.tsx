"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { structureApi } from "@/lib/structureApi";
import { xreqApi } from "@/lib/xreqApi";
import type { XreqItem } from "@/lib/xreqLogic";
import { markableOffices, myStatusWith, requesterTotals, type SharedRequester, type SharedService } from "@/lib/structureLogic";
import { ErrorNote } from "../ui/ErrorNote";
import { Btn, Empty, Loading } from "../ui";
import { field, Labeled } from "./parts";

/**
 * «Servicios compartidos»: the departments that serve the whole company (Legal, Compras, TI…). Any department sends
 * a request to them and follows the state of its own; the people of the service see how much each department asks,
 * without money or content. The leader or the direction marks a department as a service. The server decides all of it.
 */
export function SharedServicesPanel({ onAsk }: { onAsk: (office: string) => void }) {
  const { t } = useT();
  const [services, setServices] = useState<SharedService[] | null>(null);
  const [items, setItems] = useState<XreqItem[]>([]);
  const [offices, setOffices] = useState<OfficeView[]>([]);
  const [err, setErr] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      setServices(await structureApi.services());
      setErr(null);
    } catch (e) { setErr(e); setServices((x) => x ?? []); }
    xreqApi.list().then(setItems).catch(() => undefined);
  }, []);
  useEffect(() => { void load(); officesApi.list().then((r) => setOffices(r.offices)).catch(() => undefined); }, [load]);

  const managed = useMemo(() => new Set(offices.filter((o) => o.can_manage).map((o) => o.id)), [offices]);
  const markable = useMemo(() => markableOffices(offices, services ?? []), [offices, services]);

  return (
    <div data-testid="shared-services" className="space-y-3">
      <p className="text-[12.5px] text-mute">{t("shared.body")}</p>
      <ErrorNote err={err} onRetry={() => void load()} />
      {services === null && <Loading />}
      {services !== null && services.length === 0 && <Empty>{t("shared.empty")}</Empty>}
      <ul className="space-y-2">
        {(services ?? []).map((s) => (
          <ServiceCard key={s.office_id} s={s} items={items} canManage={managed.has(s.office_id)} onAsk={onAsk} onChanged={load} />
        ))}
      </ul>
      {markable.length > 0 && <MarkForm offices={markable} onDone={load} />}
    </div>
  );
}

function ServiceCard({ s, items, canManage, onAsk, onChanged }: { s: SharedService; items: XreqItem[]; canManage: boolean; onAsk: (office: string) => void; onChanged: () => void }) {
  const { t } = useT();
  const mine = myStatusWith(items, s.office_id);
  const [rows, setRows] = useState<SharedRequester[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!canManage) return;
    structureApi.requesters(s.office_id).then(setRows).catch((e) => { setRows([]); if (!isNotFound(e)) setErr(e); });
  }, [canManage, s.office_id]);
  const unmark = async () => {
    if (!window.confirm(t("shared.unmarkConfirm", { name: s.office_name }))) return;
    setBusy(true); setErr(null);
    try { await structureApi.disableService(s.office_id); onChanged(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  const tot = requesterTotals(rows ?? []);
  return (
    <li data-testid={`service-${s.office_id}`} className="rounded-[10px] border border-line bg-panel p-3">
      <div className="flex flex-wrap items-center gap-2">
        <b className="text-[14px] text-ink">{s.office_name}</b>
        <span className="rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-semibold text-accent">{t("shared.badge")}</span>
        <span className="ml-auto flex gap-2">
          <Btn kind="primary" data-testid={`service-ask-${s.office_id}`} onClick={() => onAsk(s.office_id)}>{t("shared.ask")}</Btn>
          {canManage && <Btn kind="danger" disabled={busy} data-testid={`service-unmark-${s.office_id}`} onClick={() => void unmark()}>{t("shared.unmark")}</Btn>}
        </span>
      </div>
      {s.description && <p className="mt-1 whitespace-pre-wrap break-words text-[12.5px] text-ink2 [overflow-wrap:anywhere]">{s.description}</p>}
      {mine.total > 0 && (
        <p data-testid={`service-mine-${s.office_id}`} className="mt-2 text-[12px] text-ink2">
          <b className="text-ink">{t("shared.mine")}</b> {t("shared.mineCounts", { open: mine.open, delivered: mine.delivered, rejected: mine.rejected })}
        </p>
      )}
      {canManage && rows && rows.length > 0 && (
        <div className="mt-2 border-t border-line pt-2" data-testid={`service-requesters-${s.office_id}`}>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("shared.requesters")}</p>
          <p className="text-[11.5px] text-mute">{t("shared.requestersHint")}</p>
          <table className="mt-1 w-full text-[12.5px]">
            <thead><tr className="text-left text-[11px] text-mute"><th className="py-1 font-medium">{t("shared.col.office")}</th><th className="py-1 text-right font-medium">{t("shared.col.total")}</th><th className="py-1 text-right font-medium">{t("shared.col.open")}</th><th className="py-1 text-right font-medium">{t("shared.col.delivered")}</th></tr></thead>
            <tbody>
              {rows.map((r) => <tr key={r.office_id} className="border-t border-line/60"><td className="py-1 text-ink">{r.office_name}</td><td className="py-1 text-right">{r.total}</td><td className="py-1 text-right">{r.open}</td><td className="py-1 text-right">{r.delivered}</td></tr>)}
              <tr className="border-t border-line font-semibold"><td className="py-1">{t("shared.col.all")}</td><td className="py-1 text-right">{tot.total}</td><td className="py-1 text-right">{tot.open}</td><td className="py-1 text-right">{tot.delivered}</td></tr>
            </tbody>
          </table>
        </div>
      )}
      {canManage && rows && rows.length === 0 && <p className="mt-2 text-[12px] text-mute">{t("shared.noRequesters")}</p>}
      <ErrorNote err={err} className="mt-2" />
    </li>
  );
}

/** A 404 on the requesters means «you are not of the service»: nothing to show, not an error. */
function isNotFound(e: unknown): boolean { return !!e && typeof e === "object" && (e as { status?: number }).status === 404; }

function MarkForm({ offices, onDone }: { offices: OfficeView[]; onDone: () => void }) {
  const { t } = useT();
  const [office, setOffice] = useState("");
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const save = async () => {
    setBusy(true); setErr(null);
    try { await structureApi.enableService(office, desc.trim()); setOffice(""); setDesc(""); onDone(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  return (
    <div data-testid="shared-mark" className="rounded-[10px] border border-line bg-panel2 p-3">
      <h3 className="text-[13px] font-semibold text-ink">{t("shared.mark.title")} <ConceptHelp id="sharedServices" className="ml-1.5" /></h3>
      <p className="mt-0.5 text-[12px] text-mute">{t("shared.mark.body")}</p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <Labeled label={t("shared.mark.office")}>
          <select data-testid="shared-mark-office" value={office} onChange={(e) => setOffice(e.target.value)} className={field}>
            <option value="">{t("shared.mark.pick")}</option>
            {offices.map((o) => <option key={o.id} value={o.id}>{o.path || o.name}</option>)}
          </select>
        </Labeled>
        <Labeled label={t("shared.mark.desc")}>
          <textarea data-testid="shared-mark-desc" rows={2} maxLength={600} value={desc} onChange={(e) => setDesc(e.target.value)} className={field} placeholder={t("shared.mark.descHint")} />
        </Labeled>
      </div>
      <div className="mt-2"><Btn kind="primary" disabled={!office || busy} data-testid="shared-mark-save" onClick={() => void save()}>{t("shared.mark.save")}</Btn></div>
      <ErrorNote err={err} className="mt-2" />
    </div>
  );
}
