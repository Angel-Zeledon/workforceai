import { LegacyToCompany } from "@/components/company-home/LegacyRedirect";

/** The administration console now lives in Empresa; the address keeps working. */
export default function Page() {
  return <LegacyToCompany from="admin" />;
}
