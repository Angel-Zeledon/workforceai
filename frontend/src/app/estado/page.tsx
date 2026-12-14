import { StatusScreen } from "@/components/status/StatusScreen";

export const metadata = { title: "Estado del servicio | mymlflow Oficinas", description: "Estado en vivo de la aplicación, el API, el motor de agentes y la base de datos, e incidentes recientes." };

export default function Page() {
  return <StatusScreen />;
}
