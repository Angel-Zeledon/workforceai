"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { ApiError } from "@/lib/api";
import { skillTitle } from "@/lib/skillTitles";
import { skillsApi } from "@/lib/skills";
import { capabilitiesApi, type CapRule } from "@/lib/capabilitiesApi";
import { CAP_KINDS, TOOL_IDS, sortOptions, type BulkRow, type CapKind, type PickOption } from "@/lib/capabilitiesLogic";
import { btnGhost, inputCls } from "../org/shared";

/** «Mi departamento» › Agentes: what each agent of the department has turned off, and the rules of the department
 * (default off, or forbidden for the whole branch below). The leader never lifts what the company or a department above
 * forbids: the server refuses and says why. */
export function DeptCapabilities({ officeId }: { officeId: string }) {
  const { t, locale } = useT();
  const [rows, setRows] = useState<BulkRow[] | null>(null);
  const [rules, setRules] = useState<CapRule[]>([]);
  const [err, setErr] = useState("");
  const [kind, setKind] = useState<CapKind>("tool");
  const [item, setItem] = useState("");
  const [skillNames, setSkillNames] = useState<string[]>([]);
  const [connEntries, setConnEntries] = useState<{ id: string; name: string }[]>([]);
  const [mode, setMode] = useState<"forbid" | "off">("forbid");

  const load = useCallback(async () => {
    try {
      const [b, r] = await Promise.all([capabilitiesApi.bulk(officeId), capabilitiesApi.office(officeId)]);
      setRows(b.agents); setRules(r.rules); setErr("");
    } catch (e) { setErr(errorText(e)); }
  }, [officeId]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    skillsApi.list().then((l) => setSkillNames(l.map((s) => s.name))).catch(() => setSkillNames([]));
    capabilitiesApi.catalog().then((c) => setConnEntries(c.entries.map((e) => ({ id: e.id, name: e.name })))).catch(() => setConnEntries([]));
  }, []);

  const apply = async (k: CapKind, id: string, m: "forbid" | "off" | "default") => {
    setErr("");
    try { setRules((await capabilitiesApi.setOffice(officeId, k, id, m)).rules); await load(); }
    catch (e) { setErr(e instanceof ApiError && e.code === "capability_locked" ? t("cap.err.locked") : errorText(e)); }
  };
  const options: PickOption[] = sortOptions(
    kind === "skill" ? skillNames.map((n) => ({ id: n, label: skillTitle(n, locale) }))
      : kind === "tool" ? TOOL_IDS.map((id) => ({ id, label: t(`cap.tool.${id}`) }))
        : connEntries.map((e) => ({ id: e.id, label: e.name })));
  const name = (k: CapKind, id: string) => k === "skill" ? skillTitle(id, locale) : k === "tool" ? t(`cap.tool.${id}`) : connEntries.find((e) => e.id === id)?.name ?? id;

  return (
    <section className="grid gap-3" data-testid="dept-capabilities" aria-label={t("cap.dept.title")}>
      <h3 className="border-b border-line pb-1 text-[13px] font-semibold">{t("cap.dept.title")}</h3>
      <p className="text-[12px] text-mute">{t("cap.dept.help")}</p>
      {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <select className={inputCls} aria-label={t("cap.dept.kind")} value={kind} onChange={(e) => { setKind(e.target.value as CapKind); setItem(""); }}>
          {CAP_KINDS.map((k) => <option key={k} value={k}>{t(`cap.kind.${k}`)}</option>)}
        </select>
        <select className={inputCls} aria-label={t("cap.dept.item")} value={item} onChange={(e) => setItem(e.target.value)} data-testid="dept-cap-item">
          <option value="">{t("cap.dept.item")}</option>
          {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
        </select>
        <select className={inputCls} aria-label={t("cap.dept.mode")} value={mode} onChange={(e) => setMode(e.target.value as "forbid" | "off")}>
          <option value="forbid">{t("cap.dept.forbid")}</option>
          <option value="off">{t("cap.dept.off")}</option>
        </select>
        <button type="button" className={btnGhost} disabled={!item.trim()} onClick={() => { apply(kind, item.trim(), mode); setItem(""); }}>{t("cap.dept.apply")}</button>
      </div>
      {rules.length > 0 && (
        <ul className="grid gap-1">
          {rules.map((r) => (
            <li key={`${r.rule.ref.kind}:${r.rule.ref.id}`} className="flex items-center gap-2 text-[12.5px]">
              <span className="min-w-0 flex-1 truncate">{name(r.rule.ref.kind, r.rule.ref.id)} · {r.rule.mode === "forbid" ? t("cap.dept.forbid") : t("cap.dept.off")}</span>
              <button type="button" className="text-[11px] text-mute hover:text-err" onClick={() => apply(r.rule.ref.kind, r.rule.ref.id, "default")}>{t("cap.dept.remove")}</button>
            </li>
          ))}
        </ul>
      )}
      {rows === null ? <div className="text-xs text-mute">{t("cap.loading")}</div> : rows.length === 0 ? <p className="text-[13px] text-mute">{t("ofp.agents.none")}</p> : (
        <table className="w-full text-left text-[12.5px]">
          <thead><tr className="text-[11px] text-mute"><th className="py-1 font-medium">{t("cap.dept.agent")}</th><th className="py-1 font-medium">{t("cap.dept.turnedOff")}</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.agent_id} className="border-t border-line align-top" data-testid={`dept-cap-${r.agent_id}`}>
                <td className="py-1.5 pr-3"><Link className="font-medium hover:text-accent" href={`/agents/${encodeURIComponent(r.agent_id)}`} prefetch={false}>{r.name}</Link></td>
                <td className="py-1.5 text-ink2">{r.off.length === 0 ? t("cap.dept.allOn", { n: r.total }) : r.off.map((o) => name(o.kind, o.id)).join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="flex flex-wrap gap-3 text-[11.5px]">
        <Link href="/skills" className="font-medium text-accent">{t("cap.dept.skills")}</Link>
        <Link href="/catalogo" className="font-medium text-accent">{t("cap.openCatalog")}</Link>
      </div>
    </section>
  );
}
