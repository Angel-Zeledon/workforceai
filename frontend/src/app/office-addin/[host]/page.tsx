import { AddinApp } from "@/components/officeAddin/AddinApp";

// /office-addin/{word|excel|powerpoint|outlook}?org=<id>  (the address in the manifest of the company; the org is only a hint that the
// server checks against the company of the signed-in person).
export default async function Page({ params, searchParams }: { params: Promise<{ host: string }>; searchParams: Promise<{ org?: string }> }) {
  const [{ host }, { org }] = await Promise.all([params, searchParams]);
  return <AddinApp host={host} org={typeof org === "string" ? org.slice(0, 120) : ""} />;
}
