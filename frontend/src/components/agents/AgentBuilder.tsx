"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useT } from "@/lib/i18n";
import { useAssistForm } from "@/lib/uiActions/useAssistForm";
import { readableName } from "@/lib/toolLabel";
import { agentBuilderApi } from "@/lib/agentBuilderApi";
import { officesApi } from "@/lib/officesApi";
import type { PersonRef } from "@/lib/officesLogic";
import {
  IMPORT_FORMATS, IMPORT_MAX_AGENTS, IMPORT_MAX_BYTES, STEPS, blankSpec, blockingFindings, classKey, codeKey, errKey, findingKey, firstIncomplete, formatFromName,
  hasTool, importFileProblem, isElevated, knowledgeProgress, levelKey, levelsUpTo, nextStep, prevStep, problemKeys, removeStarter, setStarter, statusKey,
  statusTone, stepIndex, stepMissing, toggleFolder, togglePerson, toggleTool, toolGroups, unmappedLines,
  type BuilderOffice, type Draft, type ImportFormat, type ImportResult, type Options, type Spec, type Step, type Tone,
} from "@/lib/agentBuilderLogic";
import { btnGhost, btnPrimary } from "../org/shared";

const TONE: Record<Tone, string> = {
  good: "border-emerald-300 bg-emerald-50 text-emerald-800",
  mixed: "border-amber-300 bg-amber-50 text-amber-800",
  bad: "border-red-300 bg-red-50 text-red-700",
  plain: "border-line bg-panel2 text-mute",
};
const field = "min-h-10 w-full rounded-md border border-line bg-panel px-2 py-1.5 text-[13px] font-normal sm:min-h-0";

type View = "list" | "wizard" | "import";

/**
 * "Crear un agente": a guided, step by step screen for people who are not technical. A leader describes the agent, tries it
 * with practice data and creates it (it is born held in test); an employee only proposes it and the leader approves. The
 * tools it offers are only those of the department and the autonomy never goes past the department's ceiling: the server
 * decides, this screen presents. Also the door to bring an agent from another platform (an import is always a draft).
 */
export function AgentBuilder({ officeId, embedded = false }: { officeId?: string; embedded?: boolean }) {
  const { t, locale } = useT();
  const [offices, setOffices] = useState<BuilderOffice[] | null>(null);
  const [office, setOffice] = useState(officeId ?? "");
  const [options, setOptions] = useState<Options | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [view, setView] = useState<View>("list");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [spec, setSpec] = useState<Spec>(blankSpec());
  const [step, setStep] = useState<Step>("what");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loadError, setLoadError] = useState(false);
  const [members, setMembers] = useState<PersonRef[]>([]);

  const me = offices?.find((o) => o.id === office);
  const leads = !!me?.leads;

  useEffect(() => {
    agentBuilderApi.offices().then((os) => { setOffices(os); if (!officeId && os[0]) setOffice((cur) => cur || os[0].id); }).catch(() => setLoadError(true));
  }, [officeId]);

  const reload = useCallback(() => {
    if (!office) return;
    setLoadError(false);
    Promise.all([agentBuilderApi.options(office), agentBuilderApi.list(office)]).then(([o, d]) => { setOptions(o); setDrafts(d); }).catch(() => setLoadError(true));
    officesApi.list().then((r) => setMembers(r.offices.find((x) => x.id === office)?.members ?? [])).catch(() => setMembers([]));
  }, [office]);
  useEffect(reload, [reload]);

  const run = async <T,>(key: string, fn: () => Promise<T>, done = ""): Promise<T | null> => {
    setBusy(key); setError(""); setNotice("");
    try { const r = await fn(); if (done) setNotice(done); return r; }
    catch (e) { setError(t(errKey(e))); return null; }
    finally { setBusy(""); }
  };

  const open = (d: Draft | null) => {
    setDraft(d); setSpec(d ? d.spec : blankSpec()); setStep(d && !d.can_edit ? "review" : "what"); setView("wizard"); setError(""); setNotice("");
  };
  const save = async (): Promise<Draft | null> => {
    const saved = await run("save", () => (draft ? agentBuilderApi.update(draft.id, spec) : agentBuilderApi.create(office, spec)));
    if (saved) setDraft(saved);
    return saved;
  };
  const go = async (to: Step) => { if (await save()) setStep(to); };
  const decide = async (key: string, fn: (d: Draft) => Promise<Draft>, done: string) => {
    if (!draft) return;
    const r = await run(key, () => fn(draft), done);
    if (r) { setDraft(r); reload(); }
  };

  // voice / typed control: the four text fields of the first step; it moves to the next step only when the step is complete
  const onWhat = view === "wizard" && step === "what" && !(draft && !draft.can_edit);
  const hi = useAssistForm("agent-builder", {
    enabled: onWhat,
    values: { name: spec.name, title: spec.title, purpose: spec.purpose, instructions: spec.instructions },
    set: { name: (v) => setSpec({ ...spec, name: v }), title: (v) => setSpec({ ...spec, title: v }), purpose: (v) => setSpec({ ...spec, purpose: v }), instructions: (v) => setSpec({ ...spec, instructions: v }) },
    actions: { next: async () => { if (stepMissing(step, spec).length === 0) await go(nextStep(step)); } },
  });

  if (loadError && !offices) return <p role="alert" data-testid="builder-error" className="text-sm font-semibold text-red-600">{t("builder.error.load")}</p>;
  if (!offices) return <div className="text-sm text-mute">{t("builder.loading")}</div>;
  if (offices.length === 0 && !officeId) return <p className="text-[13px] text-mute" data-testid="builder-none">{t("builder.noOffice")}</p>;

  return (
    <div className="grid min-w-0 grid-cols-1 gap-4" data-testid="agent-builder">
      {!embedded && <h1 className="font-display text-[20px] font-semibold text-ink">{t("builder.title")}</h1>}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-2xl text-[13px] text-mute">{t(leads ? "builder.intro" : "builder.intro.employee")} <ConceptHelp id="agentBuilder" className="ml-1.5" /></p>
        <div className="flex flex-wrap items-center gap-2">
          {offices.length > 1 && !officeId && (
            <label className="flex items-center gap-1.5 text-[12px] font-semibold text-ink2">{t("builder.office")}
              <select data-testid="builder-office" value={office} onChange={(e) => { setOffice(e.target.value); setView("list"); }} className="rounded-md border border-line bg-panel px-2 py-1.5 text-[12.5px] font-normal">
                {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
              </select>
            </label>
          )}
          {view !== "list" && <button type="button" className={btnGhost} onClick={() => { setView("list"); reload(); }}>{t("builder.backToList")}</button>}
        </div>
      </div>
      {error && <div role="alert" data-testid="builder-action-error" className="rounded-[10px] border border-red-300 bg-red-50 px-3 py-2 text-[13px] font-semibold text-red-700">{error}</div>}
      {notice && <div role="status" data-testid="builder-notice" className="rounded-[10px] border border-emerald-300 bg-emerald-50 px-3 py-2 text-[13px] font-semibold text-emerald-800">{notice}</div>}

      {view === "list" && (
        <section className="grid gap-3" aria-label={t("builder.tab.drafts")}>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-[13px] font-semibold">{t("builder.tab.drafts")} <ConceptHelp id="agentDraft" className="ml-1.5" /></h2>
            <span className="grow" />
            <button type="button" data-testid="builder-new" className={btnPrimary} onClick={() => open(null)}>{t("builder.tab.new")}</button>
            <button type="button" data-testid="builder-import-open" className={btnGhost} onClick={() => setView("import")}>{t("builder.tab.import")}</button>
          </div>
          {drafts.length === 0 && <p className="text-[13px] text-mute" data-testid="builder-empty">{t("builder.drafts.empty")}</p>}
          <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {drafts.map((d) => (
              <li key={d.id} data-testid={`builder-draft-${d.id}`} data-status={d.status} className="grid gap-1.5 rounded-[10px] border border-line bg-panel p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0"><div className="truncate text-[14px] font-semibold">{d.spec.name || t("builder.untitled")}</div><div className="text-[12px] text-mute">{d.spec.title}</div></div>
                  <span className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${TONE[statusTone(d.status)]}`}>{t(statusKey(d.status))}</span>
                </div>
                <p className="line-clamp-2 text-[12.5px] text-ink2">{d.spec.purpose}</p>
                {d.origin.startsWith("import") && <p className="text-[11.5px] text-mute">{t("builder.fromImport")}</p>}
                {d.status === "rejected" && d.note && <p className="text-[12px] text-red-700">{t("builder.rejected.note", { note: d.note })}</p>}
                <div><button type="button" data-testid={`builder-open-${d.id}`} className={btnGhost} onClick={() => open(d)}>{t(d.can_decide ? "builder.review.open" : "builder.draft.open")}</button></div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {view === "import" && options && (
        <ImportPanel office={office} onDone={(r) => { reload(); if (r.drafts.length === 1) open(r.drafts[0]); else setView("list"); }} />
      )}

      {view === "wizard" && options && (
        <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="grid min-w-0 content-start gap-3">
            <ol className="flex flex-wrap gap-1.5" aria-label={t("builder.steps")} data-testid="builder-steps">
              {STEPS.map((s) => (
                <li key={s}><button type="button" data-testid={`builder-step-${s}`} aria-current={s === step ? "step" : undefined} disabled={!!draft && !draft.can_edit && s !== "review"}
                  onClick={() => (draft?.can_edit || !draft ? void go(s) : setStep(s))}
                  className={`rounded-full border px-3 py-1 text-[12px] font-semibold ${s === step ? "border-accent bg-accent-soft/50 text-accent" : "border-line text-mute hover:text-ink"}`}>{t(`builder.step.${s}`)}</button></li>
              ))}
            </ol>
            <p className="text-[12px] text-mute">{t("builder.step.n", { n: stepIndex(step) + 1, total: STEPS.length })}</p>
            <StepBody hi={hi} step={step} spec={spec} setSpec={setSpec} options={options} members={members} draft={draft} leads={leads} locale={locale}
              busy={busy} onFinish={() => decide("finish", (d) => agentBuilderApi.finish(d.id), t("builder.created"))}
              onPropose={() => decide("propose", (d) => agentBuilderApi.propose(d.id), t("builder.sent"))}
              onApprove={() => decide("approve", (d) => agentBuilderApi.approve(d.id), t("builder.created"))}
              onReject={(note) => decide("reject", (d) => agentBuilderApi.reject(d.id, note), t("builder.rejected"))} />
            {(!draft || draft.can_edit) && (
              <div className="flex flex-wrap gap-2">
                {step !== "what" && <button type="button" className={btnGhost} onClick={() => void go(prevStep(step))}>{t("builder.back")}</button>}
                {step !== "review" && <button type="button" data-testid="builder-next" disabled={busy === "save" || stepMissing(step, spec).length > 0} className={btnPrimary} onClick={() => void go(nextStep(step))}>{t("builder.next")}</button>}
                <button type="button" data-testid="builder-save" disabled={busy === "save"} className={btnGhost} onClick={() => void save().then((d) => d && setNotice(t("builder.saved")))}>{t("builder.save")}</button>
              </div>
            )}
            {step === "what" && stepMissing(step, spec).length > 0 && <p className="text-[12px] text-mute">{stepMissing(step, spec).map((k) => t(k)).join(" · ")}</p>}
          </div>
          <PreviewPanel draft={draft} office={office} spec={spec} onSave={save} limit={options.limits.previews} />
        </div>
      )}
    </div>
  );
}

function Label({ text, hint, children }: { text: string; hint?: string; children: React.ReactNode }) {
  return <label className="grid gap-1 text-[12px] font-semibold">{text}{children}{hint && <span className="text-[11.5px] font-normal text-mute">{hint}</span>}</label>;
}

function StepBody({ hi, step, spec, setSpec, options, members, draft, leads, locale, busy, onFinish, onPropose, onApprove, onReject }: {
  hi: (name: string) => string; step: Step; spec: Spec; setSpec: (s: Spec) => void; options: Options; members: PersonRef[]; draft: Draft | null; leads: boolean; locale: string; busy: string;
  onFinish: () => void; onPropose: () => void; onApprove: () => void; onReject: (note: string) => void;
}) {
  const { t } = useT();
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState("");
  const L = options.limits;
  const locked = !!draft && !draft.can_edit;
  const lv = useMemo(() => levelsUpTo(options.ceiling.max_level), [options.ceiling.max_level]);
  const set = (p: Partial<Spec>) => setSpec({ ...spec, ...p });
  const tplTitle = (x: Options["templates"][number]) => (x.title as Record<string, string>)[locale] || x.title.es;

  if (step === "what") return (
    <div className="grid gap-3" data-testid="builder-what">
      <Label text={t("builder.f.name")}><input data-testid="builder-name" disabled={locked} maxLength={L.name} value={spec.name} onChange={(e) => set({ name: e.target.value })} className={`${field} ${hi("name")}`} /></Label>
      <Label text={t("builder.f.title")}><input disabled={locked} maxLength={L.title} value={spec.title} onChange={(e) => set({ title: e.target.value })} className={`${field} ${hi("title")}`} /></Label>
      <Label text={t("builder.f.purpose")} hint={t("builder.f.purpose.hint")}><textarea data-testid="builder-purpose" disabled={locked} rows={2} maxLength={L.purpose} value={spec.purpose} onChange={(e) => set({ purpose: e.target.value })} className={`${field} ${hi("purpose")}`} /></Label>
      <Label text={t("builder.f.instructions")} hint={t("builder.f.instructions.hint")}><textarea data-testid="builder-instructions" disabled={locked} rows={7} maxLength={L.instructions} value={spec.instructions} onChange={(e) => set({ instructions: e.target.value })} className={`${field} ${hi("instructions")}`} /></Label>
      <Label text={t("builder.f.role")}>
        <select disabled={locked} value={spec.template_id} onChange={(e) => set({ template_id: e.target.value })} className={field}>
          <option value="">{t("builder.f.role.default")}</option>
          {options.templates.map((x) => <option key={x.id} value={x.id}>{tplTitle(x)}</option>)}
        </select>
      </Label>
      {draft && blockingFindings(draft.findings).length > 0 && <Findings draft={draft} />}
    </div>
  );

  if (step === "examples") return (
    <div className="grid gap-2" data-testid="builder-examples">
      <p className="text-[12px] font-semibold">{t("builder.f.starters")}</p>
      <p className="text-[11.5px] text-mute">{t("builder.f.starters.hint")}</p>
      {spec.starters.map((s, i) => (
        <div key={i} className="flex gap-2">
          <input disabled={locked} maxLength={L.starter} value={s} aria-label={t("builder.f.starters")} onChange={(e) => setSpec(setStarter(spec, i, e.target.value, L.starters))} className={field} />
          <button type="button" disabled={locked} className={btnGhost} onClick={() => setSpec(removeStarter(spec, i))}>{t("builder.starter.remove")}</button>
        </div>
      ))}
      {spec.starters.length < L.starters && <div><button type="button" data-testid="builder-starter-add" disabled={locked} className={btnGhost} onClick={() => setSpec(setStarter(spec, spec.starters.length, ""))}>{t("builder.starter.add")}</button></div>}
    </div>
  );

  if (step === "sources") return (
    <div className="grid gap-2" data-testid="builder-sources">
      <p className="text-[12px] font-semibold">{t("builder.f.folders")}</p>
      <p className="text-[11.5px] text-mute">{t("builder.f.folders.hint")}</p>
      {options.folders.length === 0 && <p className="text-[13px] text-mute">{t("builder.folders.none")}</p>}
      {options.folders.map((f) => (
        <label key={f.id} className="flex items-center gap-2 text-[13px]"><input type="checkbox" disabled={locked} checked={spec.folders.includes(f.id)} onChange={() => setSpec(toggleFolder(spec, f.id))} />{f.name}</label>
      ))}
    </div>
  );

  if (step === "tools") return (
    <div className="grid gap-2" data-testid="builder-tools">
      <p className="text-[12px] font-semibold">{t("builder.f.tools")}</p>
      <p className="text-[11.5px] text-mute">{t("builder.f.tools.hint")}</p>
      {!leads && <p className="text-[11.5px] text-mute">{t("builder.tools.employeeNote")}</p>}
      {options.tools.length === 0 && <p className="text-[13px] text-mute" data-testid="builder-tools-none">{t("builder.tools.none")}</p>}
      {toolGroups(options.tools).map((g) => (
        <fieldset key={g.cls} className="grid gap-1 rounded-md border border-line p-2">
          <legend className="px-1 text-[11.5px] font-semibold text-mute">{t(classKey(g.cls))}</legend>
          {g.tools.map((x) => (
            <label key={`${x.connection_id}|${x.capability}`} className="flex items-center gap-2 text-[13px]">
              <input type="checkbox" disabled={locked} checked={hasTool(spec, x)} onChange={() => setSpec(toggleTool(spec, x))} />{readableName(x.label, locale)}
              {isElevated(x.class) && <span className="rounded border border-amber-300 bg-amber-50 px-1.5 text-[10.5px] font-semibold text-amber-800">{t("builder.tool.asksApproval")}</span>}
            </label>
          ))}
        </fieldset>
      ))}
    </div>
  );

  if (step === "autonomy") return (
    <div className="grid gap-2" data-testid="builder-autonomy">
      <p className="text-[12px] font-semibold">{t("builder.f.level")}</p>
      <label className="flex items-center gap-2 text-[13px]"><input type="radio" name="level" disabled={locked} checked={spec.level === ""} onChange={() => set({ level: "" })} />{t(levelKey(""))}</label>
      {lv.map((l) => <label key={l} className="flex items-center gap-2 text-[13px]"><input type="radio" name="level" disabled={locked} checked={spec.level === l} onChange={() => set({ level: l })} />{t(levelKey(l))}</label>)}
      <p className="text-[11.5px] text-mute">{t("builder.level.ceiling", { level: t(levelKey(lv[lv.length - 1] ?? "approve_each")) })}</p>
      <p className="text-[11.5px] text-mute">{t("builder.autonomy.note")}</p>
    </div>
  );

  if (step === "who") return (
    <div className="grid gap-2" data-testid="builder-who">
      <p className="text-[12px] font-semibold">{t("builder.f.audience")}</p>
      <label className="flex items-center gap-2 text-[13px]"><input type="radio" name="aud" disabled={locked} checked={spec.audience.mode === "department"} onChange={() => set({ audience: { mode: "department" } })} />{t("builder.aud.department")}</label>
      <label className="flex items-center gap-2 text-[13px]"><input type="radio" name="aud" disabled={locked || members.length === 0} checked={spec.audience.mode === "people"} onChange={() => set({ audience: { mode: "people", people: [] } })} />{t("builder.aud.people")}</label>
      {spec.audience.mode === "people" && members.map((m) => (
        <label key={m.user_id} className="ml-5 flex items-center gap-2 text-[13px]"><input type="checkbox" disabled={locked} checked={(spec.audience.people ?? []).includes(m.user_id)} onChange={() => setSpec(togglePerson(spec, m.user_id))} />{m.name}</label>
      ))}
    </div>
  );

  // review
  const problems = draft ? problemKeys(draft.problems) : [];
  const blocked = !!draft && draft.blocked;
  const miss = firstIncomplete(spec);
  return (
    <div className="grid gap-3" data-testid="builder-review">
      <h3 className="text-[14px] font-semibold">{t("builder.review.title")}</h3>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12.5px]">
        <dt className="text-mute">{t("builder.f.name")}</dt><dd>{spec.name || "–"}</dd>
        <dt className="text-mute">{t("builder.f.purpose")}</dt><dd>{spec.purpose || "–"}</dd>
        <dt className="text-mute">{t("builder.f.starters")}</dt><dd>{spec.starters.length}</dd>
        <dt className="text-mute">{t("builder.f.folders")}</dt><dd>{spec.folders.length}</dd>
        <dt className="text-mute">{t("builder.f.tools")}</dt><dd>{spec.tools.length}</dd>
        <dt className="text-mute">{t("builder.f.level")}</dt><dd>{t(levelKey(spec.level))}</dd>
        <dt className="text-mute">{t("builder.f.audience")}</dt><dd>{t(spec.audience.mode === "people" ? "builder.aud.people" : "builder.aud.department")}</dd>
      </dl>
      {draft && draft.findings.length > 0 && <Findings draft={draft} />}
      {draft?.status === "created" && <p className="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-[13px] font-semibold text-emerald-800" data-testid="builder-created">{t("builder.created")}
        {draft.agent_id && <> <Link href={`/agents/${encodeURIComponent(draft.agent_id)}`} className="underline">{t("builder.created.open")}</Link></>}</p>}
      {draft?.status === "proposed" && !draft.can_decide && <p className="text-[13px] text-ink2" data-testid="builder-waiting">{t("builder.waiting")}</p>}
      {draft?.status === "rejected" && draft.note && <p className="text-[13px] text-red-700">{t("builder.rejected.note", { note: draft.note })}</p>}
      {problems.length > 0 && draft?.status !== "created" && (
        <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-900" data-testid="builder-problems">
          <div className="font-semibold">{t("builder.review.problems")}</div>
          <ul className="list-disc pl-4">{problems.map((k) => <li key={k}>{t(k)}</li>)}</ul>
        </div>
      )}
      {draft && problems.length === 0 && !blocked && draft.status !== "created" && <p className="text-[13px] font-semibold text-emerald-800">{t("builder.review.ok")}</p>}
      {miss && !draft && <p className="text-[12px] text-mute">{t("builder.review.saveFirst")}</p>}
      <div className="flex flex-wrap gap-2">
        {draft?.can_finish && <button type="button" data-testid="builder-finish" disabled={busy === "finish" || problems.length > 0 || blocked} className={btnPrimary} onClick={onFinish}>{t("builder.create")}</button>}
        {draft?.can_propose && !draft.can_finish && <button type="button" data-testid="builder-propose" disabled={busy === "propose" || problems.length > 0 || blocked} className={btnPrimary} onClick={onPropose}>{t("builder.send")}</button>}
        {draft?.can_propose && draft.can_finish && <button type="button" data-testid="builder-propose" disabled={busy === "propose" || problems.length > 0 || blocked} className={btnGhost} onClick={onPropose}>{t("builder.send.other")}</button>}
        {draft?.can_decide && <button type="button" data-testid="builder-approve" disabled={busy === "approve" || problems.length > 0 || blocked} className={btnPrimary} onClick={onApprove}>{t("builder.approve")}</button>}
        {draft?.can_decide && <button type="button" data-testid="builder-reject" className={btnGhost} onClick={() => setRejecting((v) => !v)}>{t("builder.reject")}</button>}
      </div>
      {rejecting && draft?.can_decide && (
        <div className="grid gap-2" data-testid="builder-reject-panel">
          <Label text={t("builder.reject.note")}><textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} className={field} /></Label>
          <div><button type="button" disabled={busy === "reject"} className={btnPrimary} onClick={() => onReject(note)}>{t("builder.reject.send")}</button></div>
        </div>
      )}
    </div>
  );
}

function Findings({ draft }: { draft: Draft }) {
  const { t } = useT();
  const block = blockingFindings(draft.findings).length > 0;
  return (
    <div role="status" data-testid="builder-findings" className={`rounded-md border px-3 py-2 text-[12.5px] ${block ? "border-red-300 bg-red-50 text-red-800" : "border-amber-300 bg-amber-50 text-amber-900"}`}>
      <div className="font-semibold">{t("builder.findings.title")}</div>
      {block && <p>{t("builder.findings.block")}</p>}
      <ul className="list-disc pl-4">{[...new Set(draft.findings.map((f) => f.code))].map((c) => <li key={c}>{t(findingKey(c))}</li>)}</ul>
    </div>
  );
}

function PreviewPanel({ draft, office, spec, onSave, limit }: { draft: Draft | null; office: string; spec: Spec; onSave: () => Promise<Draft | null>; limit: number }) {
  const { t, locale } = useT();
  const [prompt, setPrompt] = useState("");
  const [out, setOut] = useState<{ output: string; would_use: string[]; left: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const starter = spec.starters.find((s) => s.trim());
  const ready = !!(spec.name.trim() && spec.instructions.trim());
  const run = async () => {
    setBusy(true); setErr(""); setOut(null);
    try {
      const d = draft ?? (await onSave());
      if (!d) return;
      const r = await agentBuilderApi.preview(d.id, prompt);
      setOut({ output: r.output, would_use: r.would_use ?? [], left: r.previews_left });
    } catch (e) { setErr(t(errKey(e))); } finally { setBusy(false); }
  };
  void office;
  return (
    <aside className="grid content-start gap-2 rounded-[10px] border border-accent/30 bg-accent-soft/30 p-3" data-testid="builder-preview" aria-label={t("builder.preview.title")}>
      <h3 className="text-[13px] font-semibold">{t("builder.preview.title")}</h3>
      <p className="text-[11.5px] text-mute">{t("builder.preview.hint")}</p>
      <textarea data-testid="builder-preview-prompt" rows={3} maxLength={2000} value={prompt} placeholder={starter || t("builder.preview.placeholder")} onChange={(e) => setPrompt(e.target.value)} className={field} />
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" data-testid="builder-preview-run" disabled={busy || !ready || !(prompt.trim() || starter)} className={btnPrimary} onClick={() => { if (!prompt.trim() && starter) setPrompt(starter); void run(); }}>{busy ? t("builder.preview.running") : t("builder.preview.run")}</button>
        {out && <span className="text-[11.5px] text-mute">{t("builder.preview.left", { n: out.left })}</span>}
        {!out && draft && <span className="text-[11.5px] text-mute">{t("builder.preview.left", { n: Math.max(0, limit - draft.previews) })}</span>}
      </div>
      {!ready && <p className="text-[11.5px] text-mute">{t("builder.preview.need")}</p>}
      {err && <p role="alert" className="text-[12px] font-semibold text-red-700">{err}</p>}
      {out && (
        <div className="grid gap-1.5 rounded-md border border-line bg-panel p-2" data-testid="builder-preview-out">
          <p className="whitespace-pre-wrap text-[13px] text-ink">{out.output}</p>
          {out.would_use.length > 0 && <p className="text-[11.5px] text-mute">{t("builder.preview.wouldUse", { tools: out.would_use.map((u) => readableName(u, locale)).join(", ") })}</p>}
        </div>
      )}
    </aside>
  );
}

function ImportPanel({ office, onDone }: { office: string; onDone: (r: ImportResult) => void }) {
  const { t } = useT();
  const [format, setFormat] = useState<ImportFormat>("auto");
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const pick = (f: File | null) => {
    setFile(f); setErr(""); setResult(null);
    if (!f) { setProblem(""); return; }
    const p = importFileProblem(f);
    setProblem(p ? t(p) : "");
    if (!p) setFormat(formatFromName(f.name));
  };
  const send = async () => {
    if (!file || problem) return;
    setBusy(true); setErr("");
    try { setResult(await agentBuilderApi.importFile(office, format, file)); } catch (e) { setErr(t(errKey(e))); } finally { setBusy(false); }
  };
  return (
    <section className="grid gap-3" data-testid="builder-import" aria-label={t("builder.import.title")}>
      <h2 className="text-[14px] font-semibold">{t("builder.import.title")} <ConceptHelp id="agentImport" className="ml-1.5" /></h2>
      <p className="max-w-2xl text-[13px] text-mute">{t("builder.import.intro")}</p>
      <Label text={t("builder.import.format")}>
        <select data-testid="builder-import-format" value={format} onChange={(e) => setFormat(e.target.value as ImportFormat)} className={field}>
          {IMPORT_FORMATS.map((f) => <option key={f} value={f}>{t(`builder.import.format.${f}`)}</option>)}
        </select>
      </Label>
      <Label text={t("builder.import.file")} hint={t("builder.import.big", { mb: IMPORT_MAX_BYTES / 1024 / 1024, n: IMPORT_MAX_AGENTS })}>
        <input data-testid="builder-import-file" type="file" accept=".json,.csv,.md,.markdown,.txt,.yaml,.yml" onChange={(e) => pick(e.target.files?.[0] ?? null)} className="text-[13px] font-normal" />
      </Label>
      {problem && <p role="alert" className="text-[12.5px] font-semibold text-red-700">{problem}</p>}
      {err && <p role="alert" data-testid="builder-import-error" className="text-[12.5px] font-semibold text-red-700">{err}</p>}
      <div><button type="button" data-testid="builder-import-run" disabled={busy || !file || !!problem} className={btnPrimary} onClick={() => void send()}>{t("builder.import.run")}</button></div>
      {result && <ImportReport result={result} onOpen={() => onDone(result)} />}
    </section>
  );
}

function ImportReport({ result, onOpen }: { result: ImportResult; onOpen: () => void }) {
  const { t, locale } = useT();
  return (
    <div className="grid gap-3" data-testid="builder-import-report">
      <p className="text-[13px] font-semibold text-emerald-800">{t("builder.import.done", { n: result.drafts.length })}</p>
      <p className="text-[12.5px] text-mute">{t("builder.import.mapped")}</p>
      {result.drafts.map((d) => {
        const lines = unmappedLines(d.unmapped), prog = knowledgeProgress(d);
        return (
          <div key={d.id} className="grid gap-2 rounded-[10px] border border-line bg-panel p-3" data-testid={`builder-import-draft-${d.id}`}>
            <div className="text-[14px] font-semibold">{d.spec.name || t("builder.untitled")}</div>
            {d.blocked && <Findings draft={d} />}
            {prog.total > 0 && (
              <div data-testid="builder-import-knowledge">
                <div className="text-[12px] font-semibold">{t("builder.import.knowledge")} ({prog.done}/{prog.total})</div>
                <p className="text-[11.5px] text-mute">{t("builder.import.knowledge.hint")}</p>
                <ul className="list-disc pl-4 text-[12.5px]">{d.knowledge.map((k) => <li key={k.name}>{k.name}</li>)}</ul>
              </div>
            )}
            {d.proposed_connections.length > 0 && (
              <div data-testid="builder-import-proposed">
                <div className="text-[12px] font-semibold">{t("builder.import.proposed")}</div>
                <p className="text-[11.5px] text-mute">{t("builder.import.proposed.hint")}</p>
                <ul className="grid gap-0.5 text-[12.5px]">{d.proposed_connections.map((p, i) => (
                  <li key={i} className="flex flex-wrap items-center gap-2"><span>{readableName(p.name, locale)}</span>{p.risk && <span className="rounded border border-line px-1.5 text-[10.5px] font-semibold">{t(classKey(p.risk))}</span>}<span className="text-[11px] text-mute">{t("builder.proposed.status")}</span></li>
                ))}</ul>
              </div>
            )}
            {lines.length > 0 && (
              <div data-testid="builder-import-unmapped">
                <div className="text-[12px] font-semibold">{t("builder.import.unmapped")}</div>
                <ul className="list-disc pl-4 text-[12.5px]">{lines.map((l) => <li key={l.code}>{t(l.key)}{l.count > 1 ? ` (${l.count})` : ""}</li>)}</ul>
              </div>
            )}
          </div>
        );
      })}
      <div><button type="button" data-testid="builder-import-open-draft" className={btnPrimary} onClick={onOpen}>{t("builder.import.open")}</button></div>
    </div>
  );
}

void codeKey;
