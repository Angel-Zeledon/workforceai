"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAudience } from "@/lib/audience";
import { useHome } from "@/lib/home";
import { leadOffice } from "@/lib/homeLogic";
import { officesApi } from "@/lib/officesApi";
import { ADMINISTRATION_PATH, DIRECTION_PATH, LANDED_KEY, landOnAdministration, landOnDepartment, landOnDirection, landingPath, myDepartments } from "@/lib/deptLogic";

/**
 * D2: whoever enters the app at "/" lands on their department instead of the 3D office, once per tab (the first entry
 * leaves a mark in sessionStorage, so coming back to "/" later, from "Más", stays there). Without storage (private mode,
 * blocked) nothing is redirected.
 *  - a department lead (/me/home level "department") lands on THEIR department's Drive, /d/<office>: files, the work
 *    waiting for review, the composer for their agents, and the office picker already on their department;
 *  - a company account with a department lands on the Drive of its first one (/d);
 *  - direction (owners, admins) lands on the panel of every department, /direccion (owner's decision 2026-12-07).
 */
export function useDepartmentLanding(pathname: string) {
  const router = useRouter();
  const audience = useAudience();
  const home = useHome((s) => s.home);
  // true while this tab's entry at "/" may still land on the department
  const [entry, setEntry] = useState(false);
  useEffect(() => {
    let first = false;
    try { first = !sessionStorage.getItem(LANDED_KEY); sessionStorage.setItem(LANDED_KEY, "1"); } catch { /* no storage: never */ }
    if (first && pathname === "/") { setEntry(true); void useHome.getState().load(); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once, when the tab enters the app
  useEffect(() => {
    if (!entry) return;
    if (pathname !== "/") { setEntry(false); return; } // went elsewhere
    if (!home) return; // /me/home has not answered yet
    if (landOnDirection({ firstEntry: true, path: pathname, level: home.level })) { setEntry(false); router.replace(DIRECTION_PATH); return; }
    if (landOnAdministration({ firstEntry: true, path: pathname, level: home.level })) { setEntry(false); router.replace(ADMINISTRATION_PATH); return; }
    const lead = leadOffice(home);
    if (lead) { // the lead needs no other answer
      setEntry(false);
      if (landOnDepartment({ firstEntry: true, path: pathname, audience, departments: 0, leadOffice: lead })) router.replace(landingPath(lead));
      return;
    }
    if (home.level === "person" && home.view === "simple") { setEntry(false); return; } // an employee: the chat, not the Drive
    if (audience !== null && audience !== "company") { setEntry(false); return; } // not a company
    if (audience === null) return; // /me/welcome has not answered yet
    let live = true;
    officesApi.list()
      .then((r) => { if (live && landOnDepartment({ firstEntry: true, path: pathname, audience, departments: myDepartments(r.offices).length })) router.replace(landingPath()); })
      .catch(() => { /* stay in the office */ })
      .finally(() => { if (live) setEntry(false); });
    return () => { live = false; };
  }, [entry, pathname, audience, home, router]);
}
