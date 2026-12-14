"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { identityApi, type GroupKind, type ScimGroup } from "@/lib/identityApi";
import { officesApi } from "@/lib/officesApi";
import { Btn } from "../ui";
import { ErrorLine, inputCls } from "../connections/shared";
import { IdCard, idErrorKey } from "./identityShared";

type Choice = { kind: GroupKind; target: string };
const choiceValue = (c: Choice) => (c.kind === "office" || c.kind === "function" ? `${c.kind}:${c.target}` : c.kind);
const parse = (v: string): Choice => {
  const [k, ...rest] = v.split(":");
  return k === "office" || k === "function" ? { kind: k, target: rest.join(":") } : { kind: k === "none" ? "none" : "", target: "" };
};

/** The groups the identity provider pushes beyond the three role groups: each one is mapped to a department (its members
 *  join that office) or to a direction function. A group nobody mapped yet waits here and grants nothing. */
export function IdentityGroups() {
  const { t } = useT();
  const [groups, setGroups] = useState<ScimGroup[] | null>(null);
  const [functions, setFunctions] = useState<string[]>([]);
  const [offices, setOffices] = useState<{ id: string; name: string }[]>([]);
  const [pick, setPick] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = () => identityApi.groups().then((r) => {
    setGroups(r.groups); setFunctions(r.functions ?? []);
    setPick(Object.fromEntries(r.groups.map((g) => [g.id, choiceValue({ kind: g.kind, target: g.target })])));
  }).catch((x) => setErr(t(idErrorKey(x))));
  useEffect(() => {
    void load();
    officesApi.list().then((o) => setOffices(o.offices.filter((x) => !x.general).map((x) => ({ id: x.id, name: x.name })))).catch(() => setOffices([]));
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, []);

  const apply = async (g: ScimGroup) => {
    const c = parse(pick[g.id] ?? "");
    setBusy(true); setErr(null);
    try { await identityApi.mapGroup(g.id, c.kind, c.target); await load(); } catch (x) { setErr(t(idErrorKey(x))); }
    setBusy(false);
  };

  const queue = (groups ?? []).filter((g) => g.review);
  return (
    <IdCard testid="idn-groups" title={t("idn.groups.title")} desc={t("idn.groups.body")}>
      {queue.length > 0 && <p role="status" data-testid="idn-groups-queue" className="rounded-md border border-warn/40 bg-warn/10 px-3 py-1.5 text-xs text-ink2">{t("idn.groups.queue", { count: queue.length })}</p>}
      {groups && groups.length === 0 && <p className="text-[12.5px] text-mute">{t("idn.groups.none")}</p>}
      <ul className="space-y-2">
        {(groups ?? []).map((g) => (
          <li key={g.id} data-testid="idn-group" data-review={g.review} className="rounded-lg border border-line p-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="min-w-0 truncate text-[13px] font-semibold text-ink">{g.display_name}</span>
              <span className="text-[11.5px] text-mute">{t("idn.groups.counts", { members: g.members, applied: g.applied })}{g.held_back > 0 ? ` · ${t("idn.groups.heldBack", { count: g.held_back })}` : ""}</span>
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <select data-testid="idn-group-target" aria-label={t("idn.groups.target")} className={`${inputCls} max-w-xs`} value={pick[g.id] ?? ""} onChange={(e) => setPick((p) => ({ ...p, [g.id]: e.target.value }))}>
                <option value="">{t("idn.groups.unmapped")}</option>
                <option value="none">{t("idn.groups.none.option")}</option>
                <optgroup label={t("idn.groups.offices")}>{offices.map((o) => <option key={o.id} value={`office:${o.id}`}>{o.name}</option>)}</optgroup>
                <optgroup label={t("idn.groups.functions")}>{functions.map((f) => <option key={f} value={`function:${f}`}>{t(`idn.groups.fn.${f}`)}</option>)}</optgroup>
              </select>
              <Btn onClick={() => void apply(g)} disabled={busy} data-testid="idn-group-save">{t("idn.groups.apply")}</Btn>
            </div>
          </li>
        ))}
      </ul>
      <ErrorLine msg={err} />
      <p className="text-[11.5px] leading-relaxed text-mute">{t("idn.groups.note")}</p>
    </IdCard>
  );
}
