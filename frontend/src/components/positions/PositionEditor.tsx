"use client";
import { useEffect, useMemo, useState } from "react";
import { api, type RoleTemplate } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { agentPositionApi, positionError, positionsApi, type PositionsView } from "@/lib/positions";
import {
  AUTONOMY_LEVELS, TONES, autonomyLabelKey, autonomyRank, clampLimits, clampToSuperior, exceeds, impactLines, isDirty, levelLabelKey, levelWithinCeiling, limitsDirty, limitsOver,
  parseCapacity, parseSpend, proposeFromSuperior, relativePath, superiorChoices, toggleSkill,
  type Change, type LibraryEntry, type Package, type Position,
} from "@/lib/positionsLogic";
import { MOVE_NONE, deleteNeedsDestination, destinationChosen, freePlaces, losesSomething, moveChoices, type DeleteImpact } from "@/lib/openPositionsLogic";
import { EMPTY_IMPACT, hasAgentImpact, impactSentence, readImpact, settingLabelKey, type AgentImpact } from "@/lib/overridesLogic";
import { Btn, Card } from "../ui";
import { FolderTreePicker } from "./FolderTreePicker";

const SEARCH_AT = 8;

/** The package of one position: name, who it reports to, skills, library; plus who holds it. Saving a cut for a
 * position that has subordinates first asks the server (dry run) what they would lose and waits for a confirmation. */
export function PositionEditor({ view, position, seed, onSaved, onClose }: {
  view: PositionsView; position: Position | null; seed?: { name: string; reports_to: string; skills: string[]; library: LibraryEntry[]; template: Position["template"] };
  onSaved: (id: string | null) => Promise<void>; onClose: () => void;
}) {
  const { t, locale } = useT();
  const canManage = view.can_manage;
  const init = position ?? seed ?? { name: "", reports_to: "", skills: [], library: [], template: "" as const };
  const [name, setName] = useState(init.name);
  const [reportsTo, setReportsTo] = useState(init.reports_to);
  const [skills, setSkills] = useState<string[]>(init.skills);
  const [library, setLibrary] = useState<LibraryEntry[]>(init.library);
  const [search, setSearch] = useState("");
  const [proposedFrom, setProposedFrom] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [impact, setImpact] = useState<Change[] | null>(null);
  // who follows the change and who keeps an own value (spec P6): shown before saving, together with what the subordinates lose
  const [agentImpact, setAgentImpact] = useState<AgentImpact>(EMPTY_IMPACT);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [pickAgent, setPickAgent] = useState("");
  const [moveTo, setMoveTo] = useState("");
  const [loss, setLoss] = useState<DeleteImpact | null>(null);
  // capacity, specialty and limits (spec P4): the server keeps them; what is left empty means "no limit of its own"
  const [capacityText, setCapacityText] = useState(position?.capacity ? String(position.capacity) : "");
  const [specialty, setSpecialty] = useState(position?.suggested_specialty ?? "");
  const [ceiling, setCeiling] = useState(position?.autonomy_ceiling ?? "");
  const [spendText, setSpendText] = useState(position?.spend_cap_usd ? String(position.spend_cap_usd) : "");
  const [defLevel, setDefLevel] = useState(position?.default_level ?? "");
  const [defTone, setDefTone] = useState(position?.default_tone ?? "");
  const [specialties, setSpecialties] = useState<RoleTemplate[]>([]);
  useEffect(() => {
    let live = true;
    api.roleTemplates(locale).then((r) => { if (live) setSpecialties(r); }).catch(() => { /* without the list the specialty stays as it is */ });
    return () => { live = false; };
  }, [locale]);

  const bounds = view.bounds;
  const sup = view.positions.find((p) => p.id === reportsTo) ?? null;
  const supPkg: Package | null = sup ? { skills: sup.skills, library: sup.library } : null;
  const draft = { name, reports_to: reportsTo, skills, library };
  const over = supPkg ? exceeds(supPkg, draft, bounds) : { skills: [], folders: [] };
  const capacity = parseCapacity(capacityText), spend = parseSpend(spendText);
  const lim = { capacity: capacity ?? 0, suggested_specialty: specialty, autonomy_ceiling: ceiling, spend_cap_usd: spend ?? 0, default_level: defLevel, default_tone: defTone };
  const limOver = limitsOver(sup, lim);
  const effCeiling = [ceiling, sup?.autonomy_ceiling ?? ""].filter(Boolean).sort((a, b) => autonomyRank(a) - autonomyRank(b))[0] ?? "";
  const holders = position ? view.agents.filter((a) => a.position_id === position.id).length : 0;
  const limitIssue = capacity === null ? "poslim.invalid.capacity" : spend === null ? "poslim.invalid.spend"
    : !levelWithinCeiling(defLevel, effCeiling) ? "poslim.invalid.startLevel"
    : capacity > 0 && holders > capacity ? "poslim.invalid.belowHolders" : "";
  const hasOver = over.skills.length > 0 || over.folders.length > 0 || limOver.ceiling || limOver.spend;
  const free = position ? freePlaces({ occupants: position.occupants ?? [], capacity: position.capacity }) : null;
  const skillName = (id: string) => view.skills.find((s) => s.id === id)?.name ?? id;
  const folderLabel = (path: string) => relativePath(path, bounds) || t("pos.lib.rootOffice", { name: view.office.name });
  const choices = useMemo(() => superiorChoices(view.positions, position?.id ?? null), [view.positions, position?.id]);

  // the skills one can tick: all of the department's, or only the superior's (plus what is ticked, so it can be unticked)
  const options = view.skills.filter((s) => !sup || sup.skills.includes(s.id) || skills.includes(s.id));
  const shown = options.filter((s) => !search.trim() || `${s.name} ${s.description}`.toLowerCase().includes(search.trim().toLowerCase()));

  const changeSuperior = (id: string) => {
    setReportsTo(id); setImpact(null); setSaved(false);
    const s = view.positions.find((p) => p.id === id);
    if (s && !position && !skills.length && !library.length) {
      const p = proposeFromSuperior({ skills: s.skills, library: s.library }, bounds);
      setLibrary(p.library); setSkills(p.skills); setProposedFrom(s.name);
    }
  };

  const body = () => ({ name: name.trim(), reports_to: reportsTo, skills, library, ...lim });
  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setError(""); setSaved(false);
    try { await fn(); } catch (e) { setError(positionError(e, t)); }
    setBusy(false);
  };

  const save = () => run(async () => {
    if (!position) {
      const created = await positionsApi.create(view.office.id, { ...body(), ...(init.template ? { template: init.template } : {}) });
      await onSaved(created.id);
      return;
    }
    const dry = await positionsApi.update(view.office.id, position.id, { ...body(), dry_run: true });
    const lines = impactLines(dry.impact);
    const ai = readImpact(dry.agent_impact);
    if (lines.length || hasAgentImpact(ai)) { setImpact(lines); setAgentImpact(ai); return; }
    await positionsApi.update(view.office.id, position.id, body());
    await onSaved(position.id); setSaved(true);
  });
  const confirmSave = () => run(async () => {
    if (!position) return;
    await positionsApi.update(view.office.id, position.id, body());
    setImpact(null); await onSaved(position.id); setSaved(true);
  });
  const remove = () => run(async () => {
    if (!position) return;
    await positionsApi.remove(view.office.id, position.id, { moveTo });
    await onSaved(null); onClose();
  });
  // choosing where the holders go: the server says what they would stop having before anything is deleted
  const chooseDestination = (v: string) => {
    setMoveTo(v); setLoss(null);
    if (!position || !destinationChosen(v)) return;
    void (async () => {
      try { setLoss((await positionsApi.remove(view.office.id, position.id, { moveTo: v, dryRun: true })).impact); }
      catch (e) { setError(positionError(e, t)); }
    })();
  };
  const assign = () => run(async () => { await agentPositionApi.set(pickAgent, position!.id); setPickAgent(""); await onSaved(position!.id); });
  const unseat = (agentId: string) => run(async () => { await agentPositionApi.clear(agentId); await onSaved(position!.id); });

  const occupants = position ? view.agents.filter((a) => a.position_id === position.id) : [];
  const assignable = position ? view.agents.filter((a) => a.position_id !== position.id) : [];
  const posName = (id: string) => view.positions.find((p) => p.id === id)?.name ?? "";
  const lossLevel = (l: string) => t(levelLabelKey(l as "read" | "edit" | "none" | "default"));
  const dirty = isDirty(position, draft) || (!!position && limitsDirty(position, lim));
  const ceilingLabel = (l: string) => (l ? t(autonomyLabelKey(l)) : t("poslim.ceiling.noneShort"));

  return (
    <Card title={position ? t("pos.ed.edit", { name: position.name }) : t("pos.ed.new")}
      right={<button type="button" onClick={onClose} className="text-[11.5px] text-mute hover:text-ink">{t("pos.cancel")}</button>}>
      <div data-testid="position-editor" className="space-y-5">
        <fieldset disabled={!canManage || busy} className="space-y-5 border-0 p-0">
          <label className="block">
            <span className="mb-1 block text-[12px] font-medium text-ink">{t("pos.name")}</span>
            <input data-testid="pos-name" value={name} maxLength={80} onChange={(e) => { setName(e.target.value); setSaved(false); }} placeholder={t("pos.name.ph")}
              className="min-h-10 w-full rounded-lg border border-line bg-panel px-3 text-[13px] text-ink outline-none focus:border-accent" />
          </label>

          <label className="block">
            <span className="mb-1 block text-[12px] font-medium text-ink">{t("pos.reportsTo")}</span>
            <select data-testid="pos-reports-to" value={reportsTo} onChange={(e) => changeSuperior(e.target.value)}
              className="min-h-10 w-full rounded-lg border border-line bg-panel px-2 text-[13px] text-ink outline-none focus:border-accent">
              <option value="">{t("pos.reportsNone")}</option>
              {choices.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <span className="mt-1 block text-[11.5px] leading-snug text-mute">{t("pos.rule")}</span>
            {proposedFrom && <span className="mt-1 block text-[11.5px] leading-snug text-accent">{t("pos.proposed", { name: proposedFrom })}</span>}
          </label>

          <section aria-labelledby="pos-skills-h">
            <h4 id="pos-skills-h" className="text-[12px] font-medium text-ink">{t("pos.skills.title")}</h4>
            <p className="mb-2 text-[11.5px] leading-snug text-mute">{t("pos.skills.help")}{sup ? ` ${t("pos.skills.limited", { name: sup.name })}` : ""}</p>
            {options.length > SEARCH_AT && (
              <input data-testid="pos-skill-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("pos.skills.search")} aria-label={t("pos.skills.search")}
                className="mb-2 min-h-9 w-full rounded-lg border border-line bg-panel px-3 text-[12.5px] outline-none focus:border-accent" />
            )}
            {!view.skills.length ? <p className="text-[12px] text-mute">{t("pos.skills.none")}</p>
              : sup && !options.length ? <p className="text-[12px] text-mute">{t("pos.skills.supNone", { name: sup.name })}</p>
              : !shown.length ? <p className="text-[12px] text-mute">{t("pos.skills.noMatch")}</p> : (
                <ul className="grid gap-1.5 sm:grid-cols-2">
                  {shown.map((s) => (
                    <li key={s.id}>
                      <label className="flex min-h-10 cursor-pointer items-start gap-2 rounded-lg border border-line px-2.5 py-2 hover:bg-panel2">
                        <input type="checkbox" data-testid={`pos-skill-${s.id}`} checked={skills.includes(s.id)} onChange={() => { setSkills(toggleSkill(skills, s.id)); setSaved(false); }} className="mt-0.5 accent-[#0A66C2]" />
                        <span className="min-w-0">
                          <span className="block break-words text-[12.5px] font-medium text-ink">{s.name}</span>
                          {s.description && <span className="block text-[11px] leading-snug text-mute">{s.description}</span>}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              )}
          </section>

          <section aria-labelledby="pos-lib-h">
            <h4 id="pos-lib-h" className="text-[12px] font-medium text-ink">{t("pos.lib.title")}</h4>
            <p className="mb-2 text-[11.5px] leading-snug text-mute">{t("pos.lib.help")}</p>
            <FolderTreePicker value={library} onChange={(l) => { setLibrary(l); setSaved(false); }} bounds={bounds} officeName={view.office.name} superior={supPkg} readOnly={!canManage} />
          </section>

          <section aria-labelledby="poslim-h" data-testid="pos-limits" className="space-y-3 border-t border-line pt-4">
            <div>
              <h4 id="poslim-h" className="text-[12px] font-medium text-ink">{t("poslim.title")}</h4>
              <p className="text-[11.5px] leading-snug text-mute">{t("poslim.help")}</p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block">
                <span className="mb-1 block text-[12px] font-medium text-ink">{t("poslim.capacity")}</span>
                <input data-testid="pos-capacity" inputMode="numeric" value={capacityText} maxLength={3} placeholder={t("poslim.capacity.ph")} onChange={(e) => { setCapacityText(e.target.value); setSaved(false); }}
                  className="min-h-10 w-full rounded-lg border border-line bg-panel px-3 text-[13px] text-ink outline-none focus:border-accent" />
                <span className="mt-1 block text-[11.5px] leading-snug text-mute">
                  {t("poslim.capacity.help")}{free !== null ? ` ${t("poslim.capacity.free", { n: String(free) })}` : ""}
                </span>
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] font-medium text-ink">{t("poslim.specialty")}</span>
                <select data-testid="pos-specialty" value={specialty} onChange={(e) => { setSpecialty(e.target.value); setSaved(false); }}
                  className="min-h-10 w-full rounded-lg border border-line bg-panel px-2 text-[13px] text-ink outline-none focus:border-accent">
                  <option value="">{t("poslim.specialty.none")}</option>
                  {specialties.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
                </select>
                <span className="mt-1 block text-[11.5px] leading-snug text-mute">{t("poslim.specialty.help")}</span>
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] font-medium text-ink">{t("poslim.ceiling")}</span>
                <select data-testid="pos-ceiling" value={ceiling} onChange={(e) => { setCeiling(e.target.value); setSaved(false); }}
                  className="min-h-10 w-full rounded-lg border border-line bg-panel px-2 text-[13px] text-ink outline-none focus:border-accent">
                  <option value="">{t("poslim.ceiling.none")}</option>
                  {AUTONOMY_LEVELS.map((l) => <option key={l} value={l}>{t(autonomyLabelKey(l))}</option>)}
                </select>
                <span className="mt-1 block text-[11.5px] leading-snug text-mute">{t("poslim.ceiling.help")}</span>
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] font-medium text-ink">{t("poslim.spend")}</span>
                <input data-testid="pos-spend" inputMode="decimal" value={spendText} maxLength={10} placeholder={t("poslim.spend.ph")} onChange={(e) => { setSpendText(e.target.value); setSaved(false); }}
                  className="min-h-10 w-full rounded-lg border border-line bg-panel px-3 text-[13px] text-ink outline-none focus:border-accent" />
                <span className="mt-1 block text-[11.5px] leading-snug text-mute">{t("poslim.spend.help")}</span>
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] font-medium text-ink">{t("poslim.startLevel")}</span>
                <select data-testid="pos-start-level" value={defLevel} onChange={(e) => { setDefLevel(e.target.value); setSaved(false); }}
                  className="min-h-10 w-full rounded-lg border border-line bg-panel px-2 text-[13px] text-ink outline-none focus:border-accent">
                  <option value="">{t("poslim.startLevel.none")}</option>
                  {AUTONOMY_LEVELS.map((l) => <option key={l} value={l}>{t(autonomyLabelKey(l))}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] font-medium text-ink">{t("poslim.startTone")}</span>
                <select data-testid="pos-start-tone" value={defTone} onChange={(e) => { setDefTone(e.target.value); setSaved(false); }}
                  className="min-h-10 w-full rounded-lg border border-line bg-panel px-2 text-[13px] text-ink outline-none focus:border-accent">
                  <option value="">{t("tone.inherit")}</option>
                  {TONES.map((x) => <option key={x} value={x}>{t(`tone.${x}`)}</option>)}
                </select>
              </label>
            </div>
            <p className="text-[11.5px] leading-snug text-mute">{t("poslim.start.help")}</p>
            <p className="text-[11.5px] leading-snug text-mute">{t("poslim.leaderNote")}</p>
            {limitIssue && <p role="alert" data-testid="pos-limit-issue" className="text-[12px] text-warn">{t(limitIssue, { n: String(holders) })}</p>}
          </section>
        </fieldset>

        {hasOver && sup && (
          <div role="alert" data-testid="pos-exceeds" className="rounded-[10px] border border-warn/40 bg-warn/10 px-3 py-2.5 text-[12px] text-ink">
            <p className="font-medium">{t("pos.exceeds.title", { name: sup.name })}</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-4">
              {over.skills.map((s) => <li key={s}>{t("pos.exceeds.skill", { name: skillName(s) })}</li>)}
              {over.folders.map((f) => <li key={f.path}>{t("pos.exceeds.folder", { path: folderLabel(f.path), level: lossLevel(f.level) })}</li>)}
              {limOver.ceiling && <li>{t("poslim.exceeds.ceiling", { level: ceilingLabel(ceiling), max: ceilingLabel(sup.autonomy_ceiling ?? "") })}</li>}
              {limOver.spend && <li>{t("poslim.exceeds.spend", { amount: String(spend ?? 0), max: String(sup.spend_cap_usd ?? 0) })}</li>}
            </ul>
            {canManage && <button type="button" data-testid="pos-clamp" onClick={() => {
              const c = clampToSuperior(supPkg!, draft, bounds); setSkills(c.skills); setLibrary(c.library);
              const l = clampLimits(sup, lim); setCeiling(l.autonomy_ceiling); setSpendText(l.spend_cap_usd ? String(l.spend_cap_usd) : "");
            }} className="mt-2 text-[12px] font-medium text-accent hover:underline">{t("pos.exceeds.fix")}</button>}
          </div>
        )}

        {impact && (
          <div role="alert" data-testid="pos-impact" className="rounded-[10px] border border-warn/40 bg-warn/10 px-3 py-2.5 text-[12px] text-ink">
            {hasAgentImpact(agentImpact) && (
              <div data-testid="pos-agent-impact">
                <p className="font-medium">{t("override.impact.title")}</p>
                <p className="mt-1" data-testid="pos-agent-impact-sentence">{impactSentence(agentImpact, t)}</p>
                <ul className="mt-1 list-disc pl-4 text-ink2">
                  {agentImpact.changing.slice(0, 8).map((c, i) => <li key={`c${i}${c.agent_id}`}>{t(c.reason === "limit" ? "override.impact.line.limit" : "override.impact.line.changing", { name: c.name, setting: t(settingLabelKey(c.setting)) })}</li>)}
                  {agentImpact.kept.slice(0, 8).map((k, i) => <li key={`k${i}${k.agent_id}`}>{t("override.impact.line.own", { name: k.name })}</li>)}
                </ul>
              </div>
            )}
            {impact.length > 0 && <p className={`font-medium ${hasAgentImpact(agentImpact) ? "mt-2" : ""}`}>{t("pos.impact.title")}</p>}
            <ul className="mt-1.5 space-y-1.5">
              {impact.map((c) => (
                <li key={c.position_id}>
                  <span className="font-medium">{c.name}</span>
                  <ul className="list-disc pl-4 text-ink2">
                    {c.skills_removed.length > 0 && <li>{t("pos.impact.skills", { list: c.skills_removed.map(skillName).join(", ") })}</li>}
                    {c.folders.map((f) => <li key={f.path}>{t("pos.impact.folder", { path: folderLabel(f.path), from: lossLevel(f.from), to: lossLevel(f.to) })}</li>)}
                    {c.ceiling_to !== undefined && c.ceiling_to !== c.ceiling_from && <li>{t("poslim.impact.ceiling", { from: ceilingLabel(c.ceiling_from ?? ""), to: ceilingLabel(c.ceiling_to) })}</li>}
                    {!!c.spend_to && <li>{t("poslim.impact.spend", { from: c.spend_from ? String(c.spend_from) : t("poslim.spend.noneShort"), to: String(c.spend_to) })}</li>}
                  </ul>
                </li>
              ))}
            </ul>
            <div className="mt-2.5 flex flex-wrap gap-2">
              <Btn kind="primary" data-testid="pos-impact-confirm" disabled={busy} onClick={confirmSave}>{t("pos.impact.confirm")}</Btn>
              <Btn onClick={() => setImpact(null)}>{t("pos.impact.back")}</Btn>
            </div>
          </div>
        )}

        {error && <p role="alert" data-testid="pos-error" className="rounded-lg bg-red-500/10 px-2.5 py-2 text-[12px] text-red-700">{error}</p>}

        {canManage && !impact && (
          <div className="flex flex-wrap items-center gap-2">
            <Btn kind="primary" data-testid="pos-save" disabled={busy || !name.trim() || hasOver || !!limitIssue || (!!position && !dirty)} onClick={save}>
              {busy ? t("pos.saving") : position ? t("pos.save") : t("pos.create")}
            </Btn>
            {saved && <span role="status" className="text-[12px] text-ok">{t("pos.saved")}</span>}
            {position && !confirmDelete && <button type="button" data-testid="pos-delete" onClick={() => setConfirmDelete(true)} className="ml-auto text-[12px] text-mute hover:text-err">{t("pos.delete")}</button>}
          </div>
        )}
        {confirmDelete && position && (
          <div role="alert" data-testid="pos-delete-box" className="rounded-[10px] border border-line px-3 py-2.5 text-[12px] text-ink">
            {deleteNeedsDestination(position) ? (
              <div className="space-y-2">
                <p>{t("posopen.delete.holders", { name: position.name, names: occupants.map((a) => a.name).join(", ") })}</p>
                <label className="grid gap-1 font-medium">
                  {t("posopen.delete.where")}
                  <select data-testid="pos-delete-move" value={moveTo} onChange={(e) => chooseDestination(e.target.value)} className="rounded-[10px] border border-line bg-panel px-2 py-1.5 text-[12.5px] font-normal">
                    <option value="" disabled>{t("posopen.delete.choose")}</option>
                    <option value={MOVE_NONE}>{t("posopen.delete.none")}</option>
                    {moveChoices(view.positions, position.id).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </label>
                {loss && (
                  <div data-testid="pos-delete-loss" className="rounded-[10px] bg-panel2 px-2.5 py-2">
                    {losesSomething(loss) ? (
                      <>
                        <p className="font-medium">{t("posopen.delete.lose")}</p>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-ink2">
                          {loss.skills_removed.length > 0 && <li>{t("pos.impact.skills", { list: loss.skills_removed.map(skillName).join(", ") })}</li>}
                          {loss.folders.map((f) => <li key={f.path}>{t("pos.impact.folder", { path: folderLabel(f.path), from: lossLevel(f.from), to: lossLevel(f.to) })}</li>)}
                        </ul>
                      </>
                    ) : <p>{t("posopen.delete.loseNothing")}</p>}
                  </div>
                )}
              </div>
            ) : <p>{t("pos.delete.ask", { name: position.name })}</p>}
            <div className="mt-2 flex gap-2">
              <Btn kind="danger" data-testid="pos-delete-yes" disabled={busy || (deleteNeedsDestination(position) && (!destinationChosen(moveTo) || !loss))} onClick={remove}>{t("pos.delete.yes")}</Btn>
              <Btn onClick={() => { setConfirmDelete(false); setMoveTo(""); setLoss(null); }}>{t("pos.cancel")}</Btn>
            </div>
          </div>
        )}

        <section aria-labelledby="pos-occ-h" className="border-t border-line pt-4">
          <h4 id="pos-occ-h" className="text-[12px] font-medium text-ink">{t("pos.occ.title")}</h4>
          <p className="mb-2 text-[11.5px] text-mute">{t("pos.occ.help")}</p>
          {!position ? <p className="text-[12px] text-mute">{t("pos.occ.unsaved")}</p> : (
            <>
              {occupants.length === 0 ? <p className="mb-2 text-[12px] text-mute">{t("pos.vacant")}</p> : (
                <ul className="mb-2 space-y-1">
                  {occupants.map((a) => (
                    <li key={a.id} className="flex items-center gap-2 rounded-lg bg-panel2 px-2.5 py-1.5 text-[12.5px]">
                      <span className="min-w-0 flex-1 truncate text-ink">{a.name}</span>
                      {canManage && <button type="button" disabled={busy} aria-label={t("pos.occ.remove", { name: a.name })} onClick={() => unseat(a.id)} className="text-[11.5px] text-mute hover:text-err">{t("pos.lib.remove")}</button>}
                    </li>
                  ))}
                </ul>
              )}
              {canManage && (assignable.length === 0 ? <p className="text-[12px] text-mute">{t("pos.occ.none")}</p> : (
                <div className="flex gap-2">
                  <select data-testid="pos-assign-select" aria-label={t("pos.occ.pick")} value={pickAgent} onChange={(e) => setPickAgent(e.target.value)}
                    className="min-h-9 min-w-0 flex-1 rounded-lg border border-line bg-panel px-2 text-[12.5px] outline-none focus:border-accent">
                    <option value="">{t("pos.occ.pick")}</option>
                    {assignable.map((a) => <option key={a.id} value={a.id}>{a.position_id ? t("pos.occ.moves", { name: a.name, position: posName(a.position_id) }) : a.name}</option>)}
                  </select>
                  <Btn kind="primary" data-testid="pos-assign" disabled={!pickAgent || busy} onClick={assign}>{t("pos.occ.assign")}</Btn>
                </div>
              ))}
            </>
          )}
        </section>
      </div>
    </Card>
  );
}
