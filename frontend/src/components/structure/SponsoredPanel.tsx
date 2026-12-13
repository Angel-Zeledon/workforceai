"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { structureApi } from "@/lib/structureApi";
import { extendProblem, nameOf, needAttention, sortSponsored, suggestedExtension, type Profile } from "@/lib/structureLogic";
import { ErrorNote } from "../ui/ErrorNote";
import { Btn, Empty, Loading } from "../ui";
import { AccessBadge, field, KindChip, Labeled, useToday } from "./parts";

/**
 * «Personas a mi cargo»: the contractors, external people and auditors the viewer answers for (they are their sponsor),
 * with when each access ends. The sponsor extends the access or lets it end; the server closes it at the date.
 */
export function SponsoredPanel({ people, focus = "" }: { people: { id: string; name: string }[]; focus?: string }) {
  const { t } = useT();
  const [list, setList] = useState<Profile[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const load = useCallback(async () => {
    try { setList(await structureApi.sponsored()); setErr(null); } catch (e) { setErr(e); setList((x) => x ?? []); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const sorted = useMemo(() => sortSponsored(list ?? []), [list]);
  const attention = needAttention(list ?? []);
  return (
    <div data-testid="sponsored" className="space-y-3">
      <p className="text-[12.5px] text-mute">{t("sponsored.body")}</p>
      {attention > 0 && <p data-testid="sponsored-attention" className="rounded-[10px] border border-warn/30 bg-warn/5 px-3 py-2 text-[12.5px] font-medium text-warn">{t("sponsored.attention", { n: attention })}</p>}
      <ErrorNote err={err} onRetry={() => void load()} />
      {list === null && <Loading />}
      {list !== null && list.length === 0 && !err && <Empty>{t("sponsored.empty")}</Empty>}
      <ul className="space-y-2">
        {sorted.map((p) => <Row key={p.user_id} p={p} name={nameOf(people, p.user_id)} focus={focus === p.user_id} onChanged={load} />)}
      </ul>
    </div>
  );
}

function Row({ p, name, focus, onChanged }: { p: Profile; name: string; focus: boolean; onChanged: () => void }) {
  const { t } = useT();
  const today = useToday();
  const [open, setOpen] = useState(focus);
  const [date, setDate] = useState(() => suggestedExtension(p.ends_at, today));
  const [problem, setProblem] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const pr = extendProblem(p.ends_at, date, today);
    setProblem(pr);
    if (pr) return;
    setBusy(true); setErr(null);
    try { await structureApi.extend(p.user_id, date); setOpen(false); onChanged(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  return (
    <li data-testid={`sponsored-${p.user_id}`} className={`rounded-[10px] border bg-panel p-3 ${focus ? "border-accent" : "border-line"}`}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <b className="text-[13.5px] text-ink">{name}</b>
        <KindChip p={p} />
        <AccessBadge p={p} />
        {p.company && <span className="text-[12px] text-mute">{p.company}</span>}
        <span className="ml-auto"><Btn data-testid={`sponsored-extend-${p.user_id}`} onClick={() => setOpen(!open)}>{p.ended ? t("sponsored.bring") : t("sponsored.extend")}</Btn></span>
      </div>
      {open && (
        <div className="mt-2 space-y-2 border-t border-line pt-2">
          <Labeled label={t("sponsored.newEnd")} hint={t("sponsored.newEndHint")}>
            <input data-testid={`sponsored-date-${p.user_id}`} type="date" min={today} value={date} onChange={(e) => setDate(e.target.value)} className={`${field} sm:max-w-[220px]`} />
          </Labeled>
          {problem && <p role="alert" className="text-[12px] font-medium text-err">{t(problem)}</p>}
          <div className="flex gap-2">
            <Btn kind="primary" disabled={busy} data-testid={`sponsored-save-${p.user_id}`} onClick={() => void save()}>{t("sponsored.save")}</Btn>
            <Btn disabled={busy} onClick={() => setOpen(false)}>{t("sponsored.letEnd")}</Btn>
          </div>
        </div>
      )}
      <ErrorNote err={err} className="mt-2" />
    </li>
  );
}
