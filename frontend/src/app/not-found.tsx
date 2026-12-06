"use client";
import Link from "next/link";
import { useT } from "@/lib/i18n";

/** A link that leads nowhere: the app's own page, in the person's language (QA 2026-12-06 showed Next's black "404"). */
export default function NotFound() {
  const { t } = useT();
  return (
    <div role="alert" data-testid="not-found" className="mx-auto flex min-h-[60vh] max-w-md flex-col items-center justify-center gap-3 px-6 py-16 text-center">
      <h2 className="text-base font-semibold text-ink">{t("err.notFound.title")}</h2>
      <p className="text-sm text-ink2">{t("err.notFound.detail")}</p>
      <Link href="/" className="mt-1 rounded-[10px] bg-accent px-3.5 py-1.5 text-sm font-medium text-white hover:bg-accent-hover">{t("err.boundary.home")}</Link>
    </div>
  );
}
