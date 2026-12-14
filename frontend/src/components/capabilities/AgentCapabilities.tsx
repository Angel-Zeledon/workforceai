"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { useCan } from "@/lib/session";
import { errorText } from "@/lib/errors";
import { skillTitle } from "@/lib/skillTitles";
import { ApiError } from "@/lib/api";
import { capabilitiesApi } from "@/lib/capabilitiesApi";
import { CAP_KINDS, canToggle, decidedBy, groupItems, nextMode, type CapItem } from "@/lib/capabilitiesLogic";
import { Card } from "../ui";

/** «Capacidades» of an agent: the skills, tools and connections its profession starts with, each with a switch and the
 * reason it is recommended. A change here is a draft of the agent: it reaches the people who use the agent when it is
 * promoted. What the company or a department forbids shows as locked and cannot be turned on. */
export function AgentCapabilities({ id }: { id: string }) {
  const { t, locale } = useT();
  const canEdit = useCan("agents:write");
  const [items, setItems] = useState<CapItem[] | null>(null);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    try { setItems((await capabilitiesApi.agent(id, locale)).items); setErr(""); } catch (e) { setErr(errorText(e)); }
  }, [id, locale]);
  useEffect(() => { setItems(null); load(); }, [load]);

  const toggle = async (it: CapItem) => {
    setErr("");
    try { setItems((await capabilitiesApi.setAgent(id, it.kind, it.id, nextMode(it))).items); }
    catch (e) { setErr(e instanceof ApiError && e.code === "capability_locked" ? t("cap.err.locked") : errorText(e)); }
  };
  const label = (it: CapItem) => it.kind === "skill" ? skillTitle(it.id, locale) : it.kind === "tool" ? t(`cap.tool.${it.id}`) : it.name || it.id;
  const origin = (it: CapItem) => {
    const d = decidedBy(it.by);
    return d === "company" ? t("cap.by.company") : d === "office" ? t("cap.by.office") : d === "agent" ? t("cap.by.agent") : "";
  };
  const groups = items ? groupItems(items) : null;

  return (
    <Card title={t("cap.title")} help="capabilities" right={<Link href="/catalogo" className="text-[11px] font-medium text-accent" data-testid="cap-open-catalog">{t("cap.openCatalog")}</Link>}>
      <div data-testid="agent-capabilities" className="grid gap-4">
        <p className="text-[11px] text-mute">{t("cap.help")}</p>
        {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
        {!groups ? <div className="text-xs text-mute">{t("cap.loading")}</div> : CAP_KINDS.map((k) => groups[k].length === 0 ? null : (
          <section key={k} aria-label={t(`cap.kind.${k}`)}>
            <h4 className="mb-1 text-[12px] font-semibold text-ink">{t(`cap.kind.${k}`)}</h4>
            {k === "connection" && <p className="mb-1 text-[11px] text-mute">{t("cap.connections.help")}</p>}
            <ul className="space-y-1.5">
              {groups[k].map((it) => (
                <li key={`${it.kind}:${it.id}`} data-testid={`cap-${it.kind}-${it.id}`} data-enabled={it.enabled} className="rounded-md bg-panel2 px-2.5 py-1.5">
                  <label className="flex items-center gap-2 text-[12.5px] font-medium text-ink">
                    <input type="checkbox" checked={it.enabled} disabled={!canEdit || !canToggle(it)} onChange={() => toggle(it)} />
                    <span className="min-w-0 flex-1 truncate">{label(it)}</span>
                    {!it.enabled && origin(it) && <span className="shrink-0 rounded border border-line px-1.5 py-0.5 text-[9.5px] text-mute">{origin(it)}</span>}
                    {it.forbidden && <span className="shrink-0 rounded border border-line px-1.5 py-0.5 text-[9.5px] font-semibold text-ink2">{t("cap.locked")}</span>}
                  </label>
                  {it.why && <div className="mt-0.5 pl-6 text-[11px] text-mute">{t("cap.why", { why: it.why })}</div>}
                </li>
              ))}
            </ul>
          </section>
        ))}
        <p className="text-[11px] text-mute">{t("cap.draft")}</p>
      </div>
    </Card>
  );
}
