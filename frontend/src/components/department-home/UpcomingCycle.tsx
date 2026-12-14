"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { intlLocale } from "@/lib/i18n-core";
import { cyclesApi, type CycleItem } from "@/lib/cyclesApi";
import { dueParts, isUrgent, taskState, upcoming } from "@/lib/cyclesLogic";
import type { DeptTab } from "@/lib/departmentHomeLogic";

/** «Resumen»: the next dates of the department's cycle (the 17th, the close, the payroll cut), each with its date and how
 *  far it is. Shown only when the person manages the department and the calendar answered: otherwise it is not there. */
export function UpcomingCycle({ officeId, canManage, onGo }: { officeId: string; canManage: boolean; onGo: (k: DeptTab) => void }) {
  const { t, locale } = useT();
  const [items, setItems] = useState<CycleItem[] | null>(null);
  const [needsCountry, setNeedsCountry] = useState(false);
  useEffect(() => {
    if (!canManage) return;
    let live = true;
    cyclesApi.view(officeId, locale).then((v) => { if (live) { setItems(v.items); setNeedsCountry(v.needs_country); } }).catch(() => { if (live) setItems(null); });
    return () => { live = false; };
  }, [officeId, canManage, locale]);
  if (!canManage || !items) return null;
  const next = upcoming(items, 3);
  if (!next.length && !needsCountry) return null;
  const fmt = (d: string) => new Intl.DateTimeFormat(intlLocale(), { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" }).format(new Date(`${d}T00:00:00Z`));
  return (
    <section aria-label={t("cyc.sum.title")} data-testid="dept-upcoming">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[14px] font-semibold text-ink">{t("cyc.sum.title")} <ConceptHelp id="cycles" className="ml-1.5" /></h2>
        <button type="button" onClick={() => onGo("calendar")} className="text-[12.5px] font-semibold text-accent hover:underline">{t("cyc.sum.all")}</button>
      </div>
      {needsCountry ? (
        <p className="mt-2 rounded-[10px] border border-dashed border-line px-4 py-4 text-[13px] text-ink2">{t("cyc.noCountry.body")}</p>
      ) : (
        <ul className="mt-2 divide-y divide-line overflow-hidden rounded-[10px] border border-line bg-panel">
          {next.map((it) => {
            const due = dueParts(it.days_until);
            return (
              <li key={it.event_id} className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
                <div className="min-w-0">
                  <p className={`truncate text-[13.5px] font-semibold ${isUrgent(it) ? "text-accent" : "text-ink"}`}>{it.title}</p>
                  <p className="text-[12px] text-mute">{fmt(it.date)} · {t(due.key, { n: due.n })}{it.confirm ? ` · ${t("cyc.confirmBadge")}` : ""}</p>
                </div>
                {it.task && taskState(it.task) === "off" && <span className="text-[11.5px] text-mute">{t("cyc.state.off")}</span>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
