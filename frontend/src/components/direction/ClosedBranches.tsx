"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { branchApi } from "@/lib/branchApi";
import { branchErrorKey, recoveryLine, type ClosedBranch } from "@/lib/branchLogic";
import type { DirectionRow } from "@/lib/directionLogic";
import { Btn } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

const TOP = "__top";

/**
 * The closed branches of the last 30 days, with how long is left to restore each one. A branch comes back under the
 * department it hung from; if that one is closed too, the person picks where it goes. Past the period it cannot come back.
 */
export function ClosedBranches({ places, version, onRestored }: { places: DirectionRow[]; version: number; onRestored: () => void }) {
  const { t } = useT();
  const [list, setList] = useState<ClosedBranch[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState("");
  const [where, setWhere] = useState<Record<string, string>>({});
  const [now] = useState(() => Date.now());

  const load = useCallback(() => { branchApi.closed().then((r) => { setList(r.closed); setErr(null); }).catch(setErr); }, []);
  useEffect(() => { load(); }, [load, version]);

  const restore = async (c: ClosedBranch) => {
    setBusy(c.id); setErr(null);
    const dest = where[c.id];
    try {
      await branchApi.restore(c.id, dest === undefined || dest === "" ? undefined : dest === TOP ? "" : dest);
      load(); onRestored();
    } catch (e) { setErr(e); } finally { setBusy(""); }
  };

  if (list && list.length === 0 && err == null) return null;
  const key = err ? branchErrorKey(err) : null;
  return (
    <section data-testid="closed-branches" className="mt-6">
      <h3 className="text-[14px] font-semibold text-ink">{t("branch.cl.title")}</h3>
      <p className="mt-0.5 text-[12.5px] text-mute">{t("branch.cl.intro")}</p>
      {key ? <p role="alert" className="mt-2 rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-[13px] text-ink2">{t(key)}</p>
        : err != null && <div className="mt-2"><ErrorNote err={err} onRetry={load} context={{ fallbackKey: "branch.err.generic" }} /></div>}
      <ul className="mt-2 divide-y divide-line overflow-hidden rounded-[10px] border border-line bg-panel">
        {(list ?? []).map((c) => {
          const r = recoveryLine(c, now);
          return (
            <li key={c.id} data-testid={`closed-${c.id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
              <div className="min-w-0 flex-1">
                <p className="truncate text-[14px] font-semibold text-ink">{c.name}{c.departments > 1 && <span className="ml-2 text-[12.5px] font-normal text-mute">{t("branch.cl.size", { count: c.departments })}</span>}</p>
                <p className="text-[12.5px] text-mute">
                  {c.reason === "merged" && c.merged_into?.name ? t("branch.cl.merged", { name: c.merged_into.name }) : t("branch.cl.closed", { parent: c.parent_name || t("offices.general") })}
                  {" · "}{t(r.key, r.vars)}
                </p>
              </div>
              {c.can_restore && (
                <>
                  {(c.parent_closed || !c.parent_name) && (
                    <select aria-label={t("branch.cl.where")} value={where[c.id] ?? ""} onChange={(e) => setWhere((w) => ({ ...w, [c.id]: e.target.value }))}
                      className="min-h-10 rounded-[10px] border border-line-strong bg-panel px-2 text-[13px] text-ink">
                      <option value="">{c.parent_closed ? t("branch.cl.pick") : t("branch.cl.sameplace")}</option>
                      {places.map((p) => <option key={p.id} value={p.general ? TOP : p.id}>{p.general ? t("offices.general") : p.path || p.name}</option>)}
                    </select>
                  )}
                  <Btn data-testid={`closed-restore-${c.id}`} kind="primary" disabled={busy === c.id || (c.parent_closed && !where[c.id])} onClick={() => void restore(c)}>{t("branch.cl.restore")}</Btn>
                </>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
