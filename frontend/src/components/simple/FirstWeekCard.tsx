"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { deptStartApi } from "@/lib/deptStartApi";
import { academyHref, allDone, nextWin, progressPct, visibleDepts, type FirstWeekDept, type FirstWeekWin } from "@/lib/deptStartLogic";

// «Tu primera semana» above the message box of /asistente (backend/internal/api/dept_start.go): the five quick wins of the
// person's department, each one a guided step with its sample file, a done-checkmark and a short lesson of the academy. The
// server serves it only for a department already in a started wave; here a department that is not gets a plain notice.

function writeInBox(text: string) {
  const box = document.querySelector<HTMLTextAreaElement>('[data-testid="simple-input"]');
  if (!box) return;
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set?.call(box, text);
  box.dispatchEvent(new Event("input", { bubbles: true }));
  box.focus();
}

export function FirstWeekCard() {
  const { t } = useT();
  const [list, setList] = useState<FirstWeekDept[]>([]);
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { deptStartApi.mine().then((r) => setList(visibleDepts(r))).catch(() => setList([])); }, []);
  const put = useCallback((d: FirstWeekDept) => setList((l) => l.map((x) => (x.office_id === d.office_id ? d : x))), []);
  const run = async (fn: () => Promise<FirstWeekDept | void>) => {
    setBusy(true); setErr("");
    try { const r = await fn(); if (r) put(r); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  if (list.length === 0) return null;
  return (
    <section data-testid="first-week" aria-label={t("fw.title")} className="mb-2 rounded-[10px] border border-line bg-panel">
      <button type="button" data-testid="first-week-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left">
        <span className="text-[13px] font-semibold text-ink">{t("fw.title")}</span>
        <span className="text-[11.5px] text-mute">
          {list.map((d) => (d.available ? `${d.name}: ${d.done_count}/${d.total}` : d.name)).join(" · ")} · {open ? t("fw.hide") : t("fw.show")}
        </span>
      </button>
      {open && (
        <div className="grid gap-3 border-t border-line px-3 py-3">
          {list.map((d) => <Dept key={d.office_id} d={d} busy={busy} run={run} />)}
          {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
        </div>
      )}
    </section>
  );
}

function Dept({ d, busy, run }: { d: FirstWeekDept; busy: boolean; run: (fn: () => Promise<FirstWeekDept | void>) => Promise<void> }) {
  const { t } = useT();
  if (!d.available) {
    return <p data-testid="first-week-wait" className="text-[12.5px] text-mute"><b className="text-ink2">{d.name}.</b> {t("fw.wait")}</p>;
  }
  const next = nextWin(d);
  const done = allDone(d);
  return (
    <div data-testid={`first-week-${d.office_id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <b className="text-[13px] text-ink">{d.name}</b>
        <span className="text-[12px] text-mute">{t("fw.progress", { done: d.done_count, total: d.total })}</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-panel2" aria-hidden><div className="h-full bg-accent" style={{ width: `${progressPct(d.done_count, d.total)}%` }} /></div>
      {d.lesson && <p className="mt-2 text-[12.5px] text-ink2">{d.lesson}</p>}
      {done && <p data-testid="first-week-done" className="mt-2 text-[12.5px] font-semibold text-ok">{t("fw.allDone")}</p>}
      <p className="mt-2 rounded-md border border-line bg-bg px-2.5 py-1.5 text-[12px] text-mute" data-testid="first-week-practice">
        {d.practice?.on ? t("fw.practice.on", { n: d.practice.files }) : t("fw.practice.off")}{" "}
        {!d.practice?.on && (
          <button type="button" disabled={busy} data-testid="first-week-practice-on" onClick={() => void run(async () => { await deptStartApi.practiceOn(d.office_id); return (await deptStartApi.mine()).find((x) => x.office_id === d.office_id); })}
            className="font-semibold text-accent underline disabled:opacity-60">{t("fw.practice.install")}</button>
        )}
      </p>
      <ol className="mt-2 grid gap-2">
        {d.wins.map((w, i) => <Win key={w.id} w={w} index={i + 1} current={next?.id === w.id} office={d.office_id} practiceOn={!!d.practice?.on} busy={busy} run={run} />)}
      </ol>
    </div>
  );
}

function Win({ w, index, current, office, practiceOn, busy, run }: { w: FirstWeekWin; index: number; current: boolean; office: string; practiceOn: boolean; busy: boolean; run: (fn: () => Promise<FirstWeekDept | void>) => Promise<void> }) {
  const { t } = useT();
  return (
    <li data-testid="first-week-step" data-done={w.done ? "1" : "0"} className={`rounded-md border px-3 py-2 ${current ? "border-accent" : "border-line"}`}>
      <div className="flex items-start gap-2">
        <input type="checkbox" checked={w.done} disabled={busy} aria-label={t("fw.markDone", { title: w.title })} data-testid="first-week-check"
          onChange={(e) => void run(() => deptStartApi.mark(office, w.id, e.target.checked))} className="mt-1 h-4 w-4 accent-[#0A66C2]" />
        <div className="min-w-0 flex-1">
          <p className={`text-[13px] font-semibold ${w.done ? "text-mute line-through" : "text-ink"}`}>{index}. {w.title}</p>
          {(current || !w.done) && (
            <div className="mt-1 grid gap-1 text-[12px] text-ink2">
              <p><b>{t("fw.in")}</b> {w.in}</p>
              <p><b>{t("fw.out")}</b> {w.out}</p>
              {w.files.length > 0 && <p className="text-mute">{t("fw.files")} {practiceOn ? w.files.map((f) => f.name).join(", ") : t("fw.files.install")}</p>}
              <p className="text-mute">{t("fw.reviewer", { who: w.reviewer })}</p>
              <div className="mt-1 flex flex-wrap gap-2">
                <button type="button" data-testid="first-week-try" disabled={!practiceOn} onClick={() => writeInBox(w.prompt)}
                  className="rounded-md bg-accent px-3 py-1.5 text-[12.5px] font-semibold text-white hover:bg-accent-hover disabled:opacity-50">{t("fw.try")}</button>
                <Link href={academyHref(w.academy)} prefetch={false} data-testid="first-week-lesson" className="rounded-md border border-line-strong px-3 py-1.5 text-[12.5px] font-medium text-ink2 hover:bg-panel2">{t("fw.lesson")}</Link>
              </div>
            </div>
          )}
        </div>
      </div>
    </li>
  );
}
