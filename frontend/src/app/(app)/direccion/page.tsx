import { LegacyToCompany } from "@/components/company-home/LegacyRedirect";

/** The old direction panel now lives in Empresa; the address keeps working. */
export default function Page() {
  return <LegacyToCompany from="direccion" />;
}
