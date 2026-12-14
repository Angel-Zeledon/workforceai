"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";

/** The departments of the company as a checklist (the server decides who may do what; this only picks). */
export function DepartmentChecklist({ value, onChange, disabled, testId }: { value: string[]; onChange: (v: string[]) => void; disabled?: boolean; testId?: string }) {
  const { t } = useT();
  const [offices, setOffices] = useState<{ id: string; name: string; path?: string }[] | null>(null);
  useEffect(() => {
    let live = true;
    officesApi.list().then((r) => { if (live) setOffices(r.offices.map((o) => ({ id: o.id, name: o.name, path: o.path }))); }).catch(() => { if (live) setOffices([]); });
    return () => { live = false; };
  }, []);
  if (offices === null) return <p className="text-xs text-mute">{t("chan.depts.loading")}</p>;
  if (offices.length === 0) return <p className="text-xs text-mute">{t("chan.depts.none")}</p>;
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <div data-testid={testId} className="flex flex-wrap gap-x-5 gap-y-1">
      {offices.map((o) => (
        <label key={o.id} className="flex items-center gap-1.5 text-xs text-ink">
          <input type="checkbox" disabled={disabled} checked={value.includes(o.id)} onChange={() => toggle(o.id)} />{o.path || o.name}
        </label>
      ))}
    </div>
  );
}
