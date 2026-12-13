"use client";
import { FilesDepartmentHome, FilesScreen } from "../files/FilesScreen";
import { OfficeStopBar } from "../direction/OfficeStopControl";
import { useEffect, useState } from "react";
import { officesApi } from "@/lib/officesApi";
import type { OfficesResponse } from "@/lib/officesLogic";

/**
 * `/d` and `/d/<office>`: the direct links of a department. They open the one Files screen (components/files/FilesScreen)
 * at the department's folder, with its own tools (Para revisar, the composer, what other departments share with it).
 */
export function DepartmentHome() {
  return <FilesDepartmentHome />;
}

export function DepartmentDrive({ officeId }: { officeId: string }) {
  const [r, setR] = useState<OfficesResponse | null>(null);
  useEffect(() => { officesApi.list().then(setR).catch(() => setR(null)); }, []);
  const rows = (r?.offices ?? []).map((o) => ({ id: o.id, parent_id: o.parent_id, general: o.general }));
  const me = (r?.offices ?? []).find((o) => o.id === officeId);
  return (
    <div className="flex h-full min-h-0 flex-col">
      {me && <OfficeStopBar officeId={officeId} name={me.name} general={me.general} rows={rows} />}
      <div className="min-h-0 flex-1"><FilesScreen officeId={officeId} /></div>
    </div>
  );
}
