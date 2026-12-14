"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { requestLibraryApi } from "@/lib/requestLibraryApi";
import { formsApi, type FormVersion } from "@/lib/automationApi";
import { FIELD_TYPES, syncFields, type FormField } from "@/lib/automationLogic";

// Leaders build the form of a request for their department without code: write the text with {{blanks}}, and each blank
// becomes a field they type (text, number, date, choice, person, file, department) with its help text. Every change is a new
// version, listed under «Historial». Used by the library manager (agentId: the agent chosen there).

const input = "w-full rounded-md border border-line-strong bg-panel px-2 py-1.5 text-[13px] text-ink outline-none focus:border-accent";
const primary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const ghost = "rounded-md border border-line-strong px-3 py-1.5 text-[13px] font-medium text-ink2 hover:bg-panel2";

export function FormBuilder({ officeId, agentId, initial, onSaved }: { officeId: string; agentId?: string; initial?: { id: string; title: string; text: string; schema: FormField[]; agent_id: string }; onSaved: () => void }) {
  const { t } = useT();
  const [title, setTitle] = useState(initial?.title ?? "");
  const [text, setText] = useState(initial?.text ?? "");
  const [fields, setFields] = useState<FormField[]>(initial?.schema ?? []);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [versions, setVersions] = useState<FormVersion[] | null>(null);

  const effective = syncFields(text, fields);
  const patch = (name: string, p: Partial<FormField>) => setFields(effective.map((f) => (f.name === name ? { ...f, ...p } : f)));

  async function save() {
    setBusy(true); setErr("");
    try {
      const body = { title, text, agent_id: agentId ?? initial?.agent_id ?? "", schema: effective };
      if (initial) await requestLibraryApi.update(initial.id, body as never);
      else await requestLibraryApi.create({ ...body, office_id: officeId } as never);
      onSaved();
    } catch (e) { setErr(errorText(e, { fallbackKey: "auto.form.err.save" })); } finally { setBusy(false); }
  }

  return (
    <div data-testid="form-builder" className="space-y-3">
      <label className="block text-[12.5px] text-ink2">{t("auto.fb.title")}
        <input className={`${input} mt-1`} value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="block text-[12.5px] text-ink2">{t("auto.fb.text")}
        <textarea className={`${input} mt-1 min-h-[90px]`} value={text} maxLength={4000} onChange={(e) => setText(e.target.value)} placeholder={t("auto.fb.textHint", { example: "{{cliente}}" })} />
      </label>
      {effective.length > 0 && <div className="text-[12.5px] font-medium text-ink">{t("auto.fb.fields")}</div>}
      {effective.map((f) => (
        <div key={f.name} className="rounded-md border border-line-strong p-2.5">
          <div className="mb-1.5 grid grid-cols-2 gap-2">
            <label className="text-[12px] text-ink2">{t("auto.fb.label")}<input className={`${input} mt-0.5`} value={f.label} maxLength={80} onChange={(e) => patch(f.name, { label: e.target.value })} /></label>
            <label className="text-[12px] text-ink2">{t("auto.fb.type")}
              <select className={`${input} mt-0.5`} value={f.type} onChange={(e) => patch(f.name, { type: e.target.value as FormField["type"] })}>
                {FIELD_TYPES.map((k) => <option key={k} value={k}>{t(`auto.fb.type.${k}`)}</option>)}
              </select>
            </label>
          </div>
          <label className="mb-1.5 block text-[12px] text-ink2">{t("auto.fb.help")}<input className={`${input} mt-0.5`} value={f.help ?? ""} maxLength={240} onChange={(e) => patch(f.name, { help: e.target.value })} /></label>
          {f.type === "choice" && <label className="mb-1.5 block text-[12px] text-ink2">{t("auto.fb.options")}
            <input className={`${input} mt-0.5`} value={(f.options ?? []).join(", ")} onChange={(e) => patch(f.name, { options: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} /></label>}
          {f.type === "number" && <div className="mb-1.5 grid grid-cols-2 gap-2">
            <label className="text-[12px] text-ink2">{t("auto.fb.min")}<input className={`${input} mt-0.5`} inputMode="decimal" value={f.min ?? ""} onChange={(e) => patch(f.name, { min: e.target.value === "" ? undefined : Number(e.target.value) })} /></label>
            <label className="text-[12px] text-ink2">{t("auto.fb.max")}<input className={`${input} mt-0.5`} inputMode="decimal" value={f.max ?? ""} onChange={(e) => patch(f.name, { max: e.target.value === "" ? undefined : Number(e.target.value) })} /></label>
          </div>}
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink2"><input type="checkbox" checked={!!f.required} onChange={(e) => patch(f.name, { required: e.target.checked })} />{t("auto.fb.required")}</label>
        </div>
      ))}
      {err && <div role="alert" className="text-[12.5px] text-danger">{err}</div>}
      <div className="flex flex-wrap gap-2">
        <button className={primary} disabled={busy || !title.trim() || !text.trim()} onClick={save}>{t("auto.fb.save")}</button>
        {initial && <button className={ghost} onClick={() => formsApi.versions(initial.id).then((r) => setVersions(r.versions)).catch((e) => setErr(errorText(e, { fallbackKey: "auto.fb.err.history" })))}>{t("auto.fb.history")}</button>}
      </div>
      {versions && (
        <ul className="space-y-1 text-[12.5px] text-ink2">
          {versions.map((v) => <li key={v.version}>{t("auto.fb.version", { n: v.version, when: new Date(v.changed_at).toLocaleString() })}</li>)}
        </ul>
      )}
    </div>
  );
}
