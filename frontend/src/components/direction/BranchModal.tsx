"use client";
import type { ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { branchErrorKey } from "@/lib/branchLogic";
import { Btn } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

/** The frame the branch dialogs share: a title, the body, a plain sentence when something was refused, and the buttons. */
export function BranchModal({ title, testid, err, onClose, children, actions }: {
  title: string; testid: string; err?: unknown; onClose: () => void; children: ReactNode; actions: ReactNode;
}) {
  const { t } = useT();
  const key = err ? branchErrorKey(err) : null;
  return (
    <div role="dialog" aria-modal="true" aria-label={title} data-testid={testid} className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
      <div className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-[10px] border border-line bg-panel p-5 shadow-lg">
        <h2 className="text-[16px] font-semibold text-ink">{title}</h2>
        <div className="mt-3 space-y-3 text-[13.5px] text-ink">{children}</div>
        {key
          ? <p role="alert" data-testid={`${testid}-error`} className="mt-3 rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-[13px] text-ink2">{t(key)}</p>
          : err != null && <div className="mt-3"><ErrorNote err={err} context={{ fallbackKey: "branch.err.generic" }} /></div>}
        <div className="mt-5 flex justify-end gap-2">
          <Btn onClick={onClose}>{t("branch.cancel")}</Btn>
          {actions}
        </div>
      </div>
    </div>
  );
}
