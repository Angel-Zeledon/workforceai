"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { directoryApi } from "@/lib/directoryApi";
import { officesApi } from "@/lib/officesApi";
import { IGNORE, canMap, claimError, cleanSettings, directoryErrorKey, mappableOffices, sortQueue, waitingPeople, type DirView } from "@/lib/directoryLogic";
import { Btn } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";
import { IdCard } from "./identityShared";

/**
 * Settings -> identity: the department and the manager the identity provider sends. The names of the OIDC claims, the
 * mapping of the provider's department names to offices, and the queue of departments nobody mapped yet (those people
 * wait with no access; a department is never created on its own).
 */
export function IdentityDirectory() {
  const { t } = useT();
  const [view, setView] = useState<DirView | null>(null);
  const [offices, setOffices] = useState<{ id: string; name: string }[]>([]);
  const [dept, setDept] = useState("");
  const [mgr, setMgr] = useState("");
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const v = await directoryApi.get();
      setView(v); setDept(v.settings.department_claim); setMgr(v.settings.manager_claim); setErr(null);
    } catch (e) { setErr(e); }
  }, []);
  useEffect(() => { void load(); officesApi.list().then((r) => setOffices(mappableOffices(r.offices))).catch(() => setOffices([])); }, [load]);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setMsg(""); setErr(null);
    try { await fn(); setMsg(ok); await load(); }
    catch (e) { const k = e instanceof ApiError ? directoryErrorKey(e.code) : undefined; if (k) setMsg(t(k)); else setErr(e); }
    finally { setBusy(false); }
  };
  const officeName = (id: string) => offices.find((o) => o.id === id)?.name ?? id;
  const bad = claimError(dept) || claimError(mgr);
  const queue = view ? sortQueue(view.queue) : [];
  const waiting = view ? waitingPeople(view.queue) : 0;
  const field = "min-h-9 w-full rounded-[10px] border border-line bg-panel px-2.5 text-[13px] text-ink";

  return (
    <IdCard testid="idn-directory" title={t("dirmap.title")} desc={t("dirmap.desc")}>
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "dirmap.err.load" }} />}
      {msg && <p role="status" className="rounded-[10px] border border-line bg-panel2 px-3 py-2 text-[12.5px] text-ink2">{msg}</p>}
      {view && (
        <>
          <div className="space-y-2">
            <div className="text-[12.5px] font-medium text-ink">{t("dirmap.claims.title")}</div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-[12.5px] text-ink2">{t("dirmap.claims.dept")}
                <input data-testid="dirmap-claim-dept" className={`${field} mt-1`} value={dept} onChange={(e) => setDept(e.target.value)} placeholder="department" />
              </label>
              <label className="block text-[12.5px] text-ink2">{t("dirmap.claims.manager")}
                <input data-testid="dirmap-claim-manager" className={`${field} mt-1`} value={mgr} onChange={(e) => setMgr(e.target.value)} placeholder="manager" />
              </label>
            </div>
            <p className="text-[12px] text-mute">{t("dirmap.claims.hint")}</p>
            {bad && <p role="alert" className="text-[12.5px] text-err">{t("dirmap.claims.bad")}</p>}
            <Btn kind="primary" disabled={busy || bad} data-testid="dirmap-save" onClick={() => act(() => directoryApi.saveSettings(cleanSettings({ department_claim: dept, manager_claim: mgr })), t("dirmap.saved"))}>{t("dirmap.save")}</Btn>
          </div>

          <div className="space-y-2" data-testid="dirmap-queue">
            <div className="text-[12.5px] font-medium text-ink">{t("dirmap.queue.title")}</div>
            {queue.length === 0 ? <p className="text-[12.5px] text-mute">{t("dirmap.queue.empty")}</p> : (
              <>
                <p className="text-[12.5px] text-mute">{t(waiting === 1 ? "dirmap.queue.one" : "dirmap.queue.other", { n: waiting })}</p>
                <ul className="space-y-2">
                  {queue.map((q) => (
                    <li key={q.key} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line px-3 py-2">
                      <span className="min-w-0 flex-1 text-[13px] text-ink">{q.label} <span className="text-mute">· {t(q.people.length === 1 ? "dirmap.people.one" : "dirmap.people.other", { n: q.people.length })}</span></span>
                      <select aria-label={t("dirmap.choose")} className="min-h-9 rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink" value={choice[q.key] ?? ""} onChange={(e) => setChoice({ ...choice, [q.key]: e.target.value })}>
                        <option value="">{t("dirmap.choose")}</option>
                        {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                        <option value={IGNORE}>{t("dirmap.ignore")}</option>
                      </select>
                      <Btn kind="primary" disabled={busy || !canMap(choice[q.key] ?? "")} onClick={() => act(() => directoryApi.map(q.label, choice[q.key] ?? ""), t("dirmap.mapped"))}>{t("dirmap.apply")}</Btn>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>

          {view.mappings.length > 0 && (
            <div className="space-y-2" data-testid="dirmap-list">
              <div className="text-[12.5px] font-medium text-ink">{t("dirmap.list.title")}</div>
              <ul className="space-y-1.5">
                {view.mappings.map((m) => (
                  <li key={m.key} className="flex items-center justify-between gap-3 text-[13px] text-ink">
                    <span>{m.label} <span className="text-mute">→ {m.ignored ? t("dirmap.ignored") : officeName(m.office_id)}</span></span>
                    <Btn disabled={busy} onClick={() => { if (window.confirm(t("dirmap.remove.confirm", { name: m.label }))) void act(() => directoryApi.unmap(m.key), t("dirmap.removed")); }}>{t("dirmap.remove")}</Btn>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </IdCard>
  );
}
