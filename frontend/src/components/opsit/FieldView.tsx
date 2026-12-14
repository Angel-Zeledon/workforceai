"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import { useSession } from "@/lib/session";
import { opsitApi, type Capture, type MaintNotice, type Sop, type SopRun } from "@/lib/opsitApi";
import { Outbox, b64, fromB64, idbStore, isNetworkError, memoryStore, type Draft, type OutboxStore } from "@/lib/outbox";
import { FIELD_ACTIONS, confirmNeeds, warningKey, type FieldAction } from "@/lib/opsitLogic";
import { isItOffice, isOperationsOffice } from "@/lib/departmentHomeLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { VoiceDictation } from "../automation/VoiceDictation";
import { Card } from "./ui";

/** «Campo»: the phone-first view for people who work standing up. Big buttons for the department's top actions, a photo
 *  becomes a table the person checks cell by cell before anything is used, voice, and an outbox of DRAFTS that waits for
 *  signal (encrypted in the browser, cleared at logout; see lib/outbox.ts). Nothing is stored here but what the person wrote. */

/** Shrinks a photo so it travels over a weak connection: at most 1600 px, JPEG. */
export async function shrink(file: Blob): Promise<Blob> {
  try {
    const bmp = await createImageBitmap(file);
    const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
    c.getContext("2d")?.drawImage(bmp, 0, 0, c.width, c.height);
    const out = await new Promise<Blob | null>((res) => c.toBlob(res, "image/jpeg", 0.82));
    return out ?? file;
  } catch { return file; }
}

const ICON: Record<FieldAction["id"], string> = { count: "M4 7h16M4 12h16M4 17h10", delivery: "M3 7l9-4 9 4v10l-9 4-9-4z", label: "M4 4h8l8 8-8 8-8-8z", notice: "M12 3l9 16H3z M12 10v4 M12 17v.5", ticket: "M4 6h16v10H8l-4 4z", procedure: "M5 4h14v16H5z M8 9h8 M8 13h8" };

export function FieldView() {
  const { t } = useT();
  const user = useSession((s) => s.user);
  const [dept, setDept] = useState("");
  const [choices, setChoices] = useState<{ id: string; name: string }[]>([]);
  const [action, setAction] = useState<FieldAction["id"] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [queued, setQueued] = useState<Draft[]>([]);
  const [note, setNote] = useState("");
  const store = useRef<OutboxStore | null>(null);
  const box = useRef<Outbox | null>(null);

  useEffect(() => {
    officesApi.list().then((r) => {
      const mine = r.offices.filter((o) => o.is_member && !o.general).map((o) => ({ id: o.id, name: o.name }));
      const pref = mine.filter((o) => isOperationsOffice(o.name) || isItOffice(o.name));
      const list = pref.length ? pref : mine;
      setChoices(list); setDept((d) => d || list[0]?.id || "");
    }).catch(setErr);
  }, []);

  useEffect(() => {
    if (!user) return;
    store.current = idbStore() ?? memoryStore();
    box.current = new Outbox(store.current, user.id);
    box.current.list().then(setQueued).catch(() => setQueued([]));
  }, [user]);

  const refresh = useCallback(() => { box.current?.list().then(setQueued).catch(() => undefined); }, []);

  const send = useCallback(async (d: Draft) => {
    const p = d.payload;
    if (d.kind === "ticket") await opsitApi.openTicket({ title: p.title ?? "", description: p.text ?? "", impact: 2, urgency: 2, source: "desk" });
    else if (d.kind === "notice") await opsitApi.capture({ dept: p.dept ?? "", kind: "maintenance", text: p.text });
    else await opsitApi.capture({ dept: p.dept ?? "", kind: p.kind ?? "count_sheet", shift: p.shift, image: new Blob([fromB64(p.image_b64 ?? "") as BlobPart], { type: p.mime || "image/jpeg" }), name: p.name });
  }, []);

  const flush = useCallback(async () => {
    if (!box.current) return;
    const r = await box.current.flush(send, isNetworkError);
    refresh();
    if (r.sent) setNote(t("oi.field.sentNow", { n: r.sent }));
    if (r.stuck.length) setErr(r.stuck[0].error);
  }, [send, refresh, t]);

  useEffect(() => {
    const on = () => { void flush(); };
    window.addEventListener("online", on);
    if (navigator.onLine) void flush();
    return () => window.removeEventListener("online", on);
  }, [flush, user]);

  /** Keeps a draft for later: used when there is no signal. */
  const keep = useCallback(async (kind: "ticket" | "notice" | "photo", payload: Draft["payload"]) => {
    try { await box.current?.add(kind, payload); setNote(t("oi.field.kept")); refresh(); } catch (e) { setErr(e); }
  }, [refresh, t]);

  const actions = useMemo(() => FIELD_ACTIONS, []);

  if (!user) return null;
  return (
    <div className="mx-auto grid max-w-xl gap-3 p-3 sm:p-4" data-testid="field-view">
      <header>
        <h1 className="text-lg font-semibold text-ink">{t("oi.field.title")}</h1>
        <p className="text-[12.5px] text-mute">{t("oi.field.sub")}</p>
      </header>
      {choices.length > 1 && (
        <select className={inputCls} value={dept} onChange={(e) => setDept(e.target.value)} aria-label={t("oi.field.dept")} data-testid="field-dept">
          {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      )}
      {!dept && <p className="rounded-[10px] border border-line bg-panel p-3 text-[13px] text-ink2">{t("oi.field.noDept")}</p>}
      {note && <p role="status" className="rounded-md bg-accent-soft px-3 py-2 text-[13px] text-accent" data-testid="field-note">{note}</p>}
      <ErrorNote err={err} />
      {dept && !action && (
        <div className="grid grid-cols-2 gap-3" data-testid="field-actions">
          {actions.map((a) => (
            <button key={a.id} type="button" onClick={() => { setAction(a.id); setNote(""); setErr(null); }} data-testid={`field-${a.id}`}
              className="flex min-h-28 flex-col items-center justify-center gap-2 rounded-[10px] border border-line bg-panel p-3 text-center text-[15px] font-semibold text-ink active:bg-accent-soft">
              <svg width={30} height={30} viewBox="0 0 24 24" fill="none" stroke="#0A66C2" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICON[a.id]} /></svg>
              {t(`oi.field.a.${a.id}`)}
            </button>
          ))}
        </div>
      )}
      {dept && action && (
        <div className="grid gap-3">
          <button type="button" className={`${btnGhost} justify-self-start`} onClick={() => { setAction(null); setErr(null); }} data-testid="field-back">← {t("oi.field.back")}</button>
          {(action === "count" || action === "delivery" || action === "label") && <PhotoFlow dept={dept} action={FIELD_ACTIONS.find((a) => a.id === action)!} keep={keep} done={() => setAction(null)} />}
          {action === "notice" && <NoticeFlow dept={dept} keep={keep} done={() => setAction(null)} />}
          {action === "ticket" && <TicketFlow keep={keep} done={() => setAction(null)} />}
          {action === "procedure" && <ProcedureFlow dept={dept} />}
        </div>
      )}
      {!action && dept && <ToReview dept={dept} />}
      {queued.length > 0 && (
        <Card title={t("oi.field.queue", { n: queued.length })} hint={t("oi.field.queueHint")} testid="field-queue">
          {queued.map((d) => (
            <div key={d.id} className="flex items-center justify-between gap-2 text-[13px]">
              <span className="min-w-0 truncate">{t(`oi.field.k.${d.kind}`)} · {d.payload.title || d.payload.text?.slice(0, 40) || d.payload.name || ""}</span>
              <button type="button" className={btnGhost} onClick={async () => { await box.current?.remove(d.id); refresh(); }}>{t("oi.field.discard")}</button>
            </div>
          ))}
          <button type="button" className={btnPrimary} onClick={() => void flush()} data-testid="field-flush">{t("oi.field.sendNow")}</button>
        </Card>
      )}
    </div>
  );
}

type Keep = (kind: "ticket" | "notice" | "photo", payload: Draft["payload"]) => Promise<void>;

/** Photo to table: the person reviews every cell, doubtful ones are marked, and only then is it confirmed. */
function PhotoFlow({ dept, action, keep, done }: { dept: string; action: FieldAction; keep: Keep; done: () => void }) {
  const { t } = useT();
  const [cap, setCap] = useState<Capture | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [shift, setShift] = useState("");

  async function onFile(f: File | undefined) {
    if (!f) return;
    setBusy(true); setErr(null);
    const img = await shrink(f);
    try {
      setCap(await opsitApi.capture({ dept, kind: action.cap!, shift, image: img, name: f.name }));
    } catch (e) {
      if (isNetworkError(e)) { await keep("photo", { dept, kind: action.cap, shift, name: f.name, mime: "image/jpeg", image_b64: b64(new Uint8Array(await img.arrayBuffer())) }); done(); }
      else setErr(e);
    } finally { setBusy(false); }
  }

  if (cap) return <CaptureReview cap={cap} done={done} />;
  return (
    <Card title={t(`oi.field.a.${action.id}`)} hint={t("oi.field.photoHint")}>
      {action.id === "count" && (
        <select className={inputCls} value={shift} onChange={(e) => setShift(e.target.value)} aria-label={t("oi.field.shift")}>
          <option value="">{t("oi.field.shift")}</option><option value="day">{t("oi.field.day")}</option><option value="night">{t("oi.field.night")}</option>
        </select>
      )}
      <label className={`${btnPrimary} min-h-14 text-[15px]`}>
        {busy ? t("oi.field.reading") : t("oi.field.takePhoto")}
        <input type="file" accept="image/*" capture="environment" className="sr-only" disabled={busy} onChange={(e) => void onFile(e.target.files?.[0])} data-testid="field-file" />
      </label>
      <ErrorNote err={err} />
    </Card>
  );
}

/** The review of a capture that is still a draft, whether it was just taken or waits on the server from before: a table is
 *  checked cell by cell (doubtful ones marked and acknowledged), a maintenance notice field by field. Nothing is used until it
 *  is confirmed here; the person can also discard it. */
export function CaptureReview({ cap, done }: { cap: Capture; done: () => void }) {
  const { t } = useT();
  const [rows, setRows] = useState<string[][]>(cap.rows ?? []);
  const [notice, setNotice] = useState<MaintNotice | null>(cap.notice ?? null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [ackF, setAckF] = useState(false);
  const [ackW, setAckW] = useState(false);
  const flagged = useMemo(() => new Set((cap.flags ?? []).map((f) => `${f.row}:${f.col}`)), [cap]);
  const need = notice ? null : confirmNeeds(cap, ackF, ackW);

  async function confirm() {
    setBusy(true); setErr(null);
    try { await opsitApi.confirm(cap.id, notice ? { notice } : { header: cap.header, rows, ack_flags: ackF, ack_warning: ackW }); done(); } catch (e) { setErr(e); } finally { setBusy(false); }
  }
  const discard = async () => { await opsitApi.discard(cap.id).catch(() => undefined); done(); };

  if (notice) {
    const set = (k: keyof MaintNotice, v: string) => setNotice((cur) => (cur ? { ...cur, [k]: v } : cur));
    return (
      <Card title={t("oi.field.review")} hint={t("oi.field.noticeReview")} testid="field-notice-review">
        {notice.safety && <p className="rounded-md bg-err/10 px-2 py-1.5 text-[13px] font-semibold text-err">{t("oi.field.safety")}</p>}
        {(["equipment", "location", "symptom"] as const).map((k) => (
          <label key={k} className="grid gap-0.5 text-[12px] text-mute">{t(`oi.field.n.${k}`)}
            <input className={`${inputCls} text-[15px]`} value={notice[k]} onChange={(e) => set(k, e.target.value)} />
          </label>
        ))}
        <label className="grid gap-0.5 text-[12px] text-mute">{t("oi.field.n.priority")}
          <select className={inputCls} value={notice.priority} onChange={(e) => set("priority", e.target.value)}>
            <option value="low">{t("oi.field.p.low")}</option><option value="medium">{t("oi.field.p.medium")}</option><option value="high">{t("oi.field.p.high")}</option>
          </select>
        </label>
        {notice.questions.map((q, i) => <p key={i} className="text-[12.5px] text-ink2">• {q}</p>)}
        <ErrorNote err={err} />
        <div className="flex gap-2">
          <button type="button" className={`${btnPrimary} min-h-12 flex-1`} disabled={busy} onClick={() => void confirm()} data-testid="field-notice-confirm">{t("oi.field.confirm")}</button>
          <button type="button" className={`${btnGhost} min-h-12`} onClick={() => void discard()} data-testid="field-discard">{t("oi.field.discard")}</button>
        </div>
      </Card>
    );
  }
  return (
    <Card title={t("oi.field.review")} hint={t("oi.field.reviewHint")} testid="field-review">
      {(cap.warnings ?? []).map((w) => <p key={w} className="rounded-md bg-amber-500/10 px-2 py-1 text-[12.5px] text-amber-800">{t(warningKey(w))}</p>)}
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead><tr>{cap.header.map((h, i) => <th key={i} className="border-b border-line px-1 py-1 text-left text-mute">{h}</th>)}</tr></thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={ri}>{cap.header.map((_, ci) => (
                <td key={ci} className="p-0.5">
                  <input value={r[ci] ?? ""} inputMode={ci > 0 ? "decimal" : "text"} aria-label={`${ri + 1}.${ci + 1}`}
                    onChange={(e) => setRows((cur) => cur.map((x, i) => (i === ri ? Object.assign([...x], { [ci]: e.target.value }) : x)))}
                    className={`w-full min-w-14 rounded-md border px-1.5 py-1.5 text-[14px] ${flagged.has(`${ri}:${ci}`) ? "border-amber-500 bg-amber-500/10" : "border-line"}`} />
                </td>
              ))}</tr>
            ))}
          </tbody>
        </table>
      </div>
      {(cap.flags ?? []).length > 0 && <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={ackF} onChange={(e) => setAckF(e.target.checked)} data-testid="field-ack-flags" />{t("oi.field.ackFlags")}</label>}
      {(cap.warnings ?? []).length > 0 && <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={ackW} onChange={(e) => setAckW(e.target.checked)} />{t("oi.field.ackWarn")}</label>}
      <ErrorNote err={err} />
      <div className="flex gap-2">
        <button type="button" className={`${btnPrimary} min-h-12 flex-1`} disabled={busy || need !== null} onClick={() => void confirm()} data-testid="field-confirm">{t("oi.field.confirm")}</button>
        <button type="button" className={`${btnGhost} min-h-12`} onClick={() => void discard()} data-testid="field-discard">{t("oi.field.discard")}</button>
      </div>
    </Card>
  );
}

/** A maintenance notice from a sentence (voice or typed) and, if wanted, a photo of the equipment. */
function NoticeFlow({ dept, keep, done }: { dept: string; keep: Keep; done: () => void }) {
  const { t } = useT();
  const [text, setText] = useState("");
  const [cap, setCap] = useState<Capture | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function draft() {
    setBusy(true); setErr(null);
    try {
      setCap(await opsitApi.capture({ dept, kind: "maintenance", text }));
    } catch (e) {
      if (isNetworkError(e)) { await keep("notice", { dept, text }); done(); } else setErr(e);
    } finally { setBusy(false); }
  }
  if (cap?.notice) return <CaptureReview cap={cap} done={done} />;
  return (
    <Card title={t("oi.field.a.notice")} hint={t("oi.field.noticeHint")}>
      <textarea className={`${inputCls} min-h-28 text-[15px]`} value={text} onChange={(e) => setText(e.target.value)} placeholder={t("oi.field.noticePh")} data-testid="field-notice-text" />
      <div className="flex items-center gap-2"><VoiceDictation office={dept} onText={(x) => setText((c) => (c ? `${c} ${x}` : x))} /><span className="text-[12px] text-mute">{t("oi.field.voice")}</span></div>
      <ErrorNote err={err} />
      <button type="button" className={`${btnPrimary} min-h-12`} disabled={busy || text.trim().length < 3} onClick={() => void draft()} data-testid="field-notice-go">{t("oi.field.makeDraft")}</button>
    </Card>
  );
}

function TicketFlow({ keep, done }: { keep: Keep; done: () => void }) {
  const { t } = useT();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true); setErr(null);
    try { await opsitApi.openTicket({ title, description: text, impact: 2, urgency: 2, source: "desk" }); done(); }
    catch (e) { if (isNetworkError(e)) { await keep("ticket", { title, text }); done(); } else setErr(e); }
    finally { setBusy(false); }
  }
  return (
    <Card title={t("oi.field.a.ticket")} hint={t("oi.field.ticketHint")}>
      <input className={`${inputCls} text-[15px]`} value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t("oi.field.ticketTitle")} data-testid="field-ticket-title" />
      <textarea className={`${inputCls} min-h-24 text-[15px]`} value={text} onChange={(e) => setText(e.target.value)} placeholder={t("oi.field.ticketText")} />
      <VoiceDictation office="" onText={(x) => setText((c) => (c ? `${c} ${x}` : x))} />
      <ErrorNote err={err} />
      <button type="button" className={`${btnPrimary} min-h-12`} disabled={busy || title.trim().length < 3} onClick={() => void go()} data-testid="field-ticket-go">{t("oi.field.send")}</button>
    </Card>
  );
}

/** A published procedure, step by step with big check boxes. An expired one is refused by the server and says who owns it. */
function ProcedureFlow({ dept }: { dept: string }) {
  const { t } = useT();
  const [sops, setSops] = useState<Sop[] | null>(null);
  const [run, setRun] = useState<SopRun | null>(null);
  const [sop, setSop] = useState<Sop | null>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => { opsitApi.sops(dept).then((r) => setSops(r.sops.filter((s) => s.status === "published"))).catch(setErr); }, [dept]);
  async function start(s: Sop) { setErr(null); try { setSop(await opsitApi.sop(s.id)); setRun(await opsitApi.startRun(s.id)); } catch (e) { setErr(e); } }
  async function tick(n: number, na: boolean) { if (!run) return; try { setRun(await opsitApi.runStep(run.id, n, na, na ? t("oi.field.na") : "")); } catch (e) { setErr(e); } }
  if (run && sop) {
    const state = new Map(run.steps.map((s) => [s.n, s]));
    return (
      <Card title={run.title} hint={run.status === "completed" ? t("oi.field.runDone") : undefined} testid="field-run">
        {sop.steps.map((s) => (
          <label key={s.n} className="flex items-start gap-3 rounded-md border border-line p-2 text-[15px]">
            <input type="checkbox" className="mt-1 h-6 w-6" checked={!!state.get(s.n)?.done} disabled={!!state.get(s.n)?.done} onChange={() => void tick(s.n, false)} />
            <span>{s.safety && <strong className="text-err">{t("oi.field.safetyStep")} </strong>}{s.text}{s.check ? <em className="block text-[12.5px] text-mute">{t("oi.field.check")}: {s.check}</em> : null}</span>
          </label>
        ))}
        <ErrorNote err={err} />
      </Card>
    );
  }
  return (
    <Card title={t("oi.field.a.procedure")}>
      {!sops && !err && <p className="text-[13px] text-mute">{t("oi.loading")}</p>}
      {sops?.length === 0 && <p className="text-[13px] text-mute">{t("oi.field.noSops")}</p>}
      {sops?.map((s) => (
        <button key={s.id} type="button" className={`${btnGhost} min-h-12 justify-between text-[15px]`} onClick={() => void start(s)}>
          <span>{s.title}</span>{s.validity === "expired" && <span className="text-err">{t("oi.v.expired")}</span>}
        </button>
      ))}
      <ErrorNote err={err} />
    </Card>
  );
}

/** Captures taken but not confirmed yet: a draft on the server that nothing uses until the person checks it. They can be
 *  reviewed and confirmed from here (not only discarded): a reading that came in while the signal was weak, or on another phone. */
function ToReview({ dept }: { dept: string }) {
  const { t } = useT();
  const [list, setList] = useState<Capture[]>([]);
  const [open, setOpen] = useState<Capture | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => { opsitApi.captures(dept).then((r) => setList(r.captures.filter((c) => c.status === "draft"))).catch(() => setList([])); }, [dept, tick]);
  if (open) return <CaptureReview cap={open} done={() => { setOpen(null); setTick((n) => n + 1); }} />;
  if (!list.length) return null;
  return (
    <Card title={t("oi.field.toReview", { n: list.length })} hint={t("oi.field.toReviewHint")} testid="field-toreview">
      {list.map((c) => (
        <div key={c.id} className="flex items-center justify-between gap-2 text-[13px]" data-testid="field-toreview-row">
          <span>{t(`oi.field.ck.${c.kind}`)}</span>
          <span className="flex gap-2">
            <button type="button" className={btnPrimary} data-testid="field-toreview-open" onClick={() => { setErr(null); opsitApi.capture_get(c.id).then(setOpen).catch(setErr); }}>{t("oi.field.reviewIt")}</button>
            <button type="button" className={btnGhost} onClick={async () => { await opsitApi.discard(c.id).catch(() => undefined); setTick((n) => n + 1); }}>{t("oi.field.discard")}</button>
          </span>
        </div>
      ))}
      <ErrorNote err={err} />
    </Card>
  );
}
