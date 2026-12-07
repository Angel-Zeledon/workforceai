import { CertificateView } from "@/components/learn/CertificateViews";

export const metadata = { title: "Certificado | Capacitación" };

export default async function Page({ params }: { params: Promise<{ codigo: string }> }) {
  const { codigo } = await params;
  return <CertificateView code={decodeURIComponent(codigo)} />;
}
