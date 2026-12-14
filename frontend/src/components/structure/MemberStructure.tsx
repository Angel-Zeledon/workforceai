"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { structureApi } from "@/lib/structureApi";
import {
  affiliationProblem, draftOf, emptyAffiliation, isGuest, KINDS, kindKey, needsSponsor, profileBody, profileProblem, secondaryChoices,
  type Affiliation, type AffiliationDraft, type Profile, type ProfileDraft,
} from "@/lib/structureLogic";
import { ErrorNote } from "../ui/ErrorNote";
import { Btn } from "../ui";
import { Modal } from "../connections/shared";
import { AccessBadge, field, KindChip, Labeled, useToday } from "./parts";

export interface PersonRef { user_id: string; name: string; role?: string }

/**
 * The structure of one person on their card: the kind (employee, contractor, external, auditor) with its «acceso
 * hasta» badge, and the button that opens «Tipo de persona y departamentos» (kind, sponsor, end date and secondary
 * departments). The server checks every rule again and says who may do what.
 */
export function MemberStructure({ person, profile, people, canManage, onChanged }: { person: PersonRef; profile?: Profile; people: PersonRef[]; canManage: boolean; onChanged: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <KindChip p={profile} />
      <AccessBadge p={profile} />
      <Btn data-testid="member-structure" onClick={() => setOpen(true)}>{t("struct.open")}</Btn>
      {open && <StructureDialog person={person} profile={profile} people={people} canManage={canManage} onClose={() => setOpen(false)} onChanged={onChanged} />}
    </>
  );
}

function StructureDialog({ person, profile, people, canManage, onClose, onChanged }: { person: PersonRef; profile?: Profile; people: PersonRef[]; canManage: boolean; onClose: () => void; onChanged: () => void }) {
  const { t } = useT();
  const today = useToday();
  const [draft, setDraft] = useState<ProfileDraft>(() => draftOf(profile));
  const [err, setErr] = useState<unknown>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (f: () => Promise<unknown>, after?: () => void) => {
    setBusy(true); setErr(null);
    try { await f(); after?.(); onChanged(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  const saveKind = () => {
    const p = profileProblem(draft, person.user_id, today);
    setProblem(p);
    if (p) return;
    void run(() => structureApi.setProfile(person.user_id, profileBody(draft)));
  };
  const sponsors = people.filter((p) => p.user_id !== person.user_id);
  const guest = isGuest(draft.kind);
  return (
    <Modal onClose={onClose} testId="structure-dialog" wide>
      <h2 className="font-display text-lg font-semibold">{t("struct.title", { name: person.name })}</h2>
      {canManage && (
        <section className="mt-3 space-y-2 rounded-xl border border-line bg-panel2 p-3" data-testid="structure-kind">
          <h3 className="text-sm font-semibold">{t("struct.kind.title")} <ConceptHelp id="external" className="ml-1.5" /></h3>
          <p className="text-[11.5px] text-mute">{t("struct.kind.body")}</p>
          <div className="grid gap-2 sm:grid-cols-2">
            <Labeled label={t("struct.kind.label")}>
              <select data-testid="structure-kind-select" value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })} className={field}>
                {KINDS.map((k) => <option key={k} value={k}>{t(kindKey(k))}</option>)}
              </select>
            </Labeled>
            {needsSponsor(draft.kind) && (
              <Labeled label={t("struct.sponsor")} hint={t("struct.sponsorHint")}>
                <select data-testid="structure-sponsor" value={draft.sponsor_id} onChange={(e) => setDraft({ ...draft, sponsor_id: e.target.value })} className={field}>
                  <option value="">{t("struct.sponsorPick")}</option>
                  {sponsors.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}
                </select>
              </Labeled>
            )}
            {needsSponsor(draft.kind) && (
              <Labeled label={t("struct.company")}>
                <input data-testid="structure-company" value={draft.company} maxLength={160} onChange={(e) => setDraft({ ...draft, company: e.target.value })} className={field} />
              </Labeled>
            )}
            <Labeled label={needsSponsor(draft.kind) ? t("struct.endsRequired") : t("struct.endsOptional")} hint={needsSponsor(draft.kind) ? t("struct.endsHint") : undefined}>
              <input data-testid="structure-ends" type="date" min={today} value={draft.ends_at} onChange={(e) => setDraft({ ...draft, ends_at: e.target.value })} className={field} />
            </Labeled>
          </div>
          {guest && <p className="text-[11.5px] text-mute">{t("struct.guestNote")}</p>}
          {problem && <p role="alert" data-testid="structure-problem" className="text-[12px] font-medium text-err">{t(problem)}</p>}
          <div className="flex flex-wrap gap-2">
            <Btn kind="primary" disabled={busy} data-testid="structure-save" onClick={saveKind}>{t("struct.save")}</Btn>
            {profile && profile.kind !== "employee" && <Btn disabled={busy} data-testid="structure-reset" onClick={() => { setDraft(draftOf(null)); setProblem(""); void run(() => structureApi.removeProfile(person.user_id)); }}>{t("struct.reset")}</Btn>}
          </div>
        </section>
      )}
      <Departments person={person} guest={guest} canManage={canManage} onChanged={onChanged} />
      <div className="mt-3"><ErrorNote err={err} /></div>
      <div className="mt-4 flex justify-end"><Btn onClick={onClose}>{t("struct.close")}</Btn></div>
    </Modal>
  );
}

/** Matrix: the secondary departments of a person, with their role and optional end; add and remove. */
function Departments({ person, guest, canManage, onChanged }: { person: PersonRef; guest: boolean; canManage: boolean; onChanged: () => void }) {
  const { t } = useT();
  const today = useToday();
  const [offices, setOffices] = useState<OfficeView[]>([]);
  const [list, setList] = useState<Affiliation[] | null>(null);
  const [draft, setDraft] = useState<AffiliationDraft>(emptyAffiliation);
  const [problem, setProblem] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  // the person's own list is read by the people administrator; a leader who is not one only adds and ends
  const load = useCallback(async () => {
    if (!canManage) { setList([]); return; }
    try { setList(await structureApi.affiliations(person.user_id)); } catch (e) { setList([]); setErr(e); }
  }, [canManage, person.user_id]);
  useEffect(() => { void load(); officesApi.list().then((r) => setOffices(r.offices)).catch(() => undefined); }, [load]);

  const managed = useMemo(() => offices.filter((o) => o.can_manage), [offices]);
  const choices = useMemo(() => secondaryChoices(managed, "", list ?? []), [managed, list]);
  const nameOfOffice = (id: string) => offices.find((o) => o.id === id)?.path || offices.find((o) => o.id === id)?.name || "—";
  const run = async (f: () => Promise<unknown>) => {
    setBusy(true); setErr(null);
    try { await f(); await load(); onChanged(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  const add = () => {
    const p = affiliationProblem(draft, today, guest);
    setProblem(p);
    if (p) return;
    void run(async () => {
      await structureApi.setSecondary(person.user_id, draft.office_id, { role: draft.role, ...(draft.title.trim() ? { title: draft.title.trim() } : {}), ...(draft.ends_at ? { ends_at: draft.ends_at } : {}) });
      setDraft(emptyAffiliation());
    });
  };
  return (
    <section className="mt-3 space-y-2 rounded-xl border border-line p-3" data-testid="structure-departments">
      <h3 className="text-sm font-semibold">{t("struct.dept.title")}</h3>
      <p className="text-[11.5px] text-mute">{t("struct.dept.body")}</p>
      {list && list.length === 0 && canManage && <p className="text-[12px] text-mute">{t("struct.dept.none")}</p>}
      <ul className="divide-y divide-line rounded-lg border border-line">
        {(list ?? []).map((a) => (
          <li key={a.office_id} data-testid={`secondary-${a.office_id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-[12.5px]">
            <b className="text-ink">{nameOfOffice(a.office_id)}</b>
            <span className="rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2">{t(a.role === "lead" ? "struct.dept.lead" : "struct.dept.member")}</span>
            {a.title && <span className="text-mute">{a.title}</span>}
            {a.ends_at && <span className="text-mute">{t("struct.dept.until", { date: a.ends_at.slice(0, 10) })}</span>}
            {managed.some((o) => o.id === a.office_id) && <Btn kind="danger" disabled={busy} data-testid={`secondary-end-${a.office_id}`} className="ml-auto" onClick={() => void run(() => structureApi.endSecondary(person.user_id, a.office_id))}>{t("struct.dept.end")}</Btn>}
          </li>
        ))}
      </ul>
      {choices.length > 0 ? (
        <div className="space-y-2 border-t border-line pt-2">
          <div className="grid gap-2 sm:grid-cols-2">
            <Labeled label={t("struct.dept.office")}>
              <select data-testid="secondary-office" value={draft.office_id} onChange={(e) => setDraft({ ...draft, office_id: e.target.value })} className={field}>
                <option value="">{t("struct.dept.pick")}</option>
                {choices.map((o) => <option key={o.id} value={o.id}>{o.path || o.name}</option>)}
              </select>
            </Labeled>
            <Labeled label={t("struct.dept.role")}>
              <select data-testid="secondary-role" value={draft.role} onChange={(e) => setDraft({ ...draft, role: e.target.value as "member" | "lead" })} className={field}>
                <option value="member">{t("struct.dept.member")}</option>
                {!guest && <option value="lead">{t("struct.dept.lead")}</option>}
              </select>
            </Labeled>
            <Labeled label={t("struct.dept.title2")}>
              <input data-testid="secondary-title" value={draft.title} maxLength={120} onChange={(e) => setDraft({ ...draft, title: e.target.value })} className={field} placeholder={t("struct.dept.titleHint")} />
            </Labeled>
            <Labeled label={t("struct.dept.endsOptional")}>
              <input data-testid="secondary-ends" type="date" min={today} value={draft.ends_at} onChange={(e) => setDraft({ ...draft, ends_at: e.target.value })} className={field} />
            </Labeled>
          </div>
          {problem && <p role="alert" className="text-[12px] font-medium text-err">{t(problem)}</p>}
          <Btn kind="primary" disabled={busy} data-testid="secondary-add" onClick={add}>{t("struct.dept.add")}</Btn>
        </div>
      ) : (
        <p className="border-t border-line pt-2 text-[12px] text-mute">{t("struct.dept.noneToAdd")}</p>
      )}
      <ErrorNote err={err} />
    </section>
  );
}
