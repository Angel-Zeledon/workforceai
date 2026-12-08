"use client";
/** "How does the platform reach your server?": over the internet (https) or through a connector of the company's own
 *  network (an internal address). Used by the MCP server form and its read-only summaries. */
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { connectorsApi } from "@/lib/connectorsApi";
import { usableConnectors, type Connector } from "@/lib/connectorsLogic";
import { PENDING_CONNECTOR, type McpDraft, type McpErrors } from "@/lib/connections/mcpSource";
import { Field, inputCls } from "./shared";

/** The company's connectors (loaded once). `null` until they arrive; a person who cannot see them gets an empty list. */
export function useConnectors(): Connector[] | null {
  const [list, setList] = useState<Connector[] | null>(null);
  useEffect(() => {
    let live = true;
    connectorsApi.list().then((l) => { if (live) setList(l.connectors); }).catch(() => { if (live) setList([]); });
    return () => { live = false; };
  }, []);
  return list;
}

export function McpRoute({ draft, setDraft, errors }: { draft: McpDraft; setDraft: (fn: (d: McpDraft) => McpDraft) => void; errors?: McpErrors | null }) {
  const { t } = useT();
  const list = useConnectors();
  const usable = usableConnectors(list ?? []);
  const via = draft.connector_id !== "";
  const chosen = usable.find((c) => c.id === draft.connector_id);
  const go = (connector_id: string) => setDraft((d) => ({ ...d, connector_id, tools: [], ...(connector_id ? { login: "key" as const, probe: null } : {}) }));
  return (
    <div data-testid="conn-mcp-route" className="space-y-2 rounded-xl border border-line bg-panel2 p-3">
      <span className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("mcpnet.route.title")}</span>
      <label className="flex cursor-pointer items-center gap-2 text-xs">
        <input type="radio" name="mcp-route" data-testid="conn-mcp-route-direct" checked={!via} onChange={() => go("")} />{t("mcpnet.route.direct")}
      </label>
      <label className="flex cursor-pointer items-center gap-2 text-xs">
        <input type="radio" name="mcp-route" data-testid="conn-mcp-route-connector" checked={via} onChange={() => go(usable[0]?.id ?? PENDING_CONNECTOR)} />{t("mcpnet.route.connector")}
      </label>
      {via && (
        <div className="space-y-2 pl-6">
          <p className="text-[11px] text-mute">{t("mcpnet.route.connectorHelp")}</p>
          {usable.length === 0 ? (
            <p data-testid="conn-mcp-route-none" className="text-[11px] font-medium text-amber-700">{list === null ? t("mcpnet.route.loading") : t("mcpnet.route.none")}</p>
          ) : (
            <Field label={t("mcpnet.route.pick")}>
              <select data-testid="conn-mcp-connector" className={inputCls} value={usable.some((c) => c.id === draft.connector_id) ? draft.connector_id : ""} onChange={(e) => go(e.target.value || PENDING_CONNECTOR)}>
                {!usable.some((c) => c.id === draft.connector_id) && <option value="">{t("mcpnet.route.choose")}</option>}
                {usable.map((c) => <option key={c.id} value={c.id}>{c.name} · {t(`mcpnet.state.${c.state}`)}</option>)}
              </select>
            </Field>
          )}
          {errors?.connector && <p data-testid="conn-mcp-err-connector" className="text-[11px] font-medium text-err">{t("mcpnet.err.connector_required")}</p>}
          {chosen && chosen.state !== "online" && <p data-testid="conn-mcp-route-offline" className="text-[11px] font-medium text-amber-700">{t("mcpnet.route.offlineNote")}</p>}
        </div>
      )}
    </div>
  );
}

/** One line of the read views: through which connector the server is reached (nothing for a direct one). */
export function McpRouteLine({ connectorId }: { connectorId?: string }) {
  const { t } = useT();
  const list = useConnectors();
  if (!connectorId) return null;
  const c = (list ?? []).find((x) => x.id === connectorId);
  return <p data-testid="conn-mcp-route-line" className="text-mute">{c ? t("mcpnet.route.summary", { name: c.name }) : t("mcpnet.route.summaryUnknown")}</p>;
}
