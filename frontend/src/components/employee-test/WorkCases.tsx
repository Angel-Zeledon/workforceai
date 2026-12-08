"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { call } from "@/lib/api";
import { employeeTestApi } from "@/lib/employeeTestApi";
import type { Approval } from "@/lib/types";
import { describeError } from "@/lib/errors";

/** "Usar un trabajo real": an approved or rejected outcome of this agent becomes a test case with one click. */
export function WorkCases({ agentId, taken, onAdded }: { agentId: string; taken: number; onAdded: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Approval[] | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    try {
      const [ok, no] = await Promise.all([
        call<Approval[]>("GET", "/approvals?status=approved"), call<Approval[]>("GET", "/approvals?status=rejected"),
      ]);
      const all = [...(Array.isArray(ok) ? ok : []), ...(Array.isArray(no) ? no : [])].filter((a) => a.agent_id === agentId);
      all.sort((a, b) => (b.resolved_at ?? "").localeCompare(a.resolved_at ?? ""));
      setItems(all.slice(0, 30));
    } catch (e) { setErr(describeError(e).title); setItems([]); }
  }, [agentId]);
  useEffect(() => { if (open && items === null) void load(); }, [open, items, load]);

  const add = async (a: Approval) => {
    setBusy(a.id); setErr("");
    try { await employeeTestApi.fromApproval(agentId, a.id); setItems((cur) => (cur ?? []).filter((x) => x.id !== a.id)); onAdded(); }
    catch (e) { setErr(describeError(e).title); }
    setBusy("");
  };

  return (
    <div className="mt-2" data-testid="emptest-work">
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="text-[11.5px] font-medium text-accent hover:underline">
        {t("evidence.work.open")}
      </button>
      {open && (
        <div className="mt-1 rounded-lg border border-line p-2">
          <p className="text-[11px] text-mute">{t("evidence.work.intro", { n: taken })}</p>
          {items === null ? <p className="mt-1 text-[11px] text-mute">{t("evidence.work.loading")}</p>
            : items.length === 0 ? <p className="mt-1 text-[11px] text-mute">{t("evidence.work.empty")}</p> : (
              <ul className="mt-1 space-y-1">
                {items.map((a) => (
                  <li key={a.id} className="flex items-start justify-between gap-2 text-[11.5px]">
                    <span className="min-w-0 text-ink2"><span className="font-semibold">{t(a.status === "approved" ? "evidence.work.approved" : "evidence.work.rejected")}</span> · {a.title || a.action}</span>
                    <button type="button" disabled={busy === a.id} onClick={() => add(a)} className="shrink-0 text-[11px] font-semibold text-accent hover:underline disabled:opacity-50">{t("evidence.work.use")}</button>
                  </li>
                ))}
              </ul>
            )}
          {err && <p role="alert" className="mt-1 text-[11px] text-[#b4443c]">{err}</p>}
        </div>
      )}
    </div>
  );
}
