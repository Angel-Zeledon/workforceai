"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { Btn } from "../ui";
import { mcpConfirmApi } from "@/lib/modelRoutingApi";
import { mcpConfirmErrorKey } from "@/lib/needsYouLogic";
import { errorText } from "@/lib/errors";

/**
 * In «Te necesitan»: the person confirms or rejects what one of their own tools (an MCP app such as Claude Desktop) asked to do
 * and that cannot be undone. Only the person who made the call sees it; confirming does it now, with no need to repeat the
 * call in the tool. The result is said in plain words, never as a code.
 */
export function McpConfirmDecision({ id, onAnswered }: { id: string; onAnswered: () => void }) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const run = async (confirm: boolean) => {
    setBusy(true); setMsg(null);
    try {
      const out = await (confirm ? mcpConfirmApi.confirm(id) : mcpConfirmApi.reject(id));
      setMsg({ ok: out.status !== "failed", text: t(out.status === "done" ? "mcpconf.done" : out.status === "rejected" ? "mcpconf.rejected" : "mcpconf.failed") });
      window.setTimeout(onAnswered, 1500); // the person reads the answer, then it leaves the list
    } catch (e) {
      const key = mcpConfirmErrorKey(e);
      setMsg({ ok: false, text: key ? t(key) : errorText(e) });
      if (key) window.setTimeout(onAnswered, 2500); // it was decided elsewhere or expired: the list reloads without it
      setBusy(false);
    }
  };
  return (
    <div data-testid={`mcpconf-decision-${id}`} className="flex w-full flex-wrap items-center gap-2">
      {!msg?.ok && <>
        <Btn kind="primary" disabled={busy} data-testid={`mcpconf-confirm-${id}`} onClick={() => void run(true)}>{t("mcpconf.confirm")}</Btn>
        <Btn kind="ghost" disabled={busy} data-testid={`mcpconf-reject-${id}`} onClick={() => void run(false)}>{t("mcpconf.reject")}</Btn>
      </>}
      {msg
        ? <span role={msg.ok ? "status" : "alert"} data-testid={`mcpconf-result-${id}`} className={`basis-full text-[12px] ${msg.ok ? "text-ok" : "text-err"}`}>{msg.text}</span>
        : <span className="basis-full text-[11px] text-mute">{t("mcpconf.note")}</span>}
    </div>
  );
}
