"use client";
import { useEffect, useState } from "react";
import { exceptionalApi } from "./exceptionalApi";
import { useSession } from "./session";

/** The functions of direction the signed-in person holds (null while loading or when they cannot be read: everything is shown, the server decides). */
export function useMyFunctions(): string[] | null {
  const [held, setHeld] = useState<string[] | null>(null);
  const org = useSession((s) => s.orgId); // another company, another set of functions
  useEffect(() => {
    let live = true;
    exceptionalApi.functions().then((f) => { if (live) setHeld(f); }).catch(() => { if (live) setHeld(null); });
    return () => { live = false; };
  }, [org]);
  return held;
}
