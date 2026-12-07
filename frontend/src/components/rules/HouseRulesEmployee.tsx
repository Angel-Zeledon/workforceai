"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import { Icon } from "../icons";
import { Modal } from "../templates/Modal";
import { HouseRulesPanel } from "./HouseRulesPanel";

/** The employee's view of "Cómo trabajamos": the company's instructions and those of their own departments, read only
 *  (the server says what they may read; an employee never gets the editor). */
export function HouseRulesEmployee() {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [mine, setMine] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    if (!open) return;
    officesApi.list().then((r) => setMine(r.offices.filter((o) => !o.general && o.is_member).map((o) => ({ id: o.id, name: o.name })))).catch(() => setMine([]));
  }, [open]);
  return (
    <>
      <button type="button" data-testid="simple-rules" onClick={() => setOpen(true)}
        className="flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2"><Icon name="doc" size={14} />{t("rules.employee.link")}</button>
      {open && (
        <Modal title={t("rules.title")} testid="rules-employee" onClose={() => setOpen(false)}>
          <div className="grid gap-5">
            <HouseRulesPanel scope="company" />
            {mine.map((o) => <HouseRulesPanel key={o.id} scope="office" refId={o.id} title={o.name} />)}
          </div>
        </Modal>
      )}
    </>
  );
}
