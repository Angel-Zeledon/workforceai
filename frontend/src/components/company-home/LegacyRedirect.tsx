"use client";
import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { legacyTarget } from "@/lib/companyHomeLogic";
import { PageSkeleton } from "../nav/ui2";

function Inner({ from }: { from: "direccion" | "admin" }) {
  const router = useRouter();
  const q = useSearchParams();
  const search = q.toString();
  useEffect(() => { router.replace(legacyTarget(from, search)); }, [router, from, search]);
  return <PageSkeleton />;
}

/** The old /direccion and /admin addresses keep working: they land on the matching tab of Empresa. */
export function LegacyToCompany({ from }: { from: "direccion" | "admin" }) {
  return <Suspense fallback={<PageSkeleton />}><Inner from={from} /></Suspense>;
}
