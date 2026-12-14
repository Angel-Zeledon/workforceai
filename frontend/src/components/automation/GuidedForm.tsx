"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { ApiError } from "@/lib/api";
import { officesApi } from "@/lib/officesApi";
import type { OfficesResponse } from "@/lib/officesLogic";
import { formsApi } from "@/lib/automationApi";
import { useAssistForm } from "@/lib/uiActions/useAssistForm";
import { fieldErrorKey, fieldErrorsOf, missingRequired, type FormField } from "@/lib/automationLogic";

// A form of the request library: instead of a blank text the person fills typed fields (text, number, date, choice, person,
// file from their folders, department). The server validates every answer and returns the finished request, which goes to
// onReady (the message box). Used by the library dialog: <GuidedForm itemId title form onReady onCancel />.

const input = "w-full rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";
const primary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const ghost = "rounded-md border border-line-strong px-3 py-1.5 text-[13px] font-medium text-ink2 hover:bg-panel2";

export function GuidedForm({ itemId, title, form, onReady, onCancel }: { itemId: string; title: string; form: FormField[]; onReady: (text: string, agentId: string) => void; onCancel: () => void }) {
  const { t } = useT();
  const [answers, setAnswers] = useState<Record<string, string>>(() => Object.fromEntries(form.map((f) => [f.name, f.default ?? ""])));
  const [errs, setErrs] = useState<Record<string, { code: string; help?: string }>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [world, setWorld] = useState<OfficesResponse | null>(null);
  const needsWorld = form.some((f) => f.type === "person" || f.type === "department");
  useEffect(() => { if (needsWorld) officesApi.list().then(setWorld).catch(() => undefined); }, [needsWorld]);

  const set = (n: string, v: string) => setAnswers((a) => ({ ...a, [n]: v }));
  const people = world ? Array.from(new Map(world.offices.flatMap((o) => o.members).map((p) => [p.user_id, p])).values()) : [];
  const missing = missingRequired(form, answers);

  async function submit() {
    setBusy(true); setErr(""); setErrs({});
    try {
      const r = await formsApi.fill(itemId, answers);
      onReady(r.text, r.agent_id);
    } catch (e) {
      if (e instanceof ApiError && e.code === "invalid_form") setErrs(fieldErrorsOf(e.body));
      else setErr(errorText(e, { fallbackKey: "auto.form.err.send" }));
    } finally { setBusy(false); }
  }

  // voice / typed control: only the plain fields are offered (a person, a department or a file is picked by hand)
  const plain = form.filter((f) => ["text", "longtext", "number", "date", "choice"].includes(f.type));
  const hi = useAssistForm("guided-request", {
    values: answers,
    set: Object.fromEntries(plain.map((f) => [f.name, (v: string) => set(f.name, v)])),
    fields: plain.map((f) => ({ name: f.name, label: f.label, type: f.type === "longtext" ? "textarea" : f.type === "choice" ? "select" : (f.type as "text" | "number" | "date"), ...(f.type === "choice" ? { options: (f.options ?? []).map((o) => ({ value: o, label: o })) } : {}) })),
    actions: { use: submit },
  });

  return (
    <div data-testid="guided-form">
      <div className="mb-3 text-[14px] font-semibold text-ink">{title}<ConceptHelp id="guidedForms" className="ml-1.5" /></div>
      <div className="space-y-3">
        {form.map((f) => {
          const e = errs[f.name];
          return (
            <div key={f.name}>
              <label className="mb-1 block text-[12.5px] font-medium text-ink" htmlFor={`gf-${f.name}`}>{f.label}{f.required ? " *" : ""}</label>
              {f.type === "longtext" ? <textarea id={`gf-${f.name}`} className={`${input} min-h-[80px] ${hi(f.name)}`} value={answers[f.name] ?? ""} onChange={(ev) => set(f.name, ev.target.value)} />
                : f.type === "choice" ? (
                  <select id={`gf-${f.name}`} className={`${input} ${hi(f.name)}`} value={answers[f.name] ?? ""} onChange={(ev) => set(f.name, ev.target.value)}>
                    <option value="">{t("auto.form.choose")}</option>
                    {(f.options ?? []).map((o) => <option key={o} value={o}>{o}</option>)}
                  </select>)
                : f.type === "person" ? (
                  <select id={`gf-${f.name}`} className={`${input} ${hi(f.name)}`} value={answers[f.name] ?? ""} onChange={(ev) => set(f.name, ev.target.value)}>
                    <option value="">{t("auto.form.choose")}</option>
                    {people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}
                  </select>)
                : f.type === "department" ? (
                  <select id={`gf-${f.name}`} className={`${input} ${hi(f.name)}`} value={answers[f.name] ?? ""} onChange={(ev) => set(f.name, ev.target.value)}>
                    <option value="">{t("auto.form.choose")}</option>
                    {(world?.offices ?? []).filter((o) => o.can_enter).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                  </select>)
                : <input id={`gf-${f.name}`} className={`${input} ${hi(f.name)}`} type={f.type === "date" ? "date" : "text"} inputMode={f.type === "number" ? "decimal" : undefined}
                    placeholder={f.type === "file" ? t("auto.form.filePlaceholder") : undefined} value={answers[f.name] ?? ""} onChange={(ev) => set(f.name, ev.target.value)} />}
              {f.help && !e && <div className="mt-1 text-[12px] text-ink2">{f.help}</div>}
              {e && <div role="alert" className="mt-1 text-[12px] text-danger">{t(fieldErrorKey(e.code))}{e.help ? ` ${e.help}` : ""}</div>}
            </div>
          );
        })}
      </div>
      {err && <div role="alert" className="mt-3 text-[12.5px] text-danger">{err}</div>}
      <div className="mt-4 flex gap-2">
        <button type="button" className={primary} disabled={busy || missing.length > 0} onClick={submit} data-testid="form-submit">{t("auto.form.use")}</button>
        <button type="button" className={ghost} onClick={onCancel}>{t("auto.form.cancel")}</button>
      </div>
    </div>
  );
}
