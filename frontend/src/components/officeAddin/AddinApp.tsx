"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Script from "next/script";
import { tr } from "@/lib/i18n-core";
import { API_URL } from "@/lib/config";
import {
  askBody, draftText, isHost, paneLocale, safeTraceUrl, sheetPlan, slidesPlan, ssoNeedsFallback, taskOf, tasksFor, toBase64, validate, waitForAnswer,
  type Answer, type Host, type TaskDef,
} from "@/lib/officeAddin/core";
import { AddinClient, AddinError, type DriveFile, type Me, type TokenSource } from "@/lib/officeAddin/client";
import { excel, outlook, powerpoint, word } from "@/lib/officeAddin/hosts";

declare const Office: any;

/**
 * The task pane of the Microsoft 365 add-ins (Word, Excel, PowerPoint, Outlook), one screen for the four. It signs in with Office SSO (the
 * Entra token of the person) and falls back to our own sign-in in a dialog; every request goes to our API, never to a model. Nothing is
 * sent by it: results are written into the document, the sheet, the slides or the draft, and the person decides what to do with them.
 */
export function AddinApp({ host: hostParam, org }: { host: string; org: string }) {
  const host: Host | null = isHost(hostParam) ? hostParam : null;
  const [ready, setReady] = useState(false);
  const [inOffice, setInOffice] = useState(true);
  const [me, setMe] = useState<Me | null>(null);
  const [needsSignin, setNeedsSignin] = useState(false);
  const [err, setErr] = useState<string | null>(null); // i18n key
  const [lang, setLang] = useState<"es" | "en" | "pt">("es");
  const t = useCallback((k: string, v?: Record<string, string | number>) => tr(k, v, lang), [lang]);

  const session = useRef<string | null>(null);
  const client = useMemo(() => {
    const src: TokenSource = {
      async get(fresh: boolean) {
        if (session.current) return session.current;
        try {
          return (await Office.auth.getAccessToken({ allowSignInPrompt: true, allowConsentPrompt: true, forMSGraphAccess: false, ...(fresh ? { forceRefresh: true } : {}) })) as string;
        } catch (e: any) {
          if (ssoNeedsFallback(e?.code)) { setNeedsSignin(true); throw new AddinError(401, "m365_unauthorized", "m365.err.signin"); }
          throw e;
        }
      },
    };
    return new AddinClient(src, org, API_URL);
  }, [org]);

  const load = useCallback(async () => {
    setErr(null); setNeedsSignin(false);
    try { const m = await client.me(); setMe(m); setLang(paneLocale(Office.context.displayLanguage, m.locale)); }
    catch (e) { setErr(e instanceof AddinError ? e.key : "m365.err.generic"); }
  }, [client]);

  const onOfficeLoaded = useCallback(() => {
    if (typeof Office === "undefined") { setInOffice(false); setReady(true); return; }
    Office.onReady((info: any) => {
      setLang(paneLocale(Office.context?.displayLanguage));
      if (!info?.host) { setInOffice(false); setReady(true); return; }
      setReady(true);
      void load();
    });
  }, [load]);
  useEffect(() => { if (typeof window !== "undefined" && (window as any).Office) onOfficeLoaded(); }, [onOfficeLoaded]);

  // The sign-in dialog of the app (fallback of Office SSO): it answers with the access token of the app's own session.
  const dialogSignIn = () => {
    Office.context.ui.displayDialogAsync(`${window.location.origin}/office-addin/signin`, { height: 62, width: 30 }, (r: any) => {
      if (r.status !== Office.AsyncResultStatus.Succeeded) { setErr("m365.err.signin"); return; }
      const d = r.value;
      d.addEventHandler(Office.EventType.DialogMessageReceived, (arg: any) => {
        try {
          const m = JSON.parse(arg.message);
          if (arg.origin && arg.origin !== window.location.origin) return;
          if (m?.type === "wf-token" && typeof m.token === "string" && m.token) { session.current = m.token; d.close(); void load(); }
        } catch { /* not ours */ }
      });
    });
  };

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col gap-3 bg-white p-3 text-[13px] text-ink" data-testid="addin">
      <Script src="https://appsforoffice.microsoft.com/lib/1/hosted/office.js" strategy="afterInteractive" onLoad={onOfficeLoaded} onError={() => { setInOffice(false); setReady(true); }} />
      <header className="flex items-center gap-2 border-b border-line pb-2">
        <span aria-hidden className="inline-block h-6 w-6 rounded-[6px] bg-[#0A66C2]" />
        <b className="text-[14px]">{t("m365.pane.title")}</b>
        {me && <span className="ml-auto truncate text-[12px] text-mute">{t("m365.pane.hello", { name: me.name || me.email })}</span>}
      </header>
      {!ready && <p className="text-mute">{t("m365.pane.loading")}</p>}
      {ready && (!inOffice || !host) && <p role="alert" className="text-red-600">{t("m365.pane.noOffice")}</p>}
      {ready && inOffice && host && (
        <>
          {needsSignin && !me && (
            <div className="grid gap-2" data-testid="addin-signin">
              <p>{t("m365.pane.signin")}</p>
              <button type="button" className="rounded-md bg-[#0A66C2] px-3 py-2 text-xs font-semibold text-white" onClick={dialogSignIn}>{t("m365.pane.signinBtn")}</button>
            </div>
          )}
          {err && <div role="alert" className="font-semibold text-red-600" data-testid="addin-error">{t(err)}</div>}
          {me && <Pane host={host} client={client} me={me} t={t} lang={lang} />}
        </>
      )}
    </main>
  );
}

function Pane({ host, client, me, t, lang }: { host: Host; client: AddinClient; me: Me; t: (k: string, v?: Record<string, string | number>) => string; lang: string }) {
  const tasks = tasksFor(host);
  const [taskId, setTaskId] = useState(tasks[0].id);
  const task = taskOf(host, taskId) as TaskDef;
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false);
  const [slow, setSlow] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [baseText, setBaseText] = useState(""); // a company file chosen as the base document (slides from a document)
  const appOrigin = typeof window !== "undefined" ? window.location.origin : "";
  const say = (key: string) => { setMsg(key); setErr(null); };
  const fail = (key: string) => { setErr(key); setMsg(null); };

  useEffect(() => { setAnswer(null); setErr(null); setMsg(null); }, [taskId]);

  const readContent = async (): Promise<string> => {
    switch (host) {
      case "word": { const s = await word.selection(); return s.trim() || !(task.id === "ask" || task.id === "summarize") ? s : word.body(); }
      case "excel": return (await excel.data()).csv;
      case "powerpoint": return baseText || (await powerpoint.selection());
      case "outlook": return outlook.thread();
    }
  };

  const run = async () => {
    setErr(null); setMsg(null); setAnswer(null);
    let content = "";
    try { content = task.needs ? await readContent() : ""; } catch { return fail("m365.err.generic"); }
    const ok = validate(task, instruction, content);
    if (!ok.ok) return fail(ok.key);
    setBusy(true); setSlow(false);
    try {
      const key = (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`).slice(0, 64);
      const first = await client.ask(askBody(task, instruction, content), key);
      const a = await waitForAnswer({
        first, sleep: (ms) => new Promise((r) => setTimeout(r, ms)), now: () => Date.now(), onTick: () => setSlow(true),
        fetchOnce: () => client.turn(first.agent ?? "", first.turn_id ?? "", task.format),
      });
      if (a.status === "no_agent") fail("m365.pane.noAgent");
      else if (a.status === "refused") setErr(null), setMsg(null), setAnswer({ ...a, answer: a.message });
      else if (a.status === "accepted") fail("m365.pane.slow");
      else setAnswer(a);
    } catch (e) { fail(e instanceof AddinError ? e.key : "m365.err.generic"); }
    finally { setBusy(false); setSlow(false); }
  };

  const text = answer?.answer ?? "";
  const withSources = (s: string) => (answer?.sources.length && !/fuentes|sources|fontes/i.test(s.slice(-400)) ? `${s}\n\n${t("m365.pane.sources")}: ${answer.sources.join(", ")}` : s);
  const act = async (id: string) => {
    if (!answer) return;
    try {
      switch (id) {
        case "copy": await navigator.clipboard.writeText(text); break;
        case "replaceTracked": await word.replaceTracked(text); break;
        case "insert": await word.insert(withSources(text)); break;
        case "newSheet": { const p = sheetPlan(answer); if (!p) return fail("m365.err.generic"); await excel.writeNewSheet(p); break; }
        case "makeSlides": { const p = slidesPlan(answer); if (!p) return fail("m365.err.generic"); await powerpoint.addSlides(p.slides); break; }
        case "intoDraft": await outlook.intoDraft(draftText(text)); break;
        case "replyForm": outlook.openReply(draftText(text)); break;
      }
      say("m365.pane.done");
    } catch { fail(id === "copy" ? "m365.err.generic" : "m365.err.apply"); }
  };

  const trace = safeTraceUrl(answer?.trace_url, appOrigin);
  const sheet = answer && task.format === "sheet" ? sheetPlan(answer) : null;
  const slides = answer && task.format === "slides" ? slidesPlan(answer) : null;
  const actions = task.actions.filter((a) => (a !== "intoDraft" || outlook.isCompose()) && (a !== "replyForm" || !outlook.isCompose()));

  return (
    <div className="grid gap-3" data-testid="addin-pane" data-lang={lang}>
      {me.agents.length === 0 && <p className="text-mute">{t("m365.err.notAgents")}</p>}
      <label className="grid gap-1">
        <select className="rounded-lg border border-line-strong px-2 py-2" data-testid="addin-task" value={taskId} onChange={(e) => setTaskId(e.target.value)}>
          {tasks.map((x) => <option key={x.id} value={x.id}>{t(x.label)}</option>)}
        </select>
      </label>
      <textarea className="min-h-[72px] rounded-lg border border-line-strong px-2 py-2" data-testid="addin-instruction" aria-label={t("m365.pane.instruction")} placeholder={t("m365.pane.instruction")} maxLength={2000} value={instruction} onChange={(e) => setInstruction(e.target.value)} />
      {me.drive && (host === "word" || host === "powerpoint" || (host === "outlook" && outlook.isCompose())) && (
        <Files client={client} host={host} t={t} onText={(s) => { setBaseText(s); say("m365.pane.done"); }} onFail={fail} />
      )}
      <button type="button" className="rounded-md bg-[#0A66C2] px-3 py-2 text-xs font-semibold text-white disabled:opacity-50" data-testid="addin-run" disabled={busy || me.agents.length === 0} onClick={() => void run()}>{t("m365.pane.run")}</button>
      {busy && <p role="status" className="text-mute">{slow ? t("m365.pane.slow") : t("m365.pane.working")}</p>}
      {err && <div role="alert" className="font-semibold text-red-600" data-testid="addin-error">{t(err)}</div>}
      {msg && <div role="status" className="text-green-700">{t(msg)}</div>}
      {answer && (
        <section className="grid gap-2 rounded-lg border border-line p-2" data-testid="addin-answer">
          {answer.agent_name && <div className="text-[12px] font-semibold text-[#0A66C2]">{t("m365.pane.answeredBy", { agent: answer.agent_name })}</div>}
          {sheet ? (
            <div className="overflow-x-auto"><table className="text-[12px]"><tbody>{sheet.values.slice(0, 12).map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="border border-line px-1">{String(c)}</td>)}</tr>)}</tbody></table>{sheet.notes && <p className="mt-1 text-mute">{sheet.notes}</p>}</div>
          ) : slides ? (
            <ol className="grid gap-1 pl-4">{slides.slides.map((s, i) => <li key={i}><b>{s.title}</b><div className="whitespace-pre-wrap text-mute">{s.body}</div>{s.notes && <div className="text-[11.5px] italic text-mute">{t("m365.act.notes")}: {s.notes}</div>}</li>)}</ol>
          ) : <div className="whitespace-pre-wrap" data-testid="addin-text">{text}</div>}
          <div className="text-[12px] text-mute">{answer.sources.length ? `${t("m365.pane.sources")}: ${answer.sources.join(" · ")}` : t("m365.pane.noSources")}</div>
          {trace && <a className="text-[12px] text-[#0A66C2] underline" href={trace} target="_blank" rel="noreferrer">{t("m365.pane.trace")}</a>}
          <div className="flex flex-wrap gap-2">
            {actions.map((a) => <button key={a} type="button" data-testid={`addin-act-${a}`} className="rounded-md border border-line px-3 py-1.5 text-xs font-semibold text-ink2 hover:text-ink" onClick={() => void act(a)}>{t(`m365.act.${a === "copy" ? "copy" : a}`)}</button>)}
          </div>
        </section>
      )}
      <p className="text-[11.5px] text-mute">{t("m365.pane.noSend")}</p>
    </div>
  );
}

/** Files of the company the person can read: insert their text (Word), use one as the base of the slides (PowerPoint) or attach one (Outlook). */
function Files({ client, host, t, onText, onFail }: { client: AddinClient; host: Host; t: (k: string) => string; onText: (s: string) => void; onFail: (k: string) => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<DriveFile[] | null>(null);
  const search = async () => { try { setHits(await client.searchFiles(q.trim())); } catch (e) { onFail(e instanceof AddinError ? e.key : "m365.err.generic"); } };
  const use = async (f: DriveFile) => {
    try {
      if (host === "outlook") { const b = await client.fileBytes(f.file_id); await outlook.attach(f.name, toBase64(b)); onText(""); return; }
      const text = await client.fileText(f.file_id);
      if (host === "word") { await word.insert(text); onText(""); } else onText(text);
    } catch (e) { onFail(e instanceof AddinError ? e.key : "m365.err.apply"); }
  };
  const label = host === "word" ? "m365.files.insertText" : host === "powerpoint" ? "m365.files.useAsSource" : "m365.files.attach";
  return (
    <details className="rounded-lg border border-line p-2" data-testid="addin-files">
      <summary className="cursor-pointer text-[12.5px] font-semibold">{t("m365.files.title")}</summary>
      <div className="mt-2 grid gap-2">
        <div className="flex gap-2">
          <input className="min-w-0 flex-1 rounded-lg border border-line-strong px-2 py-1.5" placeholder={t("m365.files.search")} aria-label={t("m365.files.search")} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void search(); }} />
          <button type="button" className="rounded-md border border-line px-3 text-xs font-semibold" onClick={() => void search()}>{t("m365.files.search")}</button>
        </div>
        {hits?.length === 0 && <p className="text-mute">{t("m365.files.none")}</p>}
        {hits?.map((f) => (
          <div key={f.file_id} className="flex items-center gap-2"><span className="min-w-0 flex-1 truncate">{f.name}</span><button type="button" className="rounded-md border border-line px-2 py-1 text-xs font-semibold" onClick={() => void use(f)}>{t(label)}</button></div>
        ))}
      </div>
    </details>
  );
}
