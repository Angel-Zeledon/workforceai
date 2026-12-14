"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { personDataApi, PersonDataError } from "@/lib/personDataApi";
import { canErase, erasureErrorKey, planLines, type PersonPlan } from "@/lib/personErasureLogic";
import { Btn } from "../ui";
import type { Member } from "./governanceApi";
import { Field, inputCls, Notice, Panel, useLoad } from "./AdminParts";

type Msg = { kind: "ok" | "err" | "warn"; text: string } | null;

/**
 * «Datos de una persona» (compliance area): download everything the company holds about one person, or erase her
 * (right of access and right to erasure). The server decides who may and whether a legal hold stops it; this only
 * previews, asks for the confirmation and says what happened.
 */
export function PersonErasure({ people }: { people: Member[] }) {
  const { t, locale } = useT();
  const [id, setId] = useState("");
  const [plan, setPlan] = useState<PersonPlan | null>(null);
  const [typed, setTyped] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const log = useLoad(() => personDataApi.erasures());

  const fail = (e: unknown): Msg => ({ kind: "err", text: t(erasureErrorKey(e instanceof PersonDataError ? e.code : "")) });
  const guard = async (fn: () => Promise<void>) => {
    setBusy(true); setMsg(null);
    try { await fn(); } catch (e) { setMsg(fail(e)); } finally { setBusy(false); }
  };
  const pick = (v: string) => {
    setId(v); setPlan(null); setTyped(""); setMsg(null);
    if (v) void guard(async () => { setPlan(await personDataApi.preview(v)); });
  };
  const download = () => guard(async () => { await personDataApi.downloadPerson(id); setMsg({ kind: "ok", text: t("person.downloaded") }); });
  const erase = () => guard(async () => {
    if (!plan || !window.confirm(t("person.erase.confirm", { name: plan.person.name || plan.person.email }))) return;
    await personDataApi.erase(id, typed, reason.trim());
    setMsg({ kind: "ok", text: t("person.erased") });
    setId(""); setPlan(null); setTyped(""); setReason(""); log.reload();
  });
  const when = (iso: string) => { try { return new Date(iso).toLocaleString(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-ES", { dateStyle: "medium", timeStyle: "short" }); } catch { return iso; } };

  return (
    <Panel title={t("person.title")} body={t("person.body")} testid="adm-person-erasure">
      <Field label={t("person.pick")}>
        <select className={inputCls} value={id} onChange={(e) => pick(e.target.value)} disabled={busy} data-testid="person-pick">
          <option value="">{t("legal.pick")}</option>
          {people.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
        </select>
      </Field>
      {plan && (
        <div className="space-y-3" data-testid="person-plan">
          <div className="rounded-lg border border-line p-3 text-[12.5px] text-ink2">
            <p className="font-semibold text-ink">{plan.person.name || plan.person.email}</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {planLines(plan).map(([k, n]) => <li key={k}>{t(k, { n: n.toLocaleString(locale) })}</li>)}
            </ul>
            <p className="mt-2 text-mute">{plan.keeps_account ? t("person.keepsAccount") : t("person.deletesAccount")}</p>
            <p className="mt-1 text-mute">{t("person.auditNote")}</p>
          </div>
          {plan.held && <Notice kind="warn">{t("person.err.hold")}</Notice>}
          <div className="flex flex-wrap gap-2">
            <Btn disabled={busy} onClick={download} data-testid="person-download">{t("person.download")}</Btn>
          </div>
          {!plan.held && (
            <fieldset className="space-y-2 rounded-lg border border-err/30 bg-err/5 p-3">
              <Field label={t("person.erase.type", { name: plan.person.name || plan.person.email })}>
                <input className={inputCls} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} data-testid="person-confirm" />
              </Field>
              <Field label={t("person.erase.reason")}>
                <input className={inputCls} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("person.erase.reasonPh")} />
              </Field>
              <Btn kind="danger" disabled={!canErase(plan, typed, busy)} onClick={erase} data-testid="person-erase">{t("person.erase.button")}</Btn>
              <p className="text-[12px] text-mute">{t("person.erase.final")}</p>
            </fieldset>
          )}
        </div>
      )}
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {log.err && <Notice kind="err">{log.err}</Notice>}
      {log.data && log.data.length > 0 && (
        <div data-testid="person-record">
          <h3 className="text-[12.5px] font-semibold text-ink">{t("person.record.title")}</h3>
          <ul className="mt-1 space-y-0.5 text-[12px] text-mute">
            {log.data.map((r) => (
              <li key={r.id}>{when(r.at)} · {r.mapping_shredded ? t("person.record.final") : t("person.record.sealed")}</li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}
