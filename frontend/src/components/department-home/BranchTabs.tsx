"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { treeRows } from "@/lib/departmentHomeLogic";
import { OfficeBudget } from "../admin/AdminSpend";
import { DirectionTree } from "../direction/DirectionTree";
import { SplitDialog } from "../direction/SplitDialog";
import { btnGhost } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";

const inputCls = "w-full max-w-[260px] rounded-md border border-line bg-panel px-3 py-1.5 text-[13px]";

/** «Presupuesto»: the budget of the department and its people, the way it behaves when it is reached, and the split among the
 *  subdepartments. The same panels the direction uses, only for this branch. The server decides who may change what. */
export function BudgetTab({ office, branch, onChanged }: { office: OfficeView; branch: OfficeView[]; onChanged: () => void }) {
  const { t } = useT();
  const [split, setSplit] = useState(false);
  const rows = useMemo(() => treeRows(branch, office.id), [branch, office.id]);
  const row = rows.find((r) => r.id === office.id);
  const hasKids = (row?.children?.length ?? 0) > 0;
  return (
    <div className="grid gap-4" data-testid="dept-budget">
      <p className="text-[13px] text-mute">{t("dh.budget.hint")} <ConceptHelp id="budget" className="ml-1.5" /></p>
      <OfficeBudget officeId={office.id} />
      {hasKids && row && (
        <section className="rounded-xl border border-line bg-panel p-4" data-testid="dept-budget-split">
          <h2 className="text-[14px] font-semibold text-ink">{t("dh.budget.split")} <ConceptHelp id="subdepartment" className="ml-1.5" /></h2>
          <p className="mb-3 mt-1 text-[12.5px] text-mute">{t("dh.budget.split.hint")}</p>
          <button type="button" className={btnGhost} onClick={() => setSplit(true)}>{t("dh.budget.split.button")}</button>
        </section>
      )}
      {split && row && <SplitDialog row={row} onClose={() => setSplit(false)} onDone={() => { setSplit(false); onChanged(); }} />}
    </div>
  );
}

/** «Subdepartamentos»: the branch as a tree (open one, move it, close it, set its ceiling or split the budget), and a way to
 *  create a new one under this department. */
export function SubsTab({ office, branch, onChanged }: { office: OfficeView; branch: OfficeView[]; onChanged: () => void }) {
  const { t } = useT();
  const router = useRouter();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const rows = useMemo(() => treeRows(branch, office.id), [branch, office.id]);
  const create = async () => {
    setBusy(true); setErr(null);
    try { await officesApi.createChild(office.id, name.trim(), "open"); setName(""); onChanged(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return (
    <div className="grid gap-4" data-testid="dept-subs">
      <p className="text-[13px] text-mute">{t("dh.subs.hint")} <ConceptHelp id="deptTree" className="ml-1.5" /></p>
      {office.can_create_child && (
        <div className="flex flex-wrap items-center gap-2" data-testid="dept-sub-create">
          <input aria-label={t("offices.tree.subName")} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder={t("offices.tree.subName")} className={inputCls} />
          <button type="button" disabled={!name.trim() || busy} className={btnGhost} onClick={() => void create()}>{t("offices.tree.create")}</button>
        </div>
      )}
      {err != null && <ErrorNote err={err} context={{ fallbackKey: "dh.subs.err" }} />}
      {rows.length <= 1 && <p className="rounded-[10px] border border-dashed border-line px-4 py-5 text-center text-[13px] text-mute" data-testid="dept-subs-empty">{t("dh.subs.none")}</p>}
      <DirectionTree rows={rows} onEnter={(r) => router.push(`/departamento/${encodeURIComponent(r.id)}`)} onChanged={onChanged} />
    </div>
  );
}
