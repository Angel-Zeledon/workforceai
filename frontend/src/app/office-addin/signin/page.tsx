"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useEffect, useState } from "react";
import Script from "next/script";
import { accessToken, bootstrapAuth } from "@/lib/session";
import { tr } from "@/lib/i18n-core";

declare const Office: any;

/**
 * Sign-in dialog of the add-ins (the fallback of Office SSO). The person signs in to the app as always; the dialog then hands the access
 * token of that session to the task pane that opened it (Office.context.ui.messageParent, same origin only) and closes.
 */
export default function AddinSignin() {
  const [officeReady, setOfficeReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const lang = typeof navigator !== "undefined" && navigator.language.toLowerCase().startsWith("pt") ? "pt" : typeof navigator !== "undefined" && navigator.language.toLowerCase().startsWith("en") ? "en" : "es";

  useEffect(() => {
    if (!officeReady) return;
    let live = true;
    (async () => {
      const st = await bootstrapAuth();
      if (!live) return;
      if (st !== "authenticated") { window.location.href = `/login?next=${encodeURIComponent("/office-addin/signin")}`; return; }
      const token = await accessToken();
      if (!token) { setFailed(true); return; }
      Office.context.ui.messageParent(JSON.stringify({ type: "wf-token", token }), { targetOrigin: window.location.origin });
    })().catch(() => setFailed(true));
    return () => { live = false; };
  }, [officeReady]);

  return (
    <main className="grid min-h-screen place-items-center bg-white p-6 text-[13px] text-ink">
      <Script src="https://appsforoffice.microsoft.com/lib/1/hosted/office.js" strategy="afterInteractive" onLoad={() => Office.onReady(() => setOfficeReady(true))} />
      <p role={failed ? "alert" : "status"} className={failed ? "font-semibold text-red-600" : "text-mute"}>{tr(failed ? "m365.err.signin" : "m365.pane.loading", undefined, lang)}</p>
    </main>
  );
}
