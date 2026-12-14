"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { structureApi } from "@/lib/structureApi";
import {
  emptyTeam, isLastLead, isTeamLead, lendableAgents, nameOf, sortTeams, teamDaysLeft, teamExtendProblem, teamProblem,
  type TeamDraft, type TeamNote, type TeamView,
} from "@/lib/structureLogic";
import { useSession } from "@/lib/session";
import { ErrorNote } from "../ui/ErrorNote";
import { Btn, Empty, Loading, timeAgo } from "../ui";
import { field, Labeled, useToday } from "./parts";

type Dir = { people: { id: string; name: string }[]; agents: { id: string; name: string }[] };

/**
 * «Equipos de proyecto»: people from different departments who work together for a time, with the agents their leaders
 * lend them and a memory of their own. The team ends on its date (the access and the lent agents go with it).
 */
export function TeamsPanel({ dir }: { dir: Dir }) {
  const { t } = useT();
  const me = useSession((s) => s.user?.id) ?? "";
  const [teams, setTeams] = useState<TeamView[] | null>(null);
  const [offices, setOffices] = useState<OfficeView[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [creating, setCreating] = useState(false);
  const [open, setOpen] = useState("");
  const load = useCallback(async () => {
    try { setTeams(await structureApi.teams()); setErr(null); } catch (e) { setErr(e); setTeams((x) => x ?? []); }
  }, []);
  useEffect(() => { void load(); officesApi.list().then((r) => setOffices(r.offices)).catch(() => undefined); }, [load]);
  const lendable = useMemo(() => lendableAgents(offices, dir.agents), [offices, dir.agents]);
  const sorted = useMemo(() => sortTeams(teams ?? []), [teams]);
  return (
    <div data-testid="project-teams" className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="max-w-2xl text-[12.5px] text-mute">{t("pteam.body")}</p>
        {!creating && <Btn kind="primary" data-testid="pteam-new" onClick={() => setCreating(true)}>{t("pteam.new")}</Btn>}
      </div>
      <ErrorNote err={err} onRetry={() => void load()} />
      {creating && <CreateForm dir={dir} me={me} lendable={lendable} onCancel={() => setCreating(false)} onDone={(id, e) => { setCreating(false); setOpen(id); setErr(e ?? null); void load(); }} />}
      {teams === null && <Loading />}
      {teams !== null && teams.length === 0 && !creating && !err && <Empty>{t("pteam.empty")}</Empty>}
      <ul className="space-y-2">
        {sorted.map((tm) => (
          <TeamCard key={tm.id} team={tm} dir={dir} me={me} lendable={lendable} open={open === tm.id} onToggle={() => setOpen(open === tm.id ? "" : tm.id)} onChanged={load} />
        ))}
      </ul>
    </div>
  );
}

function CreateForm({ dir, me, lendable, onCancel, onDone }: { dir: Dir; me: string; lendable: { id: string; name: string }[]; onCancel: () => void; onDone: (id: string, err?: unknown) => void }) {
  const { t } = useT();
  const today = useToday();
  const [d, setD] = useState<TeamDraft>(emptyTeam);
  const [problem, setProblem] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (k: "members" | "agents", id: string) => setD({ ...d, [k]: d[k].includes(id) ? d[k].filter((x) => x !== id) : [...d[k], id] });
  const create = async () => {
    const p = teamProblem(d, today);
    setProblem(p);
    if (p) return;
    setBusy(true); setErr(null);
    let id = "";
    try {
      const tm = await structureApi.createTeam({ name: d.name.trim(), description: d.description.trim(), ends_at: d.ends_at });
      id = tm.id;
    } catch (e) { setErr(e); setBusy(false); return; }
    // the team exists: its people and lent agents are added one by one; whatever fails is reported, the rest stays
    let failed: unknown = null;
    for (const u of d.members) { try { await structureApi.addTeamMember(id, u, "member"); } catch (e) { failed = e; } }
    for (const a of d.agents) { try { await structureApi.lendAgent(id, a); } catch (e) { failed = e; } }
    setBusy(false);
    onDone(id, failed ?? undefined); // the team exists either way: it opens, and what could not be added is told
  };
  return (
    <div data-testid="pteam-form" className="space-y-3 rounded-xl border border-line bg-panel2 p-3">
      <h3 className="text-sm font-semibold text-ink">{t("pteam.create.title")} <ConceptHelp id="projectTeam" className="ml-1.5" /></h3>
      <div className="grid gap-2 sm:grid-cols-2">
        <Labeled label={t("pteam.name")}><input data-testid="pteam-name" value={d.name} maxLength={120} onChange={(e) => setD({ ...d, name: e.target.value })} className={field} /></Labeled>
        <Labeled label={t("pteam.ends")} hint={t("pteam.endsHint")}><input data-testid="pteam-ends" type="date" min={today} value={d.ends_at} onChange={(e) => setD({ ...d, ends_at: e.target.value })} className={field} /></Labeled>
      </div>
      <Labeled label={t("pteam.desc")}><textarea data-testid="pteam-desc" rows={2} maxLength={600} value={d.description} onChange={(e) => setD({ ...d, description: e.target.value })} className={field} /></Labeled>
      <Picker title={t("pteam.members")} hint={t("pteam.membersHint")} items={dir.people.filter((p) => p.id !== me)} chosen={d.members} onToggle={(id) => toggle("members", id)} testid="pteam-pick-people" />
      {lendable.length > 0 && <Picker title={t("pteam.agents")} hint={t("pteam.agentsHint")} items={lendable} chosen={d.agents} onToggle={(id) => toggle("agents", id)} testid="pteam-pick-agents" />}
      {problem && <p role="alert" data-testid="pteam-problem" className="text-[12px] font-medium text-err">{t(problem)}</p>}
      <ErrorNote err={err} />
      <div className="flex gap-2">
        <Btn kind="primary" disabled={busy} data-testid="pteam-create" onClick={() => void create()}>{t("pteam.create")}</Btn>
        <Btn disabled={busy} onClick={onCancel}>{t("struct.cancel")}</Btn>
      </div>
    </div>
  );
}

function Picker({ title, hint, items, chosen, onToggle, testid }: { title: string; hint: string; items: { id: string; name: string }[]; chosen: string[]; onToggle: (id: string) => void; testid: string }) {
  return (
    <fieldset data-testid={testid}>
      <legend className="text-[12px] font-medium text-ink2">{title}</legend>
      <p className="text-[11px] text-mute">{hint}</p>
      <div className="mt-1 flex max-h-40 flex-wrap gap-1.5 overflow-y-auto">
        {items.map((i) => (
          <label key={i.id} className={`flex min-h-8 cursor-pointer items-center gap-1.5 rounded-full border px-2.5 text-[12px] ${chosen.includes(i.id) ? "border-accent bg-accent/10 text-accent" : "border-line-strong bg-panel text-ink2"}`}>
            <input type="checkbox" className="sr-only" checked={chosen.includes(i.id)} onChange={() => onToggle(i.id)} />{i.name}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function TeamCard({ team, dir, me, lendable, open, onToggle, onChanged }: { team: TeamView; dir: Dir; me: string; lendable: { id: string; name: string }[]; open: boolean; onToggle: () => void; onChanged: () => void }) {
  const { t } = useT();
  const today = useToday();
  const lead = isTeamLead(team);
  const left = teamDaysLeft(team, today);
  return (
    <li data-testid={`pteam-${team.id}`} className="rounded-[10px] border border-line bg-panel p-3">
      <button type="button" onClick={onToggle} className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 text-left">
        <b className="text-[14px] text-ink">{team.name}</b>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${team.active ? "bg-ok/10 text-ok" : "bg-panel2 text-mute"}`}>
          {team.active ? t("pteam.active") : team.closed_at ? t("pteam.closed") : t("pteam.ended")}
        </span>
        {team.active && <span className={`text-[12px] ${left <= 7 ? "font-semibold text-warn" : "text-mute"}`}>{t("pteam.until", { date: team.ends_at.slice(0, 10) })}</span>}
        <span className="ml-auto text-[12px] text-mute">{t("pteam.counts", { people: team.members.length, agents: team.agents.length })}</span>
      </button>
      {team.description && <p className="mt-1 whitespace-pre-wrap break-words text-[12.5px] text-ink2 [overflow-wrap:anywhere]">{team.description}</p>}
      {open && <TeamSpace team={team} dir={dir} me={me} lead={lead} lendable={lendable} onChanged={onChanged} />}
    </li>
  );
}

/** The space of a team: its members, the agents lent to it, its memory and, for its leaders, the controls of its life. */
function TeamSpace({ team, dir, me, lead, lendable, onChanged }: { team: TeamView; dir: Dir; me: string; lead: boolean; lendable: { id: string; name: string }[]; onChanged: () => void }) {
  const { t } = useT();
  const today = useToday();
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [newUser, setNewUser] = useState("");
  const [newRole, setNewRole] = useState("member");
  const [newAgent, setNewAgent] = useState("");
  const [extendTo, setExtendTo] = useState("");
  const [problem, setProblem] = useState("");
  const [notes, setNotes] = useState<TeamNote[] | null>(null);
  const [text, setText] = useState("");
  const loadNotes = useCallback(async () => {
    try { setNotes(await structureApi.notes(team.id)); } catch (e) { setNotes([]); setErr(e); }
  }, [team.id]);
  useEffect(() => { void loadNotes(); }, [loadNotes]);
  const run = async (f: () => Promise<unknown>, after?: () => void) => {
    setBusy(true); setErr(null);
    try { await f(); after?.(); onChanged(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  const inTeam = new Set(team.members.map((m) => m.user_id));
  const lent = new Set(team.agents.map((a) => a.agent_id));
  const canAddMore = team.active && lead;
  return (
    <div className="mt-3 space-y-3 border-t border-line pt-3" data-testid={`pteam-space-${team.id}`}>
      <section>
        <h4 className="text-[12px] font-semibold uppercase tracking-wide text-mute">{t("pteam.members")}</h4>
        <ul className="mt-1 divide-y divide-line rounded-lg border border-line">
          {team.members.map((m) => (
            <li key={m.user_id} className="flex flex-wrap items-center gap-2 px-3 py-1.5 text-[12.5px]">
              <b className="text-ink">{nameOf(dir.people, m.user_id)}{m.user_id === me ? ` · ${t("members.you")}` : ""}</b>
              <span className="rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2">{t(m.role === "lead" ? "pteam.role.lead" : "pteam.role.member")}</span>
              {(m.user_id === me || lead) && (
                <span className="ml-auto">
                  {isLastLead(team, m.user_id) ? <span className="text-[11.5px] text-mute">{t("pteam.lastLead")}</span>
                    : <Btn disabled={busy} data-testid={`pteam-remove-${m.user_id}`} onClick={() => { if (m.user_id !== me || window.confirm(t("pteam.leaveConfirm", { name: team.name }))) void run(() => structureApi.removeTeamMember(team.id, m.user_id)); }}>{m.user_id === me ? t("pteam.leave") : t("pteam.remove")}</Btn>}
                </span>
              )}
            </li>
          ))}
        </ul>
        {canAddMore && (
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <Labeled label={t("pteam.addPerson")}>
              <select data-testid="pteam-add-user" value={newUser} onChange={(e) => setNewUser(e.target.value)} className={field}>
                <option value="">{t("pteam.pickPerson")}</option>
                {dir.people.filter((p) => !inTeam.has(p.id)).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </Labeled>
            <Labeled label={t("pteam.roleLabel")}>
              <select data-testid="pteam-add-role" value={newRole} onChange={(e) => setNewRole(e.target.value)} className={field}>
                <option value="member">{t("pteam.role.member")}</option>
                <option value="lead">{t("pteam.role.lead")}</option>
              </select>
            </Labeled>
            <Btn kind="primary" disabled={busy || !newUser} data-testid="pteam-add" onClick={() => void run(() => structureApi.addTeamMember(team.id, newUser, newRole), () => setNewUser(""))}>{t("pteam.add")}</Btn>
          </div>
        )}
      </section>

      <section>
        <h4 className="text-[12px] font-semibold uppercase tracking-wide text-mute">{t("pteam.agents")}</h4>
        {team.agents.length === 0 && <p className="mt-1 text-[12px] text-mute">{t("pteam.noAgents")}</p>}
        <ul className="mt-1 space-y-1">
          {team.agents.map((a) => (
            <li key={a.agent_id} className="flex items-center gap-2 text-[12.5px]">
              <span className="text-ink">{nameOf(dir.agents, a.agent_id)}</span>
              <span className="text-[11.5px] text-mute">{t("pteam.lentHint")}</span>
              {(lead || lendable.some((l) => l.id === a.agent_id)) && <Btn disabled={busy} className="ml-auto" data-testid={`pteam-recall-${a.agent_id}`} onClick={() => void run(() => structureApi.recallAgent(team.id, a.agent_id))}>{t("pteam.recall")}</Btn>}
            </li>
          ))}
        </ul>
        {canAddMore && lendable.filter((l) => !lent.has(l.id)).length > 0 && (
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <Labeled label={t("pteam.lend")}>
              <select data-testid="pteam-lend-agent" value={newAgent} onChange={(e) => setNewAgent(e.target.value)} className={field}>
                <option value="">{t("pteam.pickAgent")}</option>
                {lendable.filter((l) => !lent.has(l.id)).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </select>
            </Labeled>
            <Btn kind="primary" disabled={busy || !newAgent} data-testid="pteam-lend" onClick={() => void run(() => structureApi.lendAgent(team.id, newAgent), () => setNewAgent(""))}>{t("pteam.lendBtn")}</Btn>
          </div>
        )}
      </section>

      <section>
        <h4 className="text-[12px] font-semibold uppercase tracking-wide text-mute">{t("pteam.memory")}</h4>
        <p className="text-[11.5px] text-mute">{t("pteam.memoryHint")}</p>
        {notes === null && <Loading rows={1} />}
        {notes !== null && notes.length === 0 && <p className="mt-1 text-[12px] text-mute">{t("pteam.noNotes")}</p>}
        <ul className="mt-1 space-y-1.5">
          {(notes ?? []).map((n) => (
            <li key={n.id} className="rounded-lg bg-panel2 px-3 py-2 text-[12.5px] text-ink2">
              <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{n.text}</p>
              <p className="mt-0.5 text-[11px] text-mute">{n.created_by ? `${nameOf(dir.people, n.created_by)} · ` : ""}{timeAgo(n.created_at)}</p>
            </li>
          ))}
        </ul>
        {team.active && (
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <div className="min-w-0 flex-1"><Labeled label={t("pteam.newNote")}><textarea data-testid="pteam-note" rows={2} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} className={field} /></Labeled></div>
            <Btn disabled={busy || !text.trim()} data-testid="pteam-note-add" onClick={() => void run(async () => { await structureApi.addNote(team.id, text.trim()); setText(""); await loadNotes(); })}>{t("pteam.noteAdd")}</Btn>
          </div>
        )}
      </section>

      {lead && (
        <section className="rounded-lg border border-line bg-panel2 p-3">
          <h4 className="text-[12px] font-semibold uppercase tracking-wide text-mute">{t("pteam.life")}</h4>
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <Labeled label={t("pteam.extendTo")}><input data-testid="pteam-extend-date" type="date" min={today} value={extendTo} onChange={(e) => setExtendTo(e.target.value)} className={field} /></Labeled>
            <Btn disabled={busy} data-testid="pteam-extend" onClick={() => { const p = teamExtendProblem(team.ends_at, extendTo, today); setProblem(p); if (!p) void run(() => structureApi.extendTeam(team.id, extendTo), () => setExtendTo("")); }}>{t("pteam.extend")}</Btn>
            {team.active && <Btn kind="danger" disabled={busy} data-testid="pteam-close" onClick={() => { if (window.confirm(t("pteam.closeConfirm", { name: team.name }))) void run(() => structureApi.closeTeam(team.id)); }}>{t("pteam.close")}</Btn>}
          </div>
          {problem && <p role="alert" className="mt-1 text-[12px] font-medium text-err">{t(problem)}</p>}
        </section>
      )}
      <ErrorNote err={err} />
    </div>
  );
}
