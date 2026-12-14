import { Suspense } from "react";
import { SimpleHome } from "@/components/simple/SimpleHome";

export default function Page() {
  return <Suspense fallback={null}><SimpleHome /></Suspense>;
}
