"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { xreqApi } from "@/lib/xreqApi";
import {
  askableOffices, fieldsText, isOpen, mineOf, missingRequired, parseFields, parsePaths, queueOf, statusKey,
  type XreqDirectoryEntry, type XreqItem, type XreqType,
} from "@/lib/xreqLogic";
import { PageHeader } from "../nav/ui2";
import { ErrorNote } from "../ui/ErrorNote";
import { reasonText } from "@/lib/errors";
import { Btn, Empty, Loading, timeAgo } from "../ui";
import { SharedServicesPanel } from "../structure/SharedServicesPanel";

type Tab = "mine" | "queue" | "types" | "shared";
const field = "w-full rounded-lg border border-line-strong bg-panel px-3 py-2 text-[13px] text-ink";

/**
 * "Pedidos entre departamentos": what my department asked of others (with its state), what other departments asked of
 * the ones I look after (the leader accepts or rejects), and what each department publishes ("Lo que puedes pedirnos").
 * The server decides who sees and answers each thing; this only presents it.
 */
export function XreqView() {
  const { t } = useT();
  const focus = useSearchParams()?.get("request") ?? "";
  const [items, setItems] = useState<XreqItem[] | null>(null);
  const [offices, setOffices] = useState<OfficeView[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [tab, setTab] = useState<Tab>("mine");
  const [asking, setAsking] = useState(false);
  const [askTo, setAskTo] = useState(""); // a shared service chosen on «Servicios compartidos»: the dialog opens already pointing at it

  const load = useCallback(async () => {
    try {
      setItems(await xreqApi.list());
      setErr(null);
    } catch (e) { setErr(e); setItems((x) => x ?? []); }
  }, []);
  useEffect(() => { void load(); officesApi.list().then((r) => setOffices(r.offices)).catch(() => undefined); }, [load]);
  useEffect(() => { // the page follows the work: a delivered result shows up without reloading
    const id = setInterval(() => void load(), 15000);
    return () => clearInterval(id);
  }, [load]);

  const mine = useMemo(() => mineOf(items ?? []), [items]);
  const queue = useMemo(() => queueOf(items ?? []), [items]);
  const managed = useMemo(() => offices.filter((o) => o.can_manage), [offices]);
  useEffect(() => {
    if (!focus || !items) return;
    const it = items.find((i) => i.id === focus);
    if (it) setTab(it.as_receiver ? "queue" : "mine");
  }, [focus, items]);

  const tabs: { id: Tab; label: string; n?: number }[] = [
    { id: "mine", label: t("xreq.tab.mine"), n: mine.filter((i) => isOpen(i.status)).length },
    ...(queue.length > 0 || managed.length > 0 ? [{ id: "queue" as Tab, label: t("xreq.tab.queue"), n: queue.filter((i) => i.can_decide).length }] : []),
    ...(managed.length > 0 ? [{ id: "types" as Tab, label: t("xreq.tab.types") }] : []),
    { id: "shared" as Tab, label: t("shared.tab") },
  ];

  return (
    <div data-testid="xreq-page" className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <PageHeader title={t("xreq.title")} description={t("xreq.desc")}
        actions={<Btn kind="primary" data-testid="xreq-ask" onClick={() => setAsking(true)}>{t("xreq.ask")}</Btn>} />
      <div className="mx-auto w-full max-w-3xl px-4 py-4 sm:px-6">
        <ErrorNote err={err} onRetry={() => void load()} className="mb-3" />
        <div role="tablist" className="mb-3 flex flex-wrap gap-1.5">
          {tabs.map((x) => (
            <button key={x.id} role="tab" aria-selected={tab === x.id} data-testid={`xreq-tab-${x.id}`} onClick={() => setTab(x.id)}
              className={`min-h-10 rounded-full border px-3 text-[12.5px] font-medium sm:min-h-8 ${tab === x.id ? "border-accent bg-accent/10 text-accent" : "border-line-strong bg-panel text-ink2 hover:bg-panel2"}`}>
              {x.label}{x.n ? ` (${x.n})` : ""}
            </button>
          ))}
        </div>
        {items === null && <Loading />}
        {items !== null && tab === "mine" && (mine.length === 0 ? <Empty>{t("xreq.empty.mine")}</Empty>
          : <ul className="space-y-2">{mine.map((i) => <Row key={i.id} it={i} focus={focus === i.id} onChanged={load} />)}</ul>)}
        {items !== null && tab === "queue" && (queue.length === 0 ? <Empty>{t("xreq.empty.queue")}</Empty>
          : <ul className="space-y-2">{queue.map((i) => <Row key={i.id} it={i} focus={focus === i.id} onChanged={load} />)}</ul>)}
        {tab === "types" && <TypesManager offices={managed} />}
        {tab === "shared" && <SharedServicesPanel onAsk={(o) => { setAskTo(o); setAsking(true); }} />}
      </div>
      {asking && <AskDialog offices={offices} presetTo={askTo} onClose={() => { setAsking(false); setAskTo(""); }} onSent={() => { setAsking(false); setTab("mine"); void load(); }} />}
    </div>
  );
}

function Row({ it, focus, onChanged }: { it: XreqItem; focus: boolean; onChanged: () => void }) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState(focus);
  const run = async (f: () => Promise<unknown>) => {
    setBusy(true); setErr(null);
    try { await f(); setRejecting(false); onChanged(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  const who = it.as_receiver && !it.as_requester ? t("xreq.from", { who: it.requested_by_name || "—", office: it.from_office_name }) : t("xreq.to", { office: it.to_office_name });
  return (
    <li data-testid={`xreq-item-${it.id}`} className={`rounded-[10px] border bg-panel p-3 ${focus ? "border-accent" : "border-line"}`}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px]">
        <span data-testid={`xreq-status-${it.id}`} data-status={it.status} className="rounded-full bg-accent/10 px-2 py-0.5 font-semibold text-accent">{t(statusKey(it.status))}</span>
        <span className="text-mute">{who}</span>
        <span className="ml-auto text-mute">{timeAgo(it.created_at)}</span>
      </div>
      <button type="button" onClick={() => setOpen(!open)} className="mt-1 block w-full break-words text-left text-[13.5px] font-semibold text-ink [overflow-wrap:anywhere]">
        {it.type_title}: {it.title}
      </button>
      {it.due_at && isOpen(it.status) && <p className="mt-0.5 text-[12px] text-mute">{t("xreq.due", { date: it.due_at.slice(0, 10) })}</p>}
      {it.status === "rejected" && it.reason && <p className="mt-1 text-[12.5px] text-ink2">{t("xreq.reason", { reason: reasonText(it.reason) })}</p>}
      {it.status === "failed" && it.reason && <p className="mt-1 text-[12.5px] text-ink2">{reasonText(it.reason)}</p>}
      {open && (
        <div className="mt-2 space-y-1.5 border-t border-line pt-2 text-[12.5px] text-ink2">
          {it.answers.map((a) => <p key={a.key}><span className="font-semibold text-ink">{a.label}:</span> {a.value}</p>)}
          {it.attachments.length > 0 && <Attachments it={it} />}
          {it.result_text && (
            <div data-testid={`xreq-result-${it.id}`} className="rounded-lg bg-panel2 p-2.5">
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-mute">{t("xreq.result")}</div>
              <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{it.result_text}</p>
              {it.result_path && <p className="mt-1.5 text-[11.5px] text-mute">{t("xreq.resultFile", { path: it.result_path })}</p>}
            </div>
          )}
        </div>
      )}
      {it.can_decide && !rejecting && (
        <div className="mt-2.5 flex flex-wrap gap-2">
          <Btn kind="primary" disabled={busy} data-testid={`xreq-approve-${it.id}`} onClick={() => void run(() => xreqApi.decide(it.id, "approve"))}>{t("xreq.approve")}</Btn>
          <Btn disabled={busy} data-testid={`xreq-reject-${it.id}`} onClick={() => setRejecting(true)}>{t("xreq.reject")}</Btn>
        </div>
      )}
      {it.can_decide && rejecting && (
        <div className="mt-2.5 space-y-2">
          <label className="block text-[12px] font-medium text-ink2">{t("xreq.reasonLabel")}
            <textarea data-testid={`xreq-reason-${it.id}`} value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={500} className={`${field} mt-1`} />
          </label>
          <div className="flex gap-2">
            <Btn kind="danger" disabled={busy || !reason.trim()} data-testid={`xreq-reject-confirm-${it.id}`} onClick={() => void run(() => xreqApi.decide(it.id, "reject", reason))}>{t("xreq.rejectConfirm")}</Btn>
            <Btn disabled={busy} onClick={() => setRejecting(false)}>{t("xreq.dlg.cancel")}</Btn>
          </div>
        </div>
      )}
      {it.can_cancel && (
        <div className="mt-2.5"><Btn disabled={busy} data-testid={`xreq-cancel-${it.id}`} onClick={() => void run(() => xreqApi.cancel(it.id))}>{t("xreq.cancel")}</Btn></div>
      )}
      <ErrorNote err={err} className="mt-2" />
    </li>
  );
}

function Attachments({ it }: { it: XreqItem }) {
  const { t } = useT();
  const [shown, setShown] = useState<{ n: number; text: string } | null>(null);
  const [err, setErr] = useState<unknown>(null);
  return (
    <div>
      <p className="font-semibold text-ink">{t("xreq.attach", { n: it.attachments.length })}</p>
      <ul className="mt-0.5">
        {it.attachments.map((a) => (
          <li key={a.n}>
            <button type="button" className="text-accent hover:underline" onClick={() => { setErr(null); xreqApi.attachment(it.id, a.n).then((r) => setShown({ n: a.n, text: r.text })).catch(setErr); }}>{a.name}</button>
          </li>
        ))}
      </ul>
      {shown && <pre className="mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap rounded-lg bg-panel2 p-2 text-[12px]">{shown.text}</pre>}
      <ErrorNote err={err} className="mt-1" />
    </div>
  );
}

function AskDialog({ offices, presetTo = "", onClose, onSent }: { offices: OfficeView[]; presetTo?: string; onClose: () => void; onSent: () => void }) {
  const { t } = useT();
  const mine = offices.filter((o) => o.is_member);
  const [from, setFrom] = useState(() => (mine.find((o) => !o.general) ?? mine[0])?.id ?? "general");
  const [dir, setDir] = useState<XreqDirectoryEntry[] | null>(null);
  const [toId, setToId] = useState(presetTo);
  const [typeId, setTypeId] = useState("");
  const [title, setTitle] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [paths, setPaths] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { xreqApi.directory().then(setDir).catch((e) => { setErr(e); setDir([]); }); }, []);
  const options = useMemo(() => askableOffices(dir ?? [], from), [dir, from]);
  const to = options.find((o) => o.office_id === toId);
  const type: XreqType | undefined = to?.types.find((x) => x.id === typeId);
  const missing = type ? missingRequired(type, values) : [];
  const ok = !!type && title.trim() !== "" && missing.length === 0;
  const send = async () => {
    if (!type || busy) return;
    setBusy(true); setErr(null);
    try {
      await xreqApi.submit({ type_id: type.id, from_office_id: from, title, values, attachments: type.allow_attachments ? parsePaths(paths) : [] });
      onSent();
    } catch (e) { setErr(e); }
    setBusy(false);
  };
  return (
    <div role="dialog" aria-modal="true" aria-label={t("xreq.dlg.title")} data-testid="xreq-dialog" className="fixed inset-0 z-50 flex items-end justify-center bg-ink/30 p-0 sm:items-center sm:p-4">
      <div className="max-h-[92vh] w-full max-w-lg space-y-3 overflow-y-auto rounded-t-[14px] bg-panel p-4 shadow-xl sm:rounded-[14px]">
        <h2 className="font-display text-[16px] font-semibold text-ink">{t("xreq.dlg.title")}</h2>
        {dir === null && <Loading />}
        {dir !== null && options.length === 0 && <p className="text-[13px] text-ink2">{t("xreq.dlg.none")}</p>}
        {mine.length > 1 && (
          <label className="block text-[12px] font-medium text-ink2">{t("xreq.dlg.from")}
            <select className={`${field} mt-1`} value={from} onChange={(e) => { setFrom(e.target.value); setToId(""); setTypeId(""); }}>
              {mine.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          </label>
        )}
        {options.length > 0 && (
          <label className="block text-[12px] font-medium text-ink2">{t("xreq.dlg.office")}
            <select data-testid="xreq-to" className={`${field} mt-1`} value={toId} onChange={(e) => { setToId(e.target.value); setTypeId(""); setValues({}); }}>
              <option value="" />
              {options.map((o) => <option key={o.office_id} value={o.office_id}>{o.office_name}</option>)}
            </select>
          </label>
        )}
        {to && (
          <label className="block text-[12px] font-medium text-ink2">{t("xreq.dlg.type")}
            <select data-testid="xreq-type" className={`${field} mt-1`} value={typeId} onChange={(e) => { setTypeId(e.target.value); setValues({}); }}>
              <option value="" />
              {to.types.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
            </select>
          </label>
        )}
        {type && to && (
          <>
            {type.description && <p className="text-[12.5px] text-ink2">{type.description}</p>}
            <p className="rounded-lg bg-panel2 px-3 py-2 text-[12px] text-ink2">
              {t(type.needs_approval ? "xreq.dlg.approval" : "xreq.dlg.auto", { office: to.office_name })}
              {type.turnaround_days > 0 ? " " + t("xreq.dlg.turnaround", { days: type.turnaround_days }) : ""} {t("xreq.dlg.cost", { office: to.office_name })}
            </p>
            <label className="block text-[12px] font-medium text-ink2">{t("xreq.dlg.summary")}
              <input data-testid="xreq-title" className={`${field} mt-1`} value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
            </label>
            {type.fields.map((f) => (
              <label key={f.key} className="block text-[12px] font-medium text-ink2">{f.label}{f.required ? " *" : ""}
                {f.kind === "longtext"
                  ? <textarea className={`${field} mt-1`} rows={3} value={values[f.key] ?? ""} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} />
                  : <input className={`${field} mt-1`} type={f.kind === "date" ? "date" : "text"} value={values[f.key] ?? ""} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} />}
              </label>
            ))}
            {type.allow_attachments && (
              <label className="block text-[12px] font-medium text-ink2">{t("xreq.dlg.files")}
                <textarea data-testid="xreq-files" className={`${field} mt-1`} rows={2} value={paths} onChange={(e) => setPaths(e.target.value)} />
                <span className="mt-0.5 block font-normal text-mute">{t("xreq.dlg.filesHint")}</span>
              </label>
            )}
          </>
        )}
        <ErrorNote err={err} />
        <div className="flex justify-end gap-2 pt-1">
          <Btn onClick={onClose}>{t("xreq.dlg.cancel")}</Btn>
          <Btn kind="primary" disabled={!ok || busy} data-testid="xreq-send" onClick={() => void send()}>{t("xreq.dlg.send")}</Btn>
        </div>
      </div>
    </div>
  );
}

function TypesManager({ offices }: { offices: OfficeView[] }) {
  const { t } = useT();
  const [office, setOffice] = useState(offices[0]?.id ?? "");
  const [types, setTypes] = useState<XreqType[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [edit, setEdit] = useState<XreqType | "new" | null>(null);
  const load = useCallback(async () => {
    if (!office) return;
    try { setTypes(await xreqApi.types(office)); setErr(null); } catch (e) { setErr(e); setTypes([]); }
  }, [office]);
  useEffect(() => { setTypes(null); void load(); }, [load]);
  const toggle = async (x: XreqType) => {
    try { await xreqApi.updateType(x.id, { ...x, active: !x.active }); await load(); } catch (e) { setErr(e); }
  };
  return (
    <div data-testid="xreq-types">
      {offices.length > 1 && (
        <select className={`${field} mb-3`} value={office} onChange={(e) => setOffice(e.target.value)} aria-label={t("xreq.types.office")}>
          {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      )}
      <ErrorNote err={err} onRetry={() => void load()} className="mb-3" />
      {types === null ? <Loading /> : types.length === 0 && !edit ? <Empty>{t("xreq.types.empty")}</Empty> : (
        <ul className="space-y-2">
          {types.map((x) => (
            <li key={x.id} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-panel p-3">
              <div className="min-w-0 flex-1">
                <div className="break-words text-[13.5px] font-semibold text-ink">{x.title}{!x.active && <span className="ml-2 text-[11px] font-medium text-mute">{t("xreq.types.inactive")}</span>}</div>
                {x.description && <p className="text-[12.5px] text-ink2">{x.description}</p>}
              </div>
              <Btn onClick={() => setEdit(x)}>{t("xreq.types.edit")}</Btn>
              <Btn onClick={() => void toggle(x)}>{t(x.active ? "xreq.types.off" : "xreq.types.on")}</Btn>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-[12px] text-mute">{t("xreq.types.private")}</p>
      {!edit && <div className="mt-3"><Btn kind="primary" data-testid="xreq-type-new" onClick={() => setEdit("new")}>{t("xreq.types.new")}</Btn></div>}
      {edit && <TypeForm office={office} initial={edit === "new" ? null : edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); void load(); }} />}
    </div>
  );
}

function TypeForm({ office, initial, onClose, onSaved }: { office: string; initial: XreqType | null; onClose: () => void; onSaved: () => void }) {
  const { t } = useT();
  const [title, setTitle] = useState(initial?.title ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [fields, setFields] = useState(fieldsText(initial?.fields ?? []));
  const [attachments, setAttachments] = useState(initial?.allow_attachments ?? false);
  const [approval, setApproval] = useState(initial?.needs_approval ?? true);
  const [days, setDays] = useState(String(initial?.turnaround_days ?? 0));
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setErr(null);
    const body = { title, description, fields: parseFields(fields), allow_attachments: attachments, needs_approval: approval, turnaround_days: Math.max(0, Number(days) || 0), active: initial?.active ?? true };
    try { if (initial) await xreqApi.updateType(initial.id, body); else await xreqApi.createType({ ...body, office_id: office }); onSaved(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  return (
    <div data-testid="xreq-type-form" className="mt-3 space-y-2.5 rounded-[10px] border border-line bg-panel p-3">
      <label className="block text-[12px] font-medium text-ink2">{t("xreq.types.name")}
        <input data-testid="xreq-type-name" className={`${field} mt-1`} value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} /></label>
      <label className="block text-[12px] font-medium text-ink2">{t("xreq.types.desc")}
        <input className={`${field} mt-1`} value={description} maxLength={600} onChange={(e) => setDescription(e.target.value)} /></label>
      <label className="block text-[12px] font-medium text-ink2">{t("xreq.types.fields")}
        <textarea className={`${field} mt-1`} rows={3} value={fields} onChange={(e) => setFields(e.target.value)} /></label>
      <label className="flex items-center gap-2 text-[12.5px] text-ink2"><input type="checkbox" checked={attachments} onChange={(e) => setAttachments(e.target.checked)} />{t("xreq.types.attachments")}</label>
      <label className="flex items-center gap-2 text-[12.5px] text-ink2"><input type="checkbox" checked={approval} onChange={(e) => setApproval(e.target.checked)} />{t("xreq.types.approval")}</label>
      <label className="block text-[12px] font-medium text-ink2">{t("xreq.types.days")}
        <input className={`${field} mt-1 w-28`} inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value.replace(/\D/g, ""))} /></label>
      <ErrorNote err={err} />
      <div className="flex gap-2"><Btn kind="primary" disabled={busy || !title.trim()} data-testid="xreq-type-save" onClick={() => void save()}>{t("xreq.types.save")}</Btn><Btn onClick={onClose}>{t("xreq.dlg.cancel")}</Btn></div>
    </div>
  );
}
