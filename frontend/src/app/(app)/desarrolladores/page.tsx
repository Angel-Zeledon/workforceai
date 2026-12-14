"use client";
import { useT } from "@/lib/i18n";
import { PageHeader } from "@/components/nav/ui2";

const TS = `import { Client } from "@aiworkforce/sdk";

const api = new Client({ baseUrl: "https://workforce.example.com", token: process.env.AIWOS_KEY!, onBehalfOf: "ana@example.com" });
const r = await api.chat("¿Cuántas facturas están por aprobar?", { waitSeconds: 20 });
console.log(r.agent, r.answer, r.sources);`;

const PY = `from aiworkforce import Client

api = Client("https://workforce.example.com", token=KEY, on_behalf_of="ana@example.com")
r = api.chat("¿Cuántas facturas están por aprobar?", wait_seconds=20)
print(r.agent, r.answer, r.sources)`;

const CURL = `curl -s https://workforce.example.com/api/public/v1/chat \\
  -H "Authorization: Bearer $AIWOS_KEY" \\
  -H "X-On-Behalf-Of: ana@example.com" \\
  -H "Content-Type: application/json" \\
  -d '{"text":"¿Cuántas facturas están por aprobar?","wait_seconds":20}'`;

const HOOK = `import { verifyWebhook } from "@aiworkforce/sdk";

app.post("/hooks/aiwos", express.raw({ type: "*/*" }), (req, res) => {
  const ok = verifyWebhook(process.env.WHSEC!, req.header("X-AIWOS-Signature") ?? "", req.body);
  if (!ok) return res.sendStatus(400);          // bad signature or a replay (older than 5 minutes)
  // remember req.header("X-AIWOS-Delivery") and ignore it if you saw it already
  res.sendStatus(204);
});`;

function Code({ children, testId }: { children: string; testId?: string }) {
  return <pre data-testid={testId} className="overflow-x-auto rounded-[10px] border border-line bg-panel2 p-3 font-mono text-[12px] leading-relaxed text-ink">{children}</pre>;
}

/** Portal para desarrolladores: cómo conectar una aplicación propia de la empresa (backend/internal/publicapi). */
export default function Page() {
  const { t } = useT();
  const steps = ["dev.step1", "dev.step2", "dev.step3", "dev.step4"];
  return (
    <div className="h-full overflow-y-auto bg-bg" data-testid="developers-page">
      <PageHeader title={t("dev.title")} description={t("dev.description")} />
      <div className="mx-auto max-w-3xl space-y-6 px-4 py-6 text-[13px] leading-relaxed text-ink2 sm:px-6">
        <section className="space-y-2">
          <h2 className="text-[15px] font-semibold text-ink">{t("dev.quickstart")}</h2>
          <ol className="list-decimal space-y-1 pl-5">{steps.map((s) => <li key={s}>{t(s)}</li>)}</ol>
        </section>
        <section className="space-y-2">
          <h2 className="text-[15px] font-semibold text-ink">TypeScript</h2>
          <Code testId="dev-ts">{TS}</Code>
          <h2 className="text-[15px] font-semibold text-ink">Python</h2>
          <Code testId="dev-py">{PY}</Code>
          <h2 className="text-[15px] font-semibold text-ink">curl</h2>
          <Code testId="dev-curl">{CURL}</Code>
        </section>
        <section className="space-y-2">
          <h2 className="text-[15px] font-semibold text-ink">{t("dev.acting.title")}</h2>
          <p>{t("dev.acting.service")}</p>
          <p>{t("dev.acting.oauth")}</p>
          <p>{t("dev.acting.limits")}</p>
        </section>
        <section className="space-y-2">
          <h2 className="text-[15px] font-semibold text-ink">{t("dev.hooks.title")}</h2>
          <p>{t("dev.hooks.body")}</p>
          <Code testId="dev-hook">{HOOK}</Code>
        </section>
        <section className="space-y-2">
          <h2 className="text-[15px] font-semibold text-ink">{t("dev.sandbox.title")}</h2>
          <p>{t("dev.sandbox.body")}</p>
        </section>
        <section className="space-y-2">
          <h2 className="text-[15px] font-semibold text-ink">{t("dev.spec.title")}</h2>
          <p>{t("dev.spec.body")}</p>
          <a className="text-accent hover:underline" href="/api/public/openapi.json" target="_blank" rel="noreferrer">openapi.json</a>
        </section>
      </div>
    </div>
  );
}
