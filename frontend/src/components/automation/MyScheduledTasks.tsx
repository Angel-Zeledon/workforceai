"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT, fmtDateTime } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { myTasksApi } from "@/lib/automationApi";
import { canEditTask, taskState, type MyTask } from "@/lib/automationLogic";

// «Mis tareas programadas»: the person's own tasks and the ones shared with them, with pause, resume, delete and sharing
// with people of the same department. A leader switches to «Mi departamento» to see (and pause or delete) the department's.

const ghost = "rounded-md border border-line-strong px-2.5 py-1 text-[12.5px] font-medium text-ink2 hover:bg-panel2 disabled:opacity-60";

export function MyScheduledTasks() {
  const { t } = useT();
  const [tasks, setTasks] = useState<MyTask[] | null>(null);
  const [offices, setOffices] = useState<OfficeView[]>([]);
  const [me, setMe] = useState("");
  const [scope, setScope] = useState<string>(""); // "" = mine; otherwise the department a leader looks at
  const [err, setErr] = useState("");
  const [sharing, setSharing] = useState<string>("");

  const load = useCallback(() => {
    setErr("");
    (scope ? myTasksApi.ofOffice(scope) : myTasksApi.mine()).then(setTasks).catch((e) => { setTasks([]); setErr(errorText(e, { fallbackKey: "auto.task.err.load" })); });
  }, [scope]);
  useEffect(load, [load]);
  useEffect(() => { officesApi.list().then((r) => { setOffices(r.offices); setMe(r.me.user_id); }).catch(() => undefined); }, []);

  const led = offices.filter((o) => o.can_manage && !o.general);
  async function act(fn: () => Promise<unknown>) {
    setErr("");
    try { await fn(); load(); } catch (e) { setErr(errorText(e, { fallbackKey: "auto.task.err.save" })); }
  }

  return (
    <div className="mx-auto max-w-[860px] p-6" data-testid="my-tasks">
      <h1 className="mb-1 text-[20px] font-semibold text-ink">{t("auto.tasks.title")} <ConceptHelp id="scheduled" className="ml-1.5" /></h1>
      <p className="mb-4 text-[13px] text-ink2">{t("auto.tasks.intro")}</p>
      {led.length > 0 && (
        <div className="mb-4 flex items-center gap-2 text-[13px]">
          <select className="rounded-md border border-line-strong bg-panel px-2 py-1.5" value={scope} onChange={(e) => setScope(e.target.value)} aria-label={t("auto.tasks.scope")}>
            <option value="">{t("auto.tasks.mine")}</option>
            {led.map((o) => <option key={o.id} value={o.id}>{t("auto.tasks.dept", { name: o.name })}</option>)}
          </select>
        </div>
      )}
      {err && <div role="alert" className="mb-3 text-[13px] text-danger">{err}</div>}
      {tasks === null ? <div className="text-[13px] text-ink2">{t("auto.loading")}</div>
        : tasks.length === 0 ? <div className="rounded-[10px] border border-dashed border-line-strong p-6 text-center text-[13px] text-ink2">{t("auto.tasks.empty")}</div>
        : <ul className="space-y-2.5">{tasks.map((k) => {
          const st = taskState(k);
          const people = offices.find((o) => o.id === k.office_id)?.members ?? [];
          return (
            <li key={k.id} className="rounded-[10px] border border-line-strong bg-panel p-3.5" data-testid="task-row">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[14px] font-semibold text-ink">{k.title}</span>
                <span className={`rounded-full px-2 py-0.5 text-[11.5px] ${st === "running" ? "bg-accent/10 text-accent" : "bg-panel2 text-ink2"}`}>{t(`auto.tasks.state.${st}`)}</span>
                {!k.mine && <span className="text-[11.5px] text-ink2">{t("auto.tasks.shared")}</span>}
              </div>
              <div className="mt-1 text-[12.5px] text-ink2">{k.instruction}</div>
              <div className="mt-1 text-[12px] text-ink2">
                {k.next_at && st === "running" ? t("auto.tasks.next", { when: fmtDateTime(k.next_at) }) : ""}
                {k.last_run_at ? ` · ${t("auto.tasks.last", { when: fmtDateTime(k.last_run_at) })}` : ""}
              </div>
              {st === "stopped" && <div className="mt-1 text-[12.5px] text-danger">{t("auto.tasks.stoppedWhy")}</div>}
              <div className="mt-2.5 flex flex-wrap gap-2">
                {st === "running" && (k.mine || k.leader) && <button className={ghost} onClick={() => act(() => myTasksApi.pause(k.id))}>{t("auto.tasks.pause")}</button>}
                {st === "paused" && canEditTask(k) && <button className={ghost} onClick={() => act(() => myTasksApi.resume(k.id))}>{t("auto.tasks.resume")}</button>}
                {k.mine && st !== "stopped" && <button className={ghost} onClick={() => setSharing(sharing === k.id ? "" : k.id)}>{t("auto.tasks.share")}</button>}
                {(k.mine || k.leader) && <button className={ghost} onClick={() => { if (window.confirm(t("auto.tasks.confirmDelete"))) void act(() => myTasksApi.remove(k.id)); }}>{t("auto.tasks.delete")}</button>}
              </div>
              {sharing === k.id && (
                <div className="mt-2.5 rounded-md bg-panel2 p-2.5 text-[12.5px]">
                  <div className="mb-1.5 text-ink2">{t("auto.tasks.shareHint")}</div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1">
                    {people.filter((p) => p.user_id !== me).map((p) => (
                      <label key={p.user_id} className="flex items-center gap-1.5">
                        <input type="checkbox" checked={k.shared_with.includes(p.user_id)}
                          onChange={(e) => act(() => myTasksApi.share(k.id, e.target.checked ? [...k.shared_with, p.user_id] : k.shared_with.filter((u) => u !== p.user_id)))} />
                        {p.name}
                      </label>
                    ))}
                  </div>
                </div>
              )}
            </li>
          );
        })}</ul>}
    </div>
  );
}
