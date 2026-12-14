"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { docAssetsApi, type PlaybookReply, type TemplateReply } from "@/lib/docAssetsApi";
import {
  blankClause, cleanClauses, linesToList, listToLines, playbookProblem, templateProblem,
  type Clause, type PlaybookVersionRow,
} from "@/lib/docAssetsLogic";
import { fmtBytes } from "@/lib/fileView";

const box = "rounded-[10px] border border-line bg-white p-4";
const field = "w-full rounded-md border border-line bg-white px-2 py-1.5 text-xs text-ink outline-none focus:border-accent";
const primary = "rounded-md border border-accent bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50";
const quiet = "rounded-md border border-line px-3 py-1.5 text-xs font-semibold text-ink2 hover:bg-surface disabled:opacity-50";

/** What one department gives its agents to work the company's way: the clause playbook of its contracts (versioned) and the
 *  PowerPoint template its decks are built on. `office` is the department id ("general" = the whole company). The server
 *  decides who may see and who may change; without permission the form is read-only. */
export function DocAssetsPanel({ office }: { office: string }) {
  return (
    <div className="space-y-4" data-testid="docassets-panel">
      <PlaybookEditor office={office} />
      <TemplateCard office={office} />
    </div>
  );
}

function PlaybookEditor({ office }: { office: string }) {
  const { t, locale } = useT();
  const [reply, setReply] = useState<PlaybookReply | null>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [clauses, setClauses] = useState<Clause[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [denied, setDenied] = useState(false);

  const load = useCallback(() => {
    setDenied(false);
    docAssetsApi.playbook(office).then((r) => {
      setReply(r);
      setName(r.playbook?.name ?? "");
      setClauses((r.playbook?.clauses ?? []).map((c) => ({ ...c, fallbacks: c.fallbacks ?? [], red_lines: c.red_lines ?? [] })));
      setNote("");
    }).catch(() => { setReply(null); setDenied(true); });
  }, [office]);
  useEffect(() => { load(); }, [load]);

  const can = !!reply?.can_manage;
  const upd = (i: number, p: Partial<Clause>) => setClauses((cs) => cs.map((c, j) => (j === i ? { ...c, ...p } : c)));
  const problem = playbookProblem(clauses);

  async function save() {
    if (problem) return;
    setBusy(true); setMsg(null);
    try {
      const p = await docAssetsApi.savePlaybook(office, { name, note, clauses: cleanClauses(clauses) });
      setMsg({ ok: true, text: t("playbook.saved", { v: p.version }) });
      load();
    } catch { setMsg({ ok: false, text: t("playbook.saveError") }); } finally { setBusy(false); }
  }
  async function openVersion(v: PlaybookVersionRow) {
    try {
      const p = await docAssetsApi.playbookVersion(office, v.version);
      setName(p.name); setClauses(p.clauses.map((c) => ({ ...c, fallbacks: c.fallbacks ?? [], red_lines: c.red_lines ?? [] })));
      setMsg({ ok: true, text: t("playbook.loadedVersion", { v: v.version }) });
    } catch { setMsg({ ok: false, text: t("playbook.saveError") }); }
  }

  if (denied) return <section className={box}><p className="text-xs text-mute">{t("assets.noAccess")}</p></section>;
  if (!reply) return <section className={box}><p className="text-xs text-mute">{t("drive.loading")}</p></section>;
  const cur = reply.playbook;
  const problemText = problem ? t(`playbook.problem.${problem.problem}`, { n: problem.index + 1 }) : "";
  return (
    <section className={box} aria-labelledby="pb-title">
      <h2 id="pb-title" className="text-sm font-semibold text-ink">{t("playbook.title")}</h2>
      <p className="mt-1 text-xs leading-relaxed text-mute">{t("playbook.intro")}</p>
      {cur && (
        <p className="mt-2 text-[11px] text-mute" data-testid="playbook-current">
          {t("playbook.current", { v: cur.version })}{cur.from_department ? ` · ${t("playbook.inherited", { dept: cur.from_department })}` : ""}
        </p>
      )}
      {!cur && <p className="mt-2 rounded-md bg-surface px-2 py-1.5 text-xs text-ink2">{t("playbook.none")}</p>}
      <div className="mt-3 space-y-3">
        <label className="block text-[11px] font-semibold text-ink2">{t("playbook.name")}
          <input className={`${field} mt-1 font-normal`} value={name} disabled={!can} onChange={(e) => setName(e.target.value)} maxLength={200} />
        </label>
        {clauses.map((c, i) => (
          <fieldset key={i} className="rounded-md border border-line p-3" disabled={!can}>
            <legend className="px-1 text-[11px] font-semibold text-mute">{t("playbook.clauseN", { n: i + 1 })}</legend>
            <div className="grid gap-2">
              <label className="text-[11px] font-semibold text-ink2">{t("playbook.type")}
                <input className={`${field} mt-1 font-normal`} value={c.type} onChange={(e) => upd(i, { type: e.target.value })} maxLength={200} placeholder={t("playbook.typeHint")} />
              </label>
              <label className="text-[11px] font-semibold text-ink2">{t("playbook.standard")}
                <textarea rows={2} className={`${field} mt-1 font-normal`} value={c.standard} onChange={(e) => upd(i, { standard: e.target.value })} />
              </label>
              <label className="text-[11px] font-semibold text-ink2">{t("playbook.fallbacks")}
                <textarea rows={2} className={`${field} mt-1 font-normal`} value={listToLines(c.fallbacks)} onChange={(e) => upd(i, { fallbacks: linesToList(e.target.value) })} placeholder={t("playbook.onePerLine")} />
              </label>
              <label className="text-[11px] font-semibold text-ink2">{t("playbook.redLines")}
                <textarea rows={2} className={`${field} mt-1 font-normal`} value={listToLines(c.red_lines)} onChange={(e) => upd(i, { red_lines: linesToList(e.target.value) })} placeholder={t("playbook.onePerLine")} />
              </label>
            </div>
            {can && <button type="button" className="mt-2 text-[11px] font-semibold text-err hover:underline" onClick={() => setClauses((cs) => cs.filter((_, j) => j !== i))}>{t("playbook.removeClause")}</button>}
          </fieldset>
        ))}
        {can && (
          <>
            <button type="button" className={quiet} onClick={() => setClauses((cs) => [...cs, blankClause()])}>{t("playbook.addClause")}</button>
            <label className="block text-[11px] font-semibold text-ink2">{t("playbook.note")}
              <input className={`${field} mt-1 font-normal`} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder={t("playbook.noteHint")} />
            </label>
            {problem && <p role="status" className="text-[11px] text-warn">{problemText}</p>}
            <button type="button" className={primary} disabled={busy || !!problem} onClick={save}>{t("playbook.save")}</button>
          </>
        )}
        {!can && <p className="text-[11px] text-mute">{t("assets.readOnly")}</p>}
        {msg && <div role={msg.ok ? "status" : "alert"} className={`rounded-md px-2 py-1 text-[11px] ${msg.ok ? "bg-ok/10 text-ok" : "bg-err/10 text-err"}`}>{msg.text}</div>}
      </div>
      {reply.versions.length > 0 && (
        <div className="mt-4 border-t border-line pt-3">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("playbook.versions")}</h3>
          <ul className="mt-1.5 space-y-1">
            {reply.versions.map((v) => (
              <li key={v.version} className="flex items-center gap-2 text-xs text-ink2">
                <span className="font-semibold">v{v.version}</span>
                <span className="text-mute">{new Date(v.created_at).toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" })}{v.created_by ? ` · ${v.created_by}` : ""}</span>
                {v.note && <span className="truncate text-mute">— {v.note}</span>}
                <button type="button" className="ml-auto text-[11px] font-semibold text-accent hover:underline" onClick={() => openVersion(v)}>{t("playbook.view")}</button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function TemplateCard({ office }: { office: string }) {
  const { t } = useT();
  const [reply, setReply] = useState<TemplateReply | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const load = useCallback(() => { docAssetsApi.template(office).then(setReply).catch(() => setReply(null)); }, [office]);
  useEffect(() => { load(); }, [load]);

  async function pick(f: File | undefined) {
    if (!f) return;
    const p = templateProblem(f.name, f.size);
    if (p) { setMsg({ ok: false, text: t(`template.problem.${p}`) }); return; }
    setBusy(true); setMsg(null);
    try { await docAssetsApi.uploadTemplate(office, f); setMsg({ ok: true, text: t("template.saved") }); load(); }
    catch (e) { setMsg({ ok: false, text: e instanceof Error && e.message === "upload" ? t("template.error") : errorText(e) }); }
    finally { setBusy(false); if (input.current) input.current.value = ""; }
  }
  async function remove() {
    setBusy(true); setMsg(null);
    try { await docAssetsApi.deleteTemplate(office); setMsg({ ok: true, text: t("template.removed") }); load(); }
    catch { setMsg({ ok: false, text: t("template.error") }); } finally { setBusy(false); }
  }

  if (!reply) return null;
  const tp = reply.template;
  return (
    <section className={box} aria-labelledby="tpl-title">
      <h2 id="tpl-title" className="text-sm font-semibold text-ink">{t("template.title")}</h2>
      <p className="mt-1 text-xs leading-relaxed text-mute">{t("template.intro")}</p>
      {tp ? (
        <div className="mt-3 text-xs text-ink2" data-testid="template-current">
          <div className="font-semibold">{tp.file_name} <span className="font-normal text-mute">· {fmtBytes(tp.size)}{tp.from_department ? ` · ${t("playbook.inherited", { dept: tp.from_department })}` : ""}</span></div>
          <div className="mt-1 text-[11px] text-mute">{t("template.layouts")}: {tp.layouts.join(", ")}</div>
        </div>
      ) : <p className="mt-2 rounded-md bg-surface px-2 py-1.5 text-xs text-ink2">{t("template.none")}</p>}
      {reply.can_manage ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <input ref={input} type="file" accept=".potx,.pptx" className="sr-only" aria-label={t("template.upload")} onChange={(e) => pick(e.target.files?.[0])} />
          <button type="button" className={primary} disabled={busy} onClick={() => input.current?.click()}>{tp && !tp.from_department ? t("template.replace") : t("template.upload")}</button>
          {tp && !tp.from_department && <button type="button" className={quiet} disabled={busy} onClick={remove}>{t("template.remove")}</button>}
        </div>
      ) : <p className="mt-2 text-[11px] text-mute">{t("assets.readOnly")}</p>}
      {msg && <div role={msg.ok ? "status" : "alert"} className={`mt-2 rounded-md px-2 py-1 text-[11px] ${msg.ok ? "bg-ok/10 text-ok" : "bg-err/10 text-err"}`}>{msg.text}</div>}
    </section>
  );
}
