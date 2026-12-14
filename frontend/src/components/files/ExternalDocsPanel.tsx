"use client";
import { useEffect, useState } from "react";
import { useT, fmtDateTime } from "@/lib/i18n";
import { extdocsApi } from "@/lib/extdocsApi";
import { consentResult, safeLink, type ExtDoc, type ExtPerson } from "@/lib/extdocsLogic";
import { snippetParts } from "@/lib/docsearch";

/** Read-only list of what the person can open in the company's Microsoft 365 and Google Drive (nothing is copied here).
 *  The server answers only with documents the person can already open at the source; each one opens there. Not shown
 *  when no source is connected or the list cannot be read. */
/** «Mi cuenta»: each person can connect their own Microsoft or Google account so the source itself answers with what
 *  they can open. Shown only for sources the company set up for it. */
function MyAccounts() {
  const { t } = useT();
  const [mine, setMine] = useState<ExtPerson[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    extdocsApi.me().then(setMine).catch(() => setMine([]));
    const r = consentResult(new URLSearchParams(window.location.search).get("cuenta"));
    if (r) setMsg({ ok: r === "conectada", text: t(`drives.me.result.${r}`) });
  }, [t]);
  if (mine.length === 0) return null;
  const go = async (p: ExtPerson) => {
    setBusy(true); setMsg(null);
    try {
      if (p.connected) setMine(await extdocsApi.meOff(p.provider));
      else { const url = await extdocsApi.meStart(p.provider); if (url) window.location.assign(url); }
    } catch { setMsg({ ok: false, text: t("drives.err.failed") }); } finally { setBusy(false); }
  };
  return (
    <section data-testid="drives-me" className="mt-6">
      <h2 className="text-[13px] font-semibold text-ink">{t("drives.me.title")}</h2>
      <p className="text-[11.5px] text-mute">{t("drives.me.help")}</p>
      <ul className="mt-2 space-y-2">
        {mine.map((p) => (
          <li key={p.provider} className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-line bg-panel px-3 py-2">
            <div className="min-w-0 text-[12.5px]">
              <div className="font-medium text-ink">{t(`drives.${p.provider}.name`)}</div>
              <div className="text-[11.5px] text-mute">
                {p.connected ? t("drives.me.connected", { account: p.account ?? "" }) : t(p.required ? "drives.me.required" : "drives.me.notConnected")}
              </div>
            </div>
            <button type="button" disabled={busy} data-testid={`drives-me-${p.provider}`} onClick={() => void go(p)}
              className="min-h-9 rounded-lg border border-line-strong px-3 text-[12px] font-semibold text-ink2 hover:border-accent disabled:opacity-60">
              {t(p.connected ? "drives.me.disconnect" : "drives.me.connect")}
            </button>
          </li>
        ))}
      </ul>
      {msg && <p role={msg.ok ? "status" : "alert"} className={`mt-2 text-[12px] font-medium ${msg.ok ? "text-emerald-700" : "text-err"}`}>{msg.text}</p>}
    </section>
  );
}

export function ExternalDocsPanel() {
  return (<><MyAccounts /><DocsList /></>);
}

function DocsList() {
  const { t } = useT();
  const [connected, setConnected] = useState(false);
  const [docs, setDocs] = useState<ExtDoc[]>([]);
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState("");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    extdocsApi.documents(asked).then((r) => { if (live) { setConnected(r.connected); setDocs(r.documents); setFailed(false); } }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [asked]);

  if (!connected && !failed) return null;
  if (!connected) return null;
  return (
    <section data-testid="drives-panel" className="mt-6">
      <div className="mb-2 flex flex-wrap items-end justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-[13px] font-semibold text-ink">{t("drives.panel.title")}</h2>
          <p className="text-[11.5px] text-mute">{t("drives.panel.help")}</p>
        </div>
        <form onSubmit={(e) => { e.preventDefault(); setAsked(q.trim()); }} className="flex items-center gap-1.5">
          <input data-testid="drives-panel-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("drives.panel.search")} aria-label={t("drives.panel.search")}
            className="min-h-9 w-56 rounded-lg border border-line-strong bg-panel px-3 text-[12.5px] text-ink outline-none focus:border-accent" />
        </form>
      </div>
      {failed && <p role="alert" className="mb-2 text-[12px] text-err">{t("drives.panel.loadErr")}</p>}
      {!failed && docs.length === 0 && <p className="rounded-[10px] border border-line bg-panel px-3 py-3 text-[12.5px] text-mute">{t(asked ? "drives.panel.noMatch" : "drives.panel.empty")}</p>}
      <ul className="space-y-2">
        {docs.map((d) => {
          const href = safeLink(d.link);
          const source = t(`drives.${d.provider}.name`);
          return (
            <li key={`${d.provider}:${d.doc_id}`} data-testid="drives-doc" className="rounded-[10px] border border-line bg-panel px-3 py-2">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="min-w-0 truncate text-[13px] font-medium text-ink">{d.name}</span>
                <span className="shrink-0 rounded bg-accent/10 px-1.5 text-[10.5px] font-semibold text-accent">{source}</span>
                {d.modified && <span className="shrink-0 text-[10.5px] text-mute">{t("drives.panel.modified", { when: fmtDateTime(d.modified) })}</span>}
              </div>
              {d.snippet && <div className="mt-1 line-clamp-2 text-[12px] text-ink2">{snippetParts(d.snippet).map((p, i) => (p.hit ? <mark key={i} className="rounded bg-accent/15 px-0.5 text-ink">{p.text}</mark> : <span key={i}>{p.text}</span>))}</div>}
              {href && <a href={href} target="_blank" rel="noopener noreferrer" className="mt-1 inline-block text-[12px] font-medium text-accent hover:underline">{t("drives.panel.open", { source })}</a>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
