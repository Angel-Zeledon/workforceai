"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { officesApi } from "@/lib/officesApi";
import { errorText } from "@/lib/errors";
import { cell, canExport, holdProblem, searchProblem, totalRows, type HoldScope } from "@/lib/legalLogic";
import { Btn } from "../ui";
import { gov, GovError, type Member } from "./governanceApi";
import { legalApi, type ComplianceAccess, type ComplianceSummary, type LegalHold } from "./legalApi";
import { Field, inputCls, Notice, Panel, tdCls, thCls, useLoad, when } from "./AdminParts";

const KINDS = ["conversations", "requests", "approvals", "audit"] as const;
const motiveOf = (h: LegalHold): string => h["reason"];
const today = () => new Date().toISOString().slice(0, 10);

type Msg = { kind: "ok" | "err"; text: string } | null;

/** The error of a legal call as a sentence: "too large" has its own advice, the rest goes through errors.ts. */
function useLegalErr() {
  const { t } = useT();
  return (e: unknown) => (e instanceof GovError && e.status === 413 ? t("legal.tooLarge") : errorText(e));
}

/** Retention and data screen: legal holds ("Conservación legal") and the compliance search and export. */
export function AdminLegal() {
  const [people, setPeople] = useState<Member[]>([]);
  const [depts, setDepts] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    let live = true;
    gov.members().then((r) => live && setPeople(r.members)).catch(() => undefined);
    officesApi.list().then((r) => live && setDepts(r.departments)).catch(() => undefined);
    return () => { live = false; };
  }, []);
  return (
    <div className="space-y-5" data-testid="adm-legal">
      <LegalHolds people={people} depts={depts} />
      <ComplianceSearch people={people} depts={depts} />
    </div>
  );
}

function LegalHolds({ people, depts }: { people: Member[]; depts: { id: string; name: string }[] }) {
  const { t, locale } = useT();
  const errText = useLegalErr();
  const { data, err, reload } = useLoad(() => legalApi.holds());
  const [scope, setScope] = useState<HoldScope>("person");
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [date, setDate] = useState(today());
  const [msg, setMsg] = useState<Msg>(null);
  const [closing, setClosing] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const active = (data ?? []).filter((h) => !h.closed_at);
  const closed = (data ?? []).filter((h) => h.closed_at);
  const guard = async (fn: () => Promise<void>) => { setMsg(null); try { await fn(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); } };
  const open = () => guard(async () => {
    const p = holdProblem({ scope, target, reason, date }, today());
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    if (!window.confirm(t("legal.hold.confirm"))) return;
    await legalApi.openHold({ scope, target: scope === "org" ? "" : target, reason: reason.trim(), date });
    setReason(""); setTarget(""); setMsg({ kind: "ok", text: t("legal.hold.opened" ) }); reload();
  });
  const close = (h: LegalHold) => guard(async () => {
    await legalApi.closeHold(h.id, note.trim());
    setClosing(null); setNote(""); setMsg({ kind: "ok", text: t("legal.hold.closedOk") }); reload();
  });
  const who = (h: LegalHold) => (h.scope === "org" ? t("legal.scope.org") : `${t(`legal.scope.${h.scope}`)}: ${h.target_label || h.target}`);
  return (
    <Panel title={t("legal.hold.title")} body={t("legal.hold.body")} testid="adm-legal-holds">
      {err && <Notice kind="err">{err}</Notice>}
      {active.length > 0 && <Notice kind="warn">{t("legal.hold.activeNote", { n: active.length })}</Notice>}
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t("legal.hold.scope")}>
          <select className={inputCls} value={scope} onChange={(e) => { setScope(e.target.value as HoldScope); setTarget(""); }}>
            <option value="person">{t("legal.scope.person")}</option>
            <option value="department">{t("legal.scope.department")}</option>
            <option value="org">{t("legal.scope.org")}</option>
          </select>
        </Field>
        {scope === "person" && (
          <Field label={t("legal.hold.person")}>
            <select className={inputCls} value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">{t("legal.pick")}</option>
              {people.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
            </select>
          </Field>
        )}
        {scope === "department" && (
          <Field label={t("legal.hold.department")}>
            <select className={inputCls} value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">{t("legal.pick")}</option>
              {depts.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </Field>
        )}
        <Field label={t("legal.hold.date")} hint={t("legal.hold.dateHint")}>
          <input className={inputCls} type="date" max={today()} value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
      </div>
      <Field label={t("legal.hold.reason")}>
        <textarea className={inputCls} rows={2} maxLength={600} value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("legal.hold.reasonPh")} />
      </Field>
      <p className="text-[12px] text-mute">{t("legal.hold.effect")}</p>
      <div><Btn kind="primary" onClick={open}>{t("legal.hold.open")}</Btn></div>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}

      <h3 className="pt-2 text-[12.5px] font-semibold text-ink">{t("legal.hold.activeTitle")}</h3>
      {active.length === 0 ? <p className="text-[12.5px] text-mute">{t("legal.hold.none")}</p> : (
        <ul className="space-y-2" data-testid="adm-legal-active">
          {active.map((h) => (
            <li key={h.id} className="rounded-lg border border-line bg-panel2/50 p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <b className="text-[13px] text-ink">{who(h)}</b>
                  <p className="mt-0.5 break-words text-[12.5px] text-ink2">{motiveOf(h)}</p>
                  <p className="mt-0.5 text-[11.5px] text-mute">{t("legal.hold.since", { date: h.date.slice(0, 10), when: when(h.opened_at, locale) })}</p>
                </div>
                {closing === h.id ? null : <Btn onClick={() => { setClosing(h.id); setNote(""); }}>{t("legal.hold.close")}</Btn>}
              </div>
              {closing === h.id && (
                <div className="mt-2 space-y-2">
                  <Field label={t("legal.hold.closeNote")}>
                    <input className={inputCls} maxLength={600} value={note} onChange={(e) => setNote(e.target.value)} />
                  </Field>
                  <p className="text-[12px] text-warn">{t("legal.hold.closeWarn")}</p>
                  <div className="flex gap-2"><Btn kind="danger" onClick={() => close(h)}>{t("legal.hold.closeConfirm")}</Btn><Btn onClick={() => setClosing(null)}>{t("legal.cancel")}</Btn></div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {closed.length > 0 && (
        <details className="text-[12.5px]">
          <summary className="cursor-pointer font-medium text-ink">{t("legal.hold.history", { n: closed.length })}</summary>
          <ul className="mt-2 space-y-1.5">
            {closed.map((h) => (
              <li key={h.id} className="rounded-md border border-line px-3 py-2 text-mute">
                <b className="text-ink">{who(h)}</b> · {motiveOf(h)}
                <div className="text-[11.5px]">{t("legal.hold.closedAt", { when: when(h.closed_at, locale) })}{h.close_note ? ` · ${h.close_note}` : ""}</div>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Panel>
  );
}

function ComplianceSearch({ people, depts }: { people: Member[]; depts: { id: string; name: string }[] }) {
  const { t, locale } = useT();
  const errText = useLegalErr();
  const role = useSession((s) => s.role) ?? undefined;
  const signedIn = useSession((s) => s.status === "authenticated");
  const { data: access, reload: reloadAccess } = useLoad<ComplianceAccess | null>(() => legalApi.access().catch(() => null));
  const allowed = !signedIn || canExport(role, access);
  const owner = !signedIn || role === "owner";
  const [f, setF] = useState({ person: "", department: "", from: "", to: "", text: "" });
  const [kinds, setKinds] = useState<string[]>([...KINDS]);
  const [res, setRes] = useState<ComplianceSummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const q = useMemo(() => ({ ...f, kinds: kinds.length === KINDS.length ? [] : kinds }), [f, kinds]);
  const guard = async (fn: () => Promise<void>) => { setMsg(null); setBusy(true); try { await fn(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); } finally { setBusy(false); } };
  const check = () => {
    const p = searchProblem({ ...f, kinds });
    if (p) { setMsg({ kind: "err", text: t(p) }); return false; }
    if (kinds.length === 0) { setMsg({ kind: "err", text: t("legal.err.kinds") }); return false; }
    return true;
  };
  const search = () => { if (check()) void guard(async () => setRes(await legalApi.search(q))); };
  const exportZip = () => { if (check()) void guard(async () => { await legalApi.exportZip(q); setMsg({ kind: "ok", text: t("legal.search.exported") }); }); };
  const toggle = (k: string) => setKinds((cur) => (cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k]));
  const admins = people.filter((m) => m.role === "admin");
  const delegates = access?.delegates ?? [];
  const setDelegate = (id: string, on: boolean) => guard(async () => {
    await legalApi.setDelegates(on ? [...delegates, id] : delegates.filter((x) => x !== id));
    reloadAccess();
  });
  return (
    <Panel title={t("legal.search.title")} body={t("legal.search.body")} testid="adm-legal-search">
      {!allowed && <Notice kind="warn">{t("legal.search.noAccess")}</Notice>}
      <fieldset disabled={!allowed} className="space-y-3 disabled:opacity-60">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("legal.search.person")}>
            <select className={inputCls} value={f.person} onChange={(e) => setF({ ...f, person: e.target.value })}>
              <option value="">{t("legal.search.anyone")}</option>
              {people.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
            </select>
          </Field>
          <Field label={t("legal.search.department")}>
            <select className={inputCls} value={f.department} onChange={(e) => setF({ ...f, department: e.target.value })}>
              <option value="">{t("legal.search.anyDept")}</option>
              {depts.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </Field>
          <Field label={t("legal.search.from")}><input className={inputCls} type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></Field>
          <Field label={t("legal.search.to")}><input className={inputCls} type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></Field>
        </div>
        <Field label={t("legal.search.text")}>
          <input className={inputCls} maxLength={200} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} placeholder={t("legal.search.textPh")} />
        </Field>
        <div className="flex flex-wrap gap-x-4 gap-y-1.5">
          {KINDS.map((k) => (
            <label key={k} className="flex items-center gap-1.5 text-[12.5px] text-ink">
              <input type="checkbox" checked={kinds.includes(k)} onChange={() => toggle(k)} />{t(`legal.kind.${k}`)}
            </label>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Btn kind="primary" disabled={busy} onClick={search}>{t("legal.search.run")}</Btn>
          <Btn disabled={busy || !res || totalRows(res.counts) === 0 || res.too_large.length > 0} onClick={exportZip}>{t("legal.search.export")}</Btn>
        </div>
      </fieldset>
      <p className="text-[12px] text-mute">{t("legal.search.audited")}</p>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {res && (
        <div className="space-y-3" data-testid="adm-legal-result">
          {res.too_large.length > 0 && <Notice kind="warn">{t("legal.search.tooLarge", { n: res.limit.toLocaleString(locale) })}</Notice>}
          {Object.keys(res.counts).map((k) => (
            <div key={k}>
              <h3 className="text-[12.5px] font-semibold text-ink">{t(`legal.kind.${k}`)} <span className="font-normal text-mute">({res.counts[k]})</span></h3>
              {(res.preview[k] ?? []).length === 0 ? <p className="text-[12px] text-mute">{t("legal.search.empty")}</p> : (
                <div className="mt-1 overflow-x-auto rounded-lg border border-line">
                  <table className="w-full min-w-[520px] text-left">
                    <thead><tr>{Object.keys(res.preview[k][0]).slice(0, 5).map((c) => <th key={c} className={thCls}>{c}</th>)}</tr></thead>
                    <tbody>
                      {res.preview[k].map((r, i) => (
                        <tr key={i} className="border-t border-line">{Object.values(r).slice(0, 5).map((v, j) => <td key={j} className={`${tdCls} max-w-[260px] break-words`}>{cell(v)}</td>)}</tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {res.counts[k] > (res.preview[k] ?? []).length && <p className="mt-1 text-[11.5px] text-mute">{t("legal.search.more", { n: res.preview[k]?.length ?? 0 })}</p>}
            </div>
          ))}
        </div>
      )}
      {owner && access?.can_delegate && (
        <div className="border-t border-line pt-3" data-testid="adm-legal-delegates">
          <h3 className="text-[12.5px] font-semibold text-ink">{t("legal.deleg.title")}</h3>
          <p className="mt-1 text-[12px] text-mute">{t("legal.deleg.body")}</p>
          {admins.length === 0 ? <p className="mt-2 text-[12.5px] text-mute">{t("legal.deleg.none")}</p> : (
            <ul className="mt-2 space-y-1">
              {admins.map((m) => (
                <li key={m.user_id}>
                  <label className="flex items-center gap-2 text-[13px] text-ink">
                    <input type="checkbox" checked={delegates.includes(m.user_id)} onChange={(e) => void setDelegate(m.user_id, e.target.checked)} />
                    {m.name || m.email}
                  </label>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Panel>
  );
}
