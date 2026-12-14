"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import { docRetentionApi, type Plan, type RunResult } from "@/lib/docRetentionApi";
import { daysText, hasDue, policyProblem, stateKey, stateTone, type DocPolicyDraft } from "@/lib/docRetentionLogic";
import { Btn } from "../ui";
import { Field, inputCls, Notice, Panel, thCls, tdCls, useErrText, useLoad, when } from "./AdminParts";

type Msg = { kind: "ok" | "err"; text: string } | null;

/** Retention of documents by type: the types, the policy of each department (it can only lengthen down the tree), the preview of
 *  what would be deleted, the run, and the record of what was deleted. Legal holds always win. */
export function AdminDocRetention() {
  const { t, locale } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => docRetentionApi.overview());
  const log = useLoad(() => docRetentionApi.log());
  const [depts, setDepts] = useState<{ id: string; name: string }[]>([]);
  const [typeName, setTypeName] = useState("");
  const [typeStart, setTypeStart] = useState("created");
  const [pol, setPol] = useState<DocPolicyDraft>({ office_id: "", type_id: "", retain_days: "", max_days: "" });
  const [plan, setPlan] = useState<Plan | null>(null);
  const [res, setRes] = useState<RunResult | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  useEffect(() => { let live = true; officesApi.list().then((r) => live && setDepts(r.departments)).catch(() => undefined); return () => { live = false; }; }, []);
  if (!data && !err) return null;
  const manage = !!data?.can_manage;
  const nameOf = (id: string) => (id === "" || id === "general" ? t("docret.general") : depts.find((d) => d.id === id)?.name ?? id);
  const typeOf = (id: string) => data?.types.find((x) => x.id === id)?.name ?? id;
  const guard = async (fn: () => Promise<void>) => { setMsg(null); try { await fn(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); } };
  const addType = () => guard(async () => {
    if (typeName.trim().length < 2) { setMsg({ kind: "err", text: t("docret.err.name") }); return; }
    await docRetentionApi.createType({ name: typeName.trim(), start_event: typeStart, keywords: [] });
    setTypeName(""); reload();
  });
  const savePolicy = () => guard(async () => {
    const p = policyProblem(pol);
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    await docRetentionApi.setPolicy({ office_id: pol.office_id, type_id: pol.type_id, retain_days: Number(pol.retain_days) || 0, max_days: Number(pol.max_days) || 0 });
    setMsg({ kind: "ok", text: t("adm.saved") }); reload();
  });
  const preview = () => guard(async () => setPlan(await docRetentionApi.preview()));
  const run = () => guard(async () => {
    if (!window.confirm(t("docret.runConfirm"))) return;
    setRes(await docRetentionApi.run()); setPlan(null); reload(); log.reload();
  });
  const toggleJanitor = (on: boolean) => guard(async () => { await docRetentionApi.janitor(on); reload(); });
  return (
    <Panel title={t("docret.title")} help="docRetention" body={t("docret.body")} testid="adm-docret">
      {err && <Notice kind="err">{err}</Notice>}
      {!manage && <Notice kind="warn">{t("docret.readOnly")}</Notice>}
      <p className="text-[12px] text-mute">{t("docret.rule")}</p>
      <div className="flex flex-wrap items-end gap-2">
        {data?.types.map((x) => <span key={x.id} className="rounded-full border border-line px-2.5 py-0.5 text-[12px] text-ink">{x.name}</span>)}
        {manage && <>
          <input className={`${inputCls} w-48`} placeholder={t("docret.typeName")} value={typeName} onChange={(e) => setTypeName(e.target.value)} />
          <select className={`${inputCls} w-44`} value={typeStart} onChange={(e) => setTypeStart(e.target.value)}>{(data?.start_events ?? ["created"]).map((s) => <option key={s} value={s}>{t(`docret.start.${s}`)}</option>)}</select>
          <Btn onClick={addType}>{t("docret.addType")}</Btn>
        </>}
      </div>
      <table className="w-full">
        <thead><tr><th className={thCls}>{t("docret.col.office")}</th><th className={thCls}>{t("docret.col.type")}</th><th className={thCls}>{t("docret.col.retain")}</th><th className={thCls}>{t("docret.col.max")}</th></tr></thead>
        <tbody>
          {(data?.policies ?? []).map((p) => (
            <tr key={`${p.office_id}|${p.type_id}`} className="border-t border-line">
              <td className={tdCls}>{nameOf(p.office_id)}</td><td className={tdCls}>{typeOf(p.type_id)}</td>
              <td className={tdCls}>{p.retain_days > 0 ? t(daysText(p.retain_days).key, { n: daysText(p.retain_days).n }) : "—"}</td>
              <td className={tdCls}>{p.max_days > 0 ? t(daysText(p.max_days).key, { n: daysText(p.max_days).n }) : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {manage && (
        <div className="grid gap-2 sm:grid-cols-[1fr_1fr_8rem_8rem_auto]">
          <select className={inputCls} value={pol.office_id} onChange={(e) => setPol({ ...pol, office_id: e.target.value })}><option value="">{t("docret.general")}</option>{depts.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
          <select className={inputCls} value={pol.type_id} onChange={(e) => setPol({ ...pol, type_id: e.target.value })}><option value="" />{data?.types.filter((x) => !x.archived).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
          <Field label={t("docret.col.retain")}><input className={inputCls} type="number" min={0} value={pol.retain_days} onChange={(e) => setPol({ ...pol, retain_days: e.target.value })} /></Field>
          <Field label={t("docret.col.max")}><input className={inputCls} type="number" min={0} value={pol.max_days} onChange={(e) => setPol({ ...pol, max_days: e.target.value })} /></Field>
          <Btn kind="primary" onClick={savePolicy}>{t("adm.ret.save")}</Btn>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Btn onClick={preview} data-testid="docret-preview">{t("docret.preview")}</Btn>
        {manage && <Btn kind="danger" disabled={plan !== null && !hasDue(plan.counts)} onClick={run}>{t("docret.run")}</Btn>}
        {manage && <label className="flex items-center gap-2 text-[12.5px]"><input type="checkbox" checked={!!data?.settings.enabled} onChange={(e) => toggleJanitor(e.target.checked)} />{t("docret.janitor")}</label>}
        {data?.settings.last_run_at && <span className="text-[12px] text-mute">{t("adm.ret.last", { when: when(data.settings.last_run_at, locale) })}</span>}
      </div>
      {plan && (
        <div className="rounded-lg border border-line bg-panel2/50 p-3" data-testid="docret-plan">
          <p className="text-[12.5px] text-ink">{Object.entries(plan.counts).map(([k, n]) => `${t(stateKey(k))}: ${n}`).join(" · ")}{plan.unclassified > 0 ? ` · ${t("docret.unclassified", { n: plan.unclassified })}` : ""}</p>
          <ul className="mt-2 space-y-1">{plan.samples.slice(0, 20).map((s) => <li key={s.file_id} className="text-[12px]"><span className={stateTone(s.state)}>{t(stateKey(s.state))}</span> · {s.folder_path}/{s.name} · {s.type_name}</li>)}</ul>
          {plan.truncated && <p className="mt-1 text-[12px] text-mute">{t("docret.truncated")}</p>}
        </div>
      )}
      {res && <Notice kind="ok">{t("docret.result", { trashed: res.trashed, held: res.held, conflicts: res.conflicts })}</Notice>}
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {(log.data?.length ?? 0) > 0 && (
        <details><summary className="cursor-pointer text-[12.5px] text-ink">{t("docret.log")}</summary>
          <ul className="mt-2 space-y-1">{log.data!.map((r) => <li key={r.id} className="text-[12px] text-mute">{when(r.at, locale)} · {r.folder_path}/{r.file_name} · {r.type_name} · {r.by === "janitor" ? t("docret.byJanitor") : r.by}</li>)}</ul>
        </details>
      )}
    </Panel>
  );
}
