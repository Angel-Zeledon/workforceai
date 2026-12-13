"use client";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useT } from "@/lib/i18n";
import { structureApi } from "@/lib/structureApi";
import { PageHeader } from "../nav/ui2";
import { SponsoredPanel } from "./SponsoredPanel";
import { TeamsPanel } from "./TeamsPanel";
import { TabBar } from "./parts";

type Tab = "acargo" | "equipos";
type Dir = { people: { id: string; name: string }[]; agents: { id: string; name: string }[] };

/**
 * «Personas y equipos»: what a person answers for beyond their own work. «A mi cargo» are the contractors, external people
 * and auditors they sponsor (with the date their access ends); «Equipos de proyecto» are the temporary teams they belong to.
 * Every person can open it; the lists are theirs only, and the server decides the rest.
 */
export function PersonasView() {
  const { t } = useT();
  const q = useSearchParams();
  const [tab, setTab] = useState<Tab>(q?.get("tab") === "equipos" ? "equipos" : "acargo");
  const [dir, setDir] = useState<Dir>({ people: [], agents: [] });
  useEffect(() => { structureApi.directory().then((d) => setDir({ people: d.people ?? [], agents: d.agents ?? [] })).catch(() => undefined); }, []);
  return (
    <div data-testid="personas-page" className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <PageHeader title={t("personas.title")} description={t("personas.desc")} />
      <div className="mx-auto w-full max-w-3xl px-4 py-4 sm:px-6">
        <TabBar id="personas" tab={tab} set={setTab} tabs={[{ id: "acargo", label: t("personas.tab.sponsored") }, { id: "equipos", label: t("personas.tab.teams") }]} />
        {tab === "acargo" && <SponsoredPanel people={dir.people} focus={q?.get("person") ?? ""} />}
        {tab === "equipos" && <TeamsPanel dir={dir} />}
      </div>
    </div>
  );
}
