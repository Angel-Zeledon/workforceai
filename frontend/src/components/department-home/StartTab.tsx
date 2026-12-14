"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { deptStartApi } from "@/lib/deptStartApi";
import {
  progressPct, statusTone, unitKey, valueText,
  type ChampionBoard, type ChampionPeople, type PracticeState, type SuccessView, type TeamProgress,
} from "@/lib/deptStartLogic";
import { btnDanger, btnGhost, btnPrimary } from "../org/shared";

// «Arranque» tab of «Mi departamento» (backend/internal/api/dept_start.go): the department type, the team's progress in the
// first week, the practice data (one click to remove them), the success criteria and the champion with their board.
// The server decides who reads and changes each part; a part the server refuses is simply not drawn.

const card = "grid gap-2 rounded-[10px] border border-line bg-panel p-3";
const inputCls = "w-24 rounded-md border border-line-strong bg-panel px-2 py-1 text-[12.5px] text-ink outline-none focus:border-accent";

export function StartTab({ officeId, canManage }: { officeId: string; canManage: boolean }) {
  const { t } = useT();
  const [profile, setProfile] = useState<{ profession: string; options: string[] } | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => { deptStartApi.profile(officeId).then(setProfile).catch((e) => setErr(errorText(e))); }, [officeId]);
  useEffect(() => { setProfile(null); load(); }, [load]);

  if (err && !profile) return <p role="alert" className="text-[13px] font-semibold text-err" data-testid="start-error">{err}</p>;
  if (!profile) return <p className="text-[13px] text-mute">{t("simple.loading")}</p>;
  return (
    <div className="grid gap-4" data-testid="dept-start">
      <p className="text-[13px] text-mute">{t("ds.hint")}</p>
      <TypeCard officeId={officeId} profile={profile} canManage={canManage} onSaved={load} />
      {profile.profession && (
        <>
          <TeamCard officeId={officeId} />
          <PracticeCard officeId={officeId} />
          <SuccessCard officeId={officeId} />
          <ChampionCard officeId={officeId} />
        </>
      )}
    </div>
  );
}

function TypeCard({ officeId, profile, canManage, onSaved }: { officeId: string; profile: { profession: string; options: string[] }; canManage: boolean; onSaved: () => void }) {
  const { t } = useT();
  const [pick, setPick] = useState(profile.profession);
  const [err, setErr] = useState("");
  const save = async () => { setErr(""); try { await deptStartApi.setProfile(officeId, pick); onSaved(); } catch (e) { setErr(errorText(e)); } };
  return (
    <section className={card} data-testid="start-type">
      <h2 className="text-[14px] font-semibold text-ink">{t("ds.type.title")}</h2>
      {!profile.profession && <p className="text-[12.5px] text-mute">{t("ds.type.none")}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <select value={pick} disabled={!canManage} onChange={(e) => setPick(e.target.value)} data-testid="start-type-select" aria-label={t("ds.type.title")} className="rounded-md border border-line-strong bg-panel px-2 py-1.5 text-[13px]">
          <option value="" />
          {profile.options.map((o) => <option key={o} value={o}>{t(`e1.profession.${o}`)}</option>)}
        </select>
        {canManage && <button type="button" disabled={!pick || pick === profile.profession} onClick={() => void save()} data-testid="start-type-save" className={btnPrimary}>{t("ds.type.save")}</button>}
      </div>
      {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
    </section>
  );
}

function TeamCard({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [team, setTeam] = useState<TeamProgress | null>(null);
  useEffect(() => { deptStartApi.team(officeId).then(setTeam).catch(() => setTeam(null)); }, [officeId]);
  if (!team) return null;
  return (
    <section className={card} data-testid="start-team">
      <h2 className="text-[14px] font-semibold text-ink">{t("ds.team.title")} <ConceptHelp id="firstWeek" className="ml-1.5" /></h2>
      {!team.available ? <p className="text-[12.5px] text-mute">{team.reason === "not_in_wave" ? t("ds.team.wait") : t("ds.team.none")}</p> : (
        <>
          <p className="text-[12.5px] text-ink2">{t("ds.team.finished", { n: team.finished ?? 0, total: team.total ?? 0 })}</p>
          <ul className="grid gap-1">
            {team.steps.map((s) => <li key={s.id} className="flex justify-between text-[12.5px] text-ink2"><span>{s.title}</span><span className="text-mute">{s.done}/{team.total ?? 0}</span></li>)}
          </ul>
          <ul className="grid gap-1 border-t border-line pt-2" data-testid="start-team-members">
            {team.members.map((m) => (
              <li key={m.user_id} className="flex items-center justify-between gap-2 text-[12.5px]">
                <span className="truncate text-ink">{m.name}</span>
                <span className="flex items-center gap-2 text-mute"><span className="h-1.5 w-24 overflow-hidden rounded-full bg-panel2" aria-hidden><span className="block h-full bg-accent" style={{ width: `${progressPct(m.count, 5)}%` }} /></span>{m.count}/5</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function PracticeCard({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [st, setSt] = useState<PracticeState | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { deptStartApi.practice(officeId).then(setSt).catch(() => setSt(null)); }, [officeId]);
  const act = async (on: boolean) => {
    setBusy(true); setErr("");
    try { setSt(on ? await deptStartApi.practiceOn(officeId) : await deptStartApi.practiceOff(officeId)); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  if (!st) return null;
  return (
    <section className={card} data-testid="start-practice">
      <h2 className="text-[14px] font-semibold text-ink">{t("ds.practice.title")} <ConceptHelp id="practice" className="ml-1.5" /></h2>
      <p className="text-[12.5px] text-mute">{st.on ? t("ds.practice.on", { n: st.files, path: st.path }) : t("ds.practice.off")}</p>
      <div>
        {st.on
          ? <button type="button" disabled={busy} onClick={() => void act(false)} data-testid="start-practice-off" className={btnDanger}>{t("ds.practice.remove")}</button>
          : <button type="button" disabled={busy} onClick={() => void act(true)} data-testid="start-practice-on" className={btnGhost}>{t("ds.practice.install")}</button>}
      </div>
      {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
    </section>
  );
}

function SuccessCard({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [v, setV] = useState<SuccessView | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { deptStartApi.success(officeId).then(setV).catch(() => setV(null)); }, [officeId]);
  const edit = async (cid: string, b: { target?: number; enabled?: boolean; manual_value?: number }) => {
    setErr("");
    try { setV(await deptStartApi.setSuccess(officeId, cid, b)); } catch (e) { setErr(errorText(e)); }
  };
  if (!v) return null;
  return (
    <section className={card} data-testid="start-success">
      <h2 className="text-[14px] font-semibold text-ink">{t("ds.success.title")} <ConceptHelp id="successCriteria" className="ml-1.5" /></h2>
      <p className="text-[12.5px] text-mute">{t("ds.success.hint", { days: v.window_days })}</p>
      <ul className="grid gap-2">
        {v.criteria.map((c) => (
          <li key={c.id} data-testid="start-criterion" data-status={c.status} className={`rounded-md border border-line px-3 py-2 ${c.enabled ? "" : "opacity-60"}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <b className="text-[13px] text-ink">{c.name}</b>
              <span className={`text-[12.5px] font-semibold ${statusTone(c.status) === "ok" ? "text-ok" : statusTone(c.status) === "warn" ? "text-warn" : "text-mute"}`}>
                {valueText(c, t(unitKey(c.unit)))} · {t(`ds.status.${c.status}`)}
              </span>
            </div>
            {c.hint && <p className="mt-0.5 text-[12px] text-mute">{c.hint}</p>}
            <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-ink2">
              <span>{t(c.direction === "lte" ? "ds.atMost" : "ds.atLeast")}</span>
              {v.can_edit
                ? <input type="number" min={0} defaultValue={c.target} aria-label={t("ds.target", { name: c.name })} className={inputCls}
                    onBlur={(e) => { const n = Number(e.target.value); if (e.target.value !== "" && n !== c.target) void edit(c.id, { target: n }); }} />
                : <b>{c.target}</b>}
              <span className="text-mute">{t(unitKey(c.unit))}</span>
              {c.manual && v.can_edit && (
                <label className="flex items-center gap-1">{t("ds.manual")}
                  <input type="number" min={0} defaultValue={c.value ?? ""} className={inputCls} onBlur={(e) => { if (e.target.value !== "") void edit(c.id, { manual_value: Number(e.target.value) }); }} />
                </label>
              )}
              {v.can_edit && <button type="button" className="ml-auto font-semibold text-accent underline" onClick={() => void edit(c.id, { enabled: !c.enabled })}>{t(c.enabled ? "ds.disable" : "ds.enable")}</button>}
            </div>
          </li>
        ))}
      </ul>
      {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
    </section>
  );
}

function ChampionCard({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [p, setP] = useState<ChampionPeople | null>(null);
  const [b, setB] = useState<ChampionBoard | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    deptStartApi.champions(officeId).then(setP).catch(() => setP(null));
    deptStartApi.board(officeId).then(setB).catch(() => setB(null));
  }, [officeId]);
  useEffect(load, [load]);
  const toggle = async (user: string, on: boolean) => {
    setErr("");
    try { setP(await deptStartApi.setChampion(officeId, user, on)); deptStartApi.board(officeId).then(setB).catch(() => setB(null)); } catch (e) { setErr(errorText(e)); }
  };
  if (!p) return null;
  return (
    <section className={card} data-testid="start-champions">
      <h2 className="text-[14px] font-semibold text-ink">{t("ds.champ.title")} <ConceptHelp id="champion" className="ml-1.5" /></h2>
      <p className="text-[12.5px] text-mute">{t("ds.champ.hint")}</p>
      <ul className="flex flex-wrap gap-x-4 gap-y-1">
        {p.people.map((m) => (
          <li key={m.user_id} className="text-[12.5px]">
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={m.champion} disabled={!p.can_edit} onChange={(e) => void toggle(m.user_id, e.target.checked)} data-testid="start-champion-check" />{m.name}
            </label>
          </li>
        ))}
      </ul>
      {b && <Board b={b} />}
      {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
    </section>
  );
}

function Board({ b }: { b: ChampionBoard }) {
  const { t } = useT();
  const [retired, setRetired] = useState<{ id: string; title: string }[]>([]);
  const [err, setErr] = useState("");
  const gone = new Set(retired.map((r) => r.id));
  const retire = async (r: { id: string; title: string }) => {
    setErr("");
    try { await deptStartApi.retire(r.id); setRetired((l) => [...l, { id: r.id, title: r.title }]); } catch (e) { setErr(errorText(e)); }
  };
  const undo = async (id: string) => {
    setErr("");
    try { await deptStartApi.restore(id); setRetired((l) => l.filter((x) => x.id !== id)); } catch (e) { setErr(errorText(e)); }
  };
  const list = (items: ChampionBoard["top_requests"], key: string, show: (r: ChampionBoard["top_requests"][number]) => string, withRetire = false) => {
    const rows = items.filter((r) => !gone.has(r.id));
    return (
      <div data-testid={`board-${key}`}>
        <h3 className="text-[12.5px] font-semibold text-ink">{t(`ds.board.${key}`)}</h3>
        {rows.length === 0 ? <p className="text-[12px] text-mute">{t(`ds.board.${key}.none`)}</p> : (
          <ul className="grid gap-0.5">
            {rows.map((r) => (
              <li key={r.id} className="flex items-center justify-between gap-2 text-[12.5px] text-ink2">
                <span className="truncate">{r.title}</span>
                <span className="flex shrink-0 items-center gap-2 text-mute">{show(r)}
                  {withRetire && <button type="button" data-testid="board-retire" onClick={() => void retire(r)} className="font-semibold text-accent underline">{t("ds.board.retireBtn")}</button>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  };
  return (
    <div className="mt-2 grid gap-3 border-t border-line pt-3" data-testid="champion-board">
      <h3 className="text-[13px] font-semibold text-ink">{t("ds.board.title")} <ConceptHelp id="pilot" className="ml-1.5" /></h3>
      <p className="text-[12.5px] text-ink2">{b.adoption_known ? t("ds.board.adoption", { active: b.active_people, people: b.people }) : t("ds.board.adoption.unknown")} {t("ds.board.week", { done: b.week_one_finished, started: b.week_one_started })}</p>
      {list(b.top_requests, "top", (r) => t("ds.board.uses", { n: r.uses }))}
      {list(b.proposals, "proposals", () => "")}
      {list(b.retire, "retire", (r) => t("ds.board.days", { n: r.days_old }), true)}
      {retired.map((r) => (
        <p key={r.id} role="status" data-testid="board-retired" className="text-[12.5px] text-ink2">{t("ds.board.retired", { title: r.title })}{" "}
          <button type="button" data-testid="board-undo" onClick={() => void undo(r.id)} className="font-semibold text-accent underline">{t("ds.board.undo")}</button></p>
      ))}
      {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
    </div>
  );
}
