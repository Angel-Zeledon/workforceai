"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { salesApi, type Article, type DiscountRuleX, type KbMiss, type HandoffPreset } from "@/lib/salesApi";
import { compToDraft, draftToComp, type CompDraft, type CompRule } from "@/lib/salesLogic";
import { Btn, Empty, Loading } from "../../ui";
import { Badge, card, field, FilePick, Notice, Section, useRun } from "./shared";

/** «Base de conocimiento»: articles built from the department's past tickets and macros. Nothing is used by an agent until
 *  the leader approves it; every answer that uses one cites its code. Questions nobody could answer come back here. */
export function KnowledgePanel({ office, canManage }: { office: string; canManage: boolean }) {
  const { t } = useT();
  const [proposed, setProposed] = useState<Article[] | null>(null);
  const [published, setPublished] = useState<Article[]>([]);
  const [misses, setMisses] = useState<KbMiss[]>([]);
  const { busy, err, run, setErr } = useRun();

  const load = useCallback(() => {
    salesApi.articles(office, "proposed").then((r) => { setProposed(r); setErr(null); }).catch((e) => { setErr(e); setProposed((x) => x ?? []); });
    salesApi.articles(office, "published").then(setPublished).catch(() => setPublished([]));
    if (canManage) salesApi.misses(office).then(setMisses).catch(() => setMisses([]));
  }, [office, canManage, setErr]);
  useEffect(load, [load]);

  return (
    <div data-testid="sv-kb">
      <Notice err={err} onRetry={load} />
      <Section title={t("sv.kb.title")} hint={t("sv.kb.hint")}
        actions={canManage && <>
          <FilePick label={t("sv.kb.import")} disabled={busy !== ""} onFile={(f) => void run("imp", () => salesApi.importTickets(office, f, false), load)} />
          <FilePick label={t("sv.kb.importMacros")} disabled={busy !== ""} onFile={(f) => void run("mac", () => salesApi.importTickets(office, f, true), load)} />
        </>}>
        <h4 className="mb-1.5 text-[12.5px] font-semibold text-mute">{t("sv.kb.proposed")}</h4>
        {proposed === null ? <Loading /> : proposed.length === 0 ? <Empty>{t("sv.kb.emptyProposed")}</Empty> : (
          <ul className="space-y-2">{proposed.map((a) => <Proposed key={a.id} a={a} office={office} canManage={canManage} onChanged={load} />)}</ul>
        )}
      </Section>
      <Section title={t("sv.kb.published")}>
        {published.length === 0 ? <Empty>{t("sv.kb.emptyPublished")}</Empty> : (
          <ul className="space-y-2">
            {published.map((a) => (
              <li key={a.id} className={card}>
                <div className="flex flex-wrap items-center gap-2"><Badge tone="ok">{a.code}</Badge><span className="text-[13.5px] font-semibold text-ink">{a.title}</span></div>
                <p className="mt-1 whitespace-pre-wrap text-[12.5px] text-ink2">{a.answer}</p>
                {a.review_by && <p className="mt-1 text-[11.5px] text-mute">{t("sv.kb.reviewBy", { date: a.review_by.slice(0, 10) })}</p>}
              </li>
            ))}
          </ul>
        )}
      </Section>
      {canManage && misses.length > 0 && (
        <Section title={t("sv.kb.misses")} hint={t("sv.kb.missesHint")}>
          <ul className="space-y-1.5 text-[12.5px]">{misses.map((m) => <li key={m.id} className={card}>{m.question} <span className="text-mute">({t("sv.kb.times", { n: m.times })})</span></li>)}</ul>
        </Section>
      )}
    </div>
  );
}

function Proposed({ a, office, canManage, onChanged }: { a: Article; office: string; canManage: boolean; onChanged: () => void }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [title, setTitle] = useState(a.title);
  const [answer, setAnswer] = useState(a.answer);
  return (
    <li className={card} data-testid={`sv-article-${a.id}`}>
      <Notice err={err} />
      <div className="mb-1 flex flex-wrap items-center gap-2 text-[11.5px] text-mute">
        <Badge tone="accent">{t(`sv.kb.origin.${a.origin}`)}</Badge>
        <span>{t("sv.kb.basedOn", { n: a.count })}</span>
      </div>
      {canManage ? (
        <div className="space-y-2">
          <input className={field} value={title} onChange={(e) => setTitle(e.target.value)} />
          <textarea className={field} rows={4} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          <div className="flex gap-2">
            <Btn kind="primary" disabled={busy !== "" || !title.trim() || !answer.trim()} onClick={() => void run("ok", () => salesApi.decideArticle(office, a.id, true, title, answer), onChanged)}>{t("sv.kb.publish")}</Btn>
            <Btn disabled={busy !== ""} onClick={() => void run("no", () => salesApi.decideArticle(office, a.id, false, title, answer), onChanged)}>{t("sv.kb.discard")}</Btn>
          </div>
        </div>
      ) : (
        <><div className="text-[13.5px] font-semibold text-ink">{a.title}</div><p className="whitespace-pre-wrap text-[12.5px] text-ink2">{a.answer}</p><p className="mt-1 text-[11.5px] text-mute">{t("sv.kb.waitsLeader")}</p></>
      )}
    </li>
  );
}

const blankComp: CompDraft = { reason: "", tier: "", auto: "0", direction: "" };
const num = (v: string) => (v.trim() === "" ? undefined : Number(v.replace(",", ".")));

/** «Devoluciones y descuentos»: what an agent may offer a customer alone, by amount, reason and tier, and the discount
 *  limits by term, region, product, customer and floor. Above the limit the draft waits for the approver; one card shows
 *  the approver the whole request. Saved in the company rules (only who manages them can save). */
export function MatrixPanel({ office }: { office: string }) {
  const { t } = useT();
  const [comp, setComp] = useState<{ d: CompDraft; base?: CompRule }[] | null>(null);
  const [ext, setExt] = useState<DiscountRuleX[]>([]);
  const { busy, err, run, setErr } = useRun();
  const [bad, setBad] = useState("");
  const [presets, setPresets] = useState<HandoffPreset[]>([]);
  const [picked, setPicked] = useState<string[]>([]);

  const load = useCallback(() => {
    salesApi.matrix().then((m) => { setComp(m.compensation.map((r) => ({ d: compToDraft(r), base: r }))); setExt(m.extended); setErr(null); }).catch((e) => { setErr(e); setComp((x) => x ?? []); });
  }, [setErr]);
  useEffect(() => { load(); salesApi.presets().then(setPresets).catch(() => setPresets([])); }, [load]);

  const save = () => {
    const rules: CompRule[] = [];
    for (const r of comp ?? []) {
      const x = draftToComp(r.d, r.base);
      if (x.err) { setBad(x.err); return; }
      rules.push(x.rule!);
    }
    setBad("");
    void run("save", () => salesApi.saveMatrix({ compensation: rules, extended: ext }), load);
  };
  const setC = (i: number, k: keyof CompDraft, v: string) => setComp((rows) => (rows ?? []).map((r, j) => (j === i ? { ...r, d: { ...r.d, [k]: v } } : r)));
  const setX = (i: number, p: Partial<DiscountRuleX>) => setExt((rows) => rows.map((r, j) => (j === i ? { ...r, ...p } : r)));

  if (comp === null) return err ? <Notice err={err} onRetry={load} /> : <Loading />;
  return (
    <div data-testid="sv-matrix">
      <Notice err={err} onRetry={load} />
      {bad && <p role="alert" className="mb-2 text-[12.5px] text-err">{t(bad)}</p>}
      <Section title={t("sv.matrix.comp.title")} hint={t("sv.matrix.comp.hint")} actions={<Btn onClick={() => setComp([...comp, { d: blankComp }])}>{t("sv.matrix.add")}</Btn>}>
        {comp.length === 0 ? <Empty>{t("sv.matrix.comp.empty")}</Empty> : (
          <ul className="space-y-2">
            {comp.map((r, i) => (
              <li key={i} className={`${card} grid gap-2 sm:grid-cols-5`}>
                <input className={field} placeholder={t("sv.matrix.reason")} value={r.d.reason} onChange={(e) => setC(i, "reason", e.target.value)} />
                <input className={field} placeholder={t("sv.matrix.tier")} value={r.d.tier} onChange={(e) => setC(i, "tier", e.target.value)} />
                <input className={field} inputMode="decimal" placeholder={t("sv.matrix.auto")} value={r.d.auto} onChange={(e) => setC(i, "auto", e.target.value)} />
                <input className={field} inputMode="decimal" placeholder={t("sv.matrix.direction")} value={r.d.direction} onChange={(e) => setC(i, "direction", e.target.value)} />
                <Btn onClick={() => setComp(comp.filter((_, j) => j !== i))}>{t("sv.remove")}</Btn>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-1.5 text-[11.5px] text-mute">{t("sv.matrix.comp.note")}</p>
      </Section>
      <Section title={t("sv.matrix.ext.title")} hint={t("sv.matrix.ext.hint")} actions={<Btn onClick={() => setExt([...ext, { discount_above: 10 }])}>{t("sv.matrix.add")}</Btn>}>
        {ext.length === 0 ? <Empty>{t("sv.matrix.ext.empty")}</Empty> : (
          <ul className="space-y-2">
            {ext.map((r, i) => (
              <li key={i} className={`${card} grid gap-2 sm:grid-cols-4`}>
                <input className={field} placeholder={t("sv.matrix.region")} value={r.region ?? ""} onChange={(e) => setX(i, { region: e.target.value || undefined })} />
                <input className={field} placeholder={t("sv.matrix.product")} value={r.product ?? ""} onChange={(e) => setX(i, { product: e.target.value || undefined })} />
                <input className={field} placeholder={t("sv.matrix.customer")} value={r.customer ?? ""} onChange={(e) => setX(i, { customer: e.target.value || undefined })} />
                <input className={field} placeholder={t("sv.matrix.type")} value={r.customer_type ?? ""} onChange={(e) => setX(i, { customer_type: e.target.value || undefined })} />
                <input className={field} inputMode="numeric" placeholder={t("sv.matrix.minTerm")} value={r.min_term_months ?? ""} onChange={(e) => setX(i, { min_term_months: num(e.target.value) })} />
                <input className={field} inputMode="decimal" placeholder={t("sv.matrix.discount")} value={r.discount_above} onChange={(e) => setX(i, { discount_above: num(e.target.value) ?? 0 })} />
                <input className={field} inputMode="decimal" placeholder={t("sv.matrix.floor")} value={r.floor_price ?? ""} onChange={(e) => setX(i, { floor_price: num(e.target.value) })} />
                <Btn onClick={() => setExt(ext.filter((_, j) => j !== i))}>{t("sv.remove")}</Btn>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Btn kind="primary" data-testid="sv-matrix-save" disabled={busy !== ""} onClick={save}>{t("sv.save")}</Btn>
      {presets.length > 0 && (
        <Section title={t("sv.handoff.title2")} hint={t("sv.handoff.hint")}>
          <ul className="space-y-1.5">
            {presets.map((p) => (
              <li key={p.key} className={`${card} flex items-start gap-2`}>
                <input type="checkbox" className="mt-1" checked={picked.includes(p.key)} onChange={(e) => setPicked(e.target.checked ? [...picked, p.key] : picked.filter((k) => k !== p.key))} aria-label={p.title} />
                <div><div className="text-[13px] font-semibold text-ink">{p.title}</div><p className="text-[12px] text-mute">{p.description}</p></div>
              </li>
            ))}
          </ul>
          <p className="mt-1.5 text-[11.5px] text-mute">{t("sv.handoff.where")}</p>
          <div className="mt-2"><Btn disabled={busy !== "" || picked.length === 0} onClick={() => void run("inst", () => salesApi.install(office, picked), () => setPicked([]))}>{t("sv.handoff.install")}</Btn></div>
        </Section>
      )}
    </div>
  );
}
