"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { DocAssetsPanel } from "./DocAssetsPanel";

/** /documentos: pick a department (the ones the person may enter; General is the whole company) and set its contract
 *  playbook and PowerPoint template. Self-contained so any department page can also mount <DocAssetsPanel office=… />. */
export function DocAssetsPage() {
  const { t } = useT();
  const [offices, setOffices] = useState<OfficeView[] | null>(null);
  const [sel, setSel] = useState("general");
  useEffect(() => { officesApi.list().then((r) => setOffices(r.offices.filter((o) => o.can_enter || o.general))).catch(() => setOffices([])); }, []);
  const list = offices ?? [];
  return (
    <div className="mx-auto max-w-3xl space-y-4 p-6">
      <header>
        <h1 className="text-lg font-semibold text-ink">{t("assets.pageTitle")}</h1>
        <p className="mt-1 text-xs leading-relaxed text-mute">{t("assets.pageIntro")}</p>
      </header>
      <label className="block text-[11px] font-semibold text-ink2">{t("assets.department")}
        <select className="mt-1 block w-full max-w-sm rounded-md border border-line bg-white px-2 py-1.5 text-xs font-normal text-ink" value={sel} onChange={(e) => setSel(e.target.value)}>
          <option value="general">{t("assets.general")}</option>
          {list.filter((o) => !o.general).map((o) => <option key={o.id} value={o.id}>{o.path || o.name}</option>)}
        </select>
      </label>
      <DocAssetsPanel key={sel} office={sel} />
    </div>
  );
}
