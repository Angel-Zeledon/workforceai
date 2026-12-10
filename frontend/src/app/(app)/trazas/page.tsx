"use client";
import { useT } from "@/lib/i18n";
import { PageHeader } from "@/components/nav/ui2";
import { TracesPanel } from "@/components/direction/TracesPanel";
import { useViewer } from "@/components/connections/shared";

/** «Historial de una conversación»: what happened in a conversation, step by step. Each person reads their own; a leader
 *  also reads their department's; the server decides everything else. */
export default function Page() {
  const { t } = useT();
  const { isAdmin } = useViewer();
  return (
    <div className="h-full overflow-y-auto bg-bg" data-testid="traces-page">
      <PageHeader title={t("trace.title")} description={t("trace.description")} />
      <TracesPanel scopes={isAdmin ? ["mine", "branch"] : ["mine"]} />
    </div>
  );
}
