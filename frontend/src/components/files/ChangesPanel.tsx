"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { docAssetsApi } from "@/lib/docAssetsApi";
import { changeCounts, resolvable, whoWhen, type Change } from "@/lib/docAssetsLogic";
import { useFileViewer } from "@/lib/fileView";

/** Tracked changes and comments of a Word file, as the reviewer sees them in Word: what is added, what is removed and who
 *  proposed it, with accept and reject (all, or one by one). Resolving saves a new version, so it can be undone from the
 *  versions list. Shows nothing when the document has no changes. */
export function ChangesPanel({ fileId, version, onChanged }: { fileId: string; version: number; onChanged: () => void }) {
  const { t, locale } = useT();
  const touch = useFileViewer((s) => s.touch);
  const [list, setList] = useState<Change[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(() => {
    let dead = false;
    docAssetsApi.changes(fileId, version).then((c) => !dead && setList(c)).catch(() => !dead && setList([]));
    return () => { dead = true; };
  }, [fileId, version]);
  useEffect(() => { setMsg(null); return load(); }, [load]);

  async function act(action: "accept" | "reject", ids: number[] = []) {
    setBusy(true); setMsg(null);
    try {
      const r = await docAssetsApi.resolve(fileId, action, ids);
      setMsg({ ok: true, text: t("changes.done", { n: r.resolved }) });
      touch(); onChanged();
    } catch {
      setMsg({ ok: false, text: t("changes.error") });
    } finally { setBusy(false); }
  }

  if (!list || (list.length === 0 && !msg)) return null;
  const n = changeCounts(list);
  const pending = resolvable(list);
  return (
    <section data-testid="changes-panel" aria-label={t("changes.title")} className="border-t border-line bg-white p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-semibold text-ink">{t("changes.title")}</h3>
        <span className="text-[11px] text-mute">{t("changes.summary", { added: n.insertion, removed: n.deletion, comments: n.comment })}</span>
        {pending.length > 0 && (
          <span className="ml-auto flex gap-1.5">
            <button type="button" disabled={busy} onClick={() => act("accept")} className="rounded-md border border-accent bg-accent px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-accent-hover disabled:opacity-50">{t("changes.acceptAll")}</button>
            <button type="button" disabled={busy} onClick={() => act("reject")} className="rounded-md border border-line px-2.5 py-1 text-[11px] font-semibold text-ink2 hover:bg-surface disabled:opacity-50">{t("changes.rejectAll")}</button>
          </span>
        )}
      </div>
      {msg && <div role={msg.ok ? "status" : "alert"} className={`mt-2 rounded-md px-2 py-1 text-[11px] ${msg.ok ? "bg-ok/10 text-ok" : "bg-err/10 text-err"}`}>{msg.text}</div>}
      <ul className="mt-2 max-h-56 space-y-1.5 overflow-auto">
        {list.map((c, i) => (
          <li key={`${c.kind}-${c.id}-${i}`} className="rounded-md border border-line px-2 py-1.5">
            <div className="flex items-center gap-2 text-[10px] text-mute">
              <span className={`rounded px-1.5 py-0.5 font-semibold ${c.kind === "insertion" ? "bg-ok/15 text-ok" : c.kind === "deletion" ? "bg-err/15 text-err" : "bg-info/15 text-info"}`}>{t(`changes.${c.kind}`)}</span>
              <span>{whoWhen(c, locale)}</span>
              {c.kind !== "comment" && (
                <span className="ml-auto flex gap-1">
                  <button type="button" disabled={busy} onClick={() => act("accept", [c.id])} className="rounded border border-line px-1.5 py-0.5 text-[10px] font-semibold text-ok hover:bg-ok/10 disabled:opacity-50">{t("changes.accept")}</button>
                  <button type="button" disabled={busy} onClick={() => act("reject", [c.id])} className="rounded border border-line px-1.5 py-0.5 text-[10px] font-semibold text-err hover:bg-err/10 disabled:opacity-50">{t("changes.reject")}</button>
                </span>
              )}
            </div>
            <div className={`mt-1 whitespace-pre-wrap text-xs leading-relaxed ${c.kind === "deletion" ? "text-err line-through" : c.kind === "insertion" ? "text-ok" : "text-ink2"}`}>{c.text}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}
