import { Suspense } from "react";
import { PersonasView } from "@/components/structure/PersonasView";

/** «Personas y equipos»: the people a person answers for (sponsor) and the project teams they belong to. */
export default function Page() {
  return <Suspense><PersonasView /></Suspense>;
}
