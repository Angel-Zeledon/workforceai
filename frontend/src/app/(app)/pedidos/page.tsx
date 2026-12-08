import { Suspense } from "react";
import { XreqView } from "@/components/xreq/XreqView";

/** "Pedidos entre departamentos": ask another department for something and answer what others ask of yours. */
export default function Page() {
  return <Suspense><XreqView /></Suspense>;
}
