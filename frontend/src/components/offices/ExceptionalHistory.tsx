"use client";
import { reasonText } from "@/lib/errors";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { exceptionalApi } from "@/lib/exceptionalApi";
import { stateKey, type ExceptionalCase } from "@/lib/exceptionalLogic";

/** What the leader of a private department sees afterwards: who asked to read it, why, who approved and until when.
 *  The server answers only to the leader and direction; for anybody else (or no cases) nothing is shown. */
export function ExceptionalHistory({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [cases, setCases] = useState<ExceptionalCase[]>([]);
  useEffect(() => { let live = true; exceptionalApi.history(officeId).then((c) => { if (live) setCases(c); }).catch(() => { if (live) setCases([]); }); return () => { live = false; }; }, [officeId]);
  if (cases.length === 0) return null;
  return (
    <section className="rounded-xl border border-line bg-panel p-3" data-testid="xa-history">
      <h3 className="text-sm font-semibold text-ink">{t("func.xa.history.title")}</h3>
      <p className="mt-0.5 text-[11px] text-mute">{t("func.xa.history.body")}</p>
      <ul className="mt-2 divide-y divide-line text-xs">
        {cases.map((c) => (
          <li key={c.id} className="py-1.5" data-state={c.state}>
            <span className="rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-semibold text-accent">{t(stateKey(c.state))}</span>
            <span className="ml-2 text-ink2">{reasonText(c.reason)}</span>
            <span className="block text-mute">{new Date(c.requested_at).toLocaleString()}{c.expires_at ? ` → ${new Date(c.expires_at).toLocaleString()}` : ""}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
