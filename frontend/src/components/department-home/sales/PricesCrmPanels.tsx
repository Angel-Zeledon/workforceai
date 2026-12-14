"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { trOr, trOrKey, useT } from "@/lib/i18n";
import { argVars, codeKey } from "@/lib/serverText";
import { useSession } from "@/lib/session";
import { salesApi, type PriceList, type QuotedLine, type Review } from "@/lib/salesApi";
import { batchable, byOwner, money, type SalesChange } from "@/lib/salesLogic";
import { Btn, Empty, Loading, timeAgo } from "../../ui";
import { Badge, card, field, FilePick, Notice, Section, useRun } from "./shared";

/** «Listas de precios»: the price lists of the department (with validity, floor and customer lists) and a quote check: the
 *  agent only quotes from the current list, with the list and row cited, never an expired price or one under the floor. */
export function PricesPanel({ office, canManage }: { office: string; canManage: boolean }) {
  const { t } = useT();
  const [lists, setLists] = useState<PriceList[] | null>(null);
  const { busy, err, run, setErr } = useRun();
  const [name, setName] = useState("");
  const [customer, setCustomer] = useState("");
  const [text, setText] = useState("");
  const [out, setOut] = useState<QuotedLine[] | null>(null);

  const load = useCallback(() => { salesApi.lists(office).then((r) => { setLists(r); setErr(null); }).catch((e) => { setErr(e); setLists((x) => x ?? []); }); }, [office, setErr]);
  useEffect(load, [load]);

  const lines = useMemo(() => text.split("\n").map((l) => l.split(/[,;\t]/).map((x) => x.trim())).filter((p) => p[0])
    .map((p) => ({ sku: p[0], qty: Number((p[1] || "1").replace(",", ".")) || 1, ...(p[2] ? { offered_price: Number(p[2].replace(",", ".")) } : {}) })), [text]);

  return (
    <div data-testid="sv-prices">
      <Notice err={err} onRetry={load} />
      <Section title={t("sv.prices.title")} hint={t("sv.prices.hint")}
        actions={canManage && <>
          <input className={`${field} !w-44`} placeholder={t("sv.prices.name")} value={name} onChange={(e) => setName(e.target.value)} />
          <FilePick label={t("sv.prices.import")} disabled={busy === "imp" || !name.trim()} onFile={(f) => void run("imp", () => salesApi.importList(office, name.trim(), f), () => { setName(""); load(); })} />
        </>}>
        {lists === null ? <Loading /> : lists.length === 0 ? <Empty>{t("sv.prices.empty")}</Empty> : (
          <ul className="space-y-2">
            {lists.map((l) => (
              <li key={l.id} className={card}>
                <div className="flex flex-wrap items-center gap-2 text-[12px]">
                  <span className="text-[13.5px] font-semibold text-ink">{l.name}</span>
                  <Badge tone="accent">{t("sv.prices.version", { n: l.version })}</Badge>
                  <Badge tone={l.active ? "ok" : "mute"}>{l.active ? t("sv.prices.current") : t("sv.prices.old")}</Badge>
                  <span className="text-mute">{t("sv.prices.rows", { n: l.row_count })} · {timeAgo(l.imported_at)}</span>
                </div>
                {!!l.issues?.length && <p className="mt-1 text-[12px] text-amber-700">{t("sv.prices.issues", { n: l.issues.length })}</p>}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title={t("sv.quote.title")} hint={t("sv.quote.hint")}>
        <div className={`${card} space-y-2`}>
          <input className={field} placeholder={t("sv.quote.customer")} value={customer} onChange={(e) => setCustomer(e.target.value)} />
          <textarea className={field} rows={3} placeholder={t("sv.quote.lines")} value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex flex-wrap gap-2">
            <Btn kind="primary" disabled={busy !== "" || lines.length === 0} onClick={() => void run("q", async () => setOut((await salesApi.quote(office, customer, lines)).lines))}>{t("sv.quote.check")}</Btn>
            <Btn disabled={busy !== "" || lines.length === 0} onClick={() => void run("qf", () => salesApi.quoteFile(office, customer, lines))}>{t("sv.quote.file")}</Btn>
          </div>
          {out && (
            <ul className="space-y-1.5 text-[12.5px]" data-testid="sv-quote-out">
              {out.map((l, i) => (
                <li key={i} className="rounded-lg bg-panel2 p-2">
                  <span className="font-semibold text-ink">{l.sku}</span>{" "}
                  {l.status === "ok" ? <Badge tone="ok">{t("sv.quote.ok")}</Badge> : <Badge tone="err">{t(`sv.quote.st.${l.status}`)}</Badge>}
                  {l.status === "ok" ? <span className="ml-2 text-ink2">{money(l.price ?? 0)} × {l.qty} = {money(l.total ?? 0)}{l.cite ? ` · ${l.cite.list_name} v${l.cite.version}, ${t("sv.quote.row", { n: l.cite.line })}` : ""}</span>
                    : <p className="mt-0.5 text-ink2">{trOrKey(codeKey("sv.quote.msg.", l.status), "sv.quote.msg.other", argVars(l.args))}</p>}
                </li>
              ))}
            </ul>
          )}
        </div>
      </Section>
    </div>
  );
}

const FIELD_CHOICES = ["next_step", "close_date", "stage", "notes"];

/** «CRM»: what the agents and the weekly review propose to change in the CRM. Nothing is written until the owner of the
 *  record approves it; the owner can approve everything of theirs in one go. Reads only otherwise. */
export function CrmPanel({ office, canManage }: { office: string; canManage: boolean }) {
  const { t } = useT();
  const me = useSession((s) => s.user?.id) ?? "";
  const [rows, setRows] = useState<SalesChange[] | null>(null);
  const [profiles, setProfiles] = useState<{ id: string; name: string }[]>([]);
  const [set, setSet] = useState<{ profile: string; allowed_fields: string[] } | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [stage, setStage] = useState("");
  const { busy, err, run, setErr } = useRun();

  const load = useCallback(() => {
    salesApi.changes(office).then((r) => { setRows(r); setErr(null); }).catch((e) => { setErr(e); setRows((x) => x ?? []); });
    salesApi.crmSettings(office).then(setSet).catch(() => setSet(null));
  }, [office, setErr]);
  useEffect(() => { load(); salesApi.crmProfiles().then((p) => setProfiles(p.profiles)).catch(() => setProfiles([])); }, [load]);

  const pending = (rows ?? []).filter((c) => c.status === "proposed");
  const mine = batchable(rows ?? [], me);
  const groups = byOwner(rows ?? []);

  return (
    <div data-testid="sv-crm">
      <Notice err={err} onRetry={load} />
      {canManage && (
        <Section title={t("sv.crm.conn")} hint={t("sv.crm.conn.hint")}>
          <div className={`${card} space-y-2`}>
            <select className={`${field} !w-auto`} value={set?.profile ?? ""} onChange={(e) => setSet({ profile: e.target.value, allowed_fields: set?.allowed_fields ?? [] })}>
              <option value="">{t("sv.crm.none")}</option>
              {profiles.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <div className="flex flex-wrap gap-3 text-[12.5px]">
              {FIELD_CHOICES.map((f) => (
                <label key={f} className="inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={set?.allowed_fields?.includes(f) ?? false}
                    onChange={(e) => setSet({ profile: set?.profile ?? "", allowed_fields: e.target.checked ? [...(set?.allowed_fields ?? []), f] : (set?.allowed_fields ?? []).filter((x) => x !== f) })} />
                  {t(`sv.crm.field.${f}`)}
                </label>
              ))}
            </div>
            <Btn kind="primary" disabled={busy !== "" || !set?.profile} onClick={() => void run("set", () => salesApi.setCrm(office, set!.profile, set!.allowed_fields), load)}>{t("sv.save")}</Btn>
          </div>
        </Section>
      )}
      <Section title={t("sv.crm.title")} help="crmChanges" hint={t("sv.crm.hint")}
        actions={mine.length > 0 && <Btn kind="primary" data-testid="sv-crm-batch" disabled={busy !== ""} onClick={() => void run("batch", () => salesApi.decideBatch(office, mine.map((c) => c.id), true), load)}>{t("sv.crm.approveMine", { n: mine.length })}</Btn>}>
        {rows === null ? <Loading /> : pending.length === 0 ? <Empty>{t("sv.crm.empty")}</Empty> : groups.map((g) => (
          <div key={g.owner} className="mb-3">
            <div className="mb-1 text-[12px] font-semibold text-mute">{g.owner === me ? t("sv.crm.yours", { n: g.items.length }) : t("sv.crm.ofOther", { n: g.items.length })}</div>
            <ul className="space-y-2">
              {g.items.map((c) => (
                <li key={c.id} className={card} data-testid={`sv-change-${c.id}`}>
                  <div className="text-[13px] font-semibold text-ink">{c.record_name || c.record_id}</div>
                  <p className="text-[12.5px] text-ink2">{t(`sv.crm.field.${c.field}`)}: <span className="text-mute line-through">{c.old_value || "—"}</span> → <span className="font-semibold text-ink">{c.new_value}</span></p>
                  {(c.reason_code || c.reason) && <p className="text-[12px] text-mute">{c.reason_code ? trOrKey(codeKey("sv.crm.reason.", c.reason_code), "sv.crm.reason.other", argVars(c.reason_args)) : c.reason}</p>}
                  {c.owner_id === me ? (
                    <div className="mt-2 flex gap-2">
                      <Btn kind="primary" disabled={busy !== ""} onClick={() => void run(c.id, () => salesApi.decide(office, c.id, true), load)}>{t("sv.crm.approve")}</Btn>
                      <Btn disabled={busy !== ""} onClick={() => void run(c.id, () => salesApi.decide(office, c.id, false), load)}>{t("sv.crm.reject")}</Btn>
                    </div>
                  ) : <p className="mt-1.5 text-[11.5px] text-mute">{t("sv.crm.onlyOwner")}</p>}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </Section>
      {canManage && (
        <Section title={t("sv.review.title")} hint={t("sv.review.hint")}>
          <div className={`${card} space-y-2`}>
            <input className={field} placeholder={t("sv.review.stage")} value={stage} onChange={(e) => setStage(e.target.value)} />
            <div className="flex flex-wrap gap-2">
              <FilePick label={t("sv.review.run")} disabled={busy !== ""} onFile={(f) => void run("rv", async () => { setReview(await salesApi.review(office, f, stage)); load(); })} />
              <FilePick label={t("sv.review.file")} disabled={busy !== ""} onFile={(f) => void run("rf", () => salesApi.reviewFile(office, f))} />
            </div>
            {review && (
              <div className="text-[12.5px] text-ink2" data-testid="sv-review">
                <p>{t("sv.review.sum", { records: review.records, findings: review.findings.length, changes: review.changes.length })}</p>
                <ul className="mt-1 space-y-1">{review.findings.slice(0, 12).map((f, i) => <li key={i}><span className="font-semibold text-ink">{f.name}</span>: {trOrKey(codeKey("sv.review.f.", f.kind), "sv.review.f.other", argVars(f.kind === "missing_field" ? [trOr(codeKey("sv.crm.field.", f.args?.[0]), f.args?.[0] ?? "")] : f.args))}</li>)}</ul>
              </div>
            )}
          </div>
        </Section>
      )}
    </div>
  );
}
