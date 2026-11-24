import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, Copy, Send, Square } from 'lucide-react';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { errorMessage } from '@/api/client';
import { llmApi, streamChat } from '@/api/llmEndpoints';
import type { LlmEndpoint, PlaygroundMessage } from '@/api/llmEndpoints';
import { formatDateTime, formatInteger } from '@/i18n/format';

const usd = (v: number) => `$${v < 1 ? v.toFixed(4) : v.toFixed(2)}`;

export function snippets(origin: string, name: string, wsId: string) {
  const base = `${origin}/llm/v1`;
  const curl = `curl ${base}/chat/completions \\
  -H "Authorization: Bearer $MLFLOW_ES_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"model": "${name}", "messages": [{"role": "user", "content": "Hello"}]}'`;
  const python = `import os, requests

r = requests.post(
    "${base}/chat/completions",
    headers={"Authorization": f"Bearer {os.environ['MLFLOW_ES_KEY']}"},
    json={"model": "${name}", "messages": [{"role": "user", "content": "Hello"}]},
    timeout=120,
)
r.raise_for_status()
print(r.json()["choices"][0]["message"]["content"])`;
  const js = `const res = await fetch("${base}/chat/completions", {
  method: "POST",
  headers: {
    Authorization: \`Bearer \${process.env.MLFLOW_ES_KEY}\`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    model: "${name}",
    messages: [{ role: "user", content: "Hello" }],
  }),
});
const data = await res.json();
console.log(data.choices[0].message.content);`;
  return { base, curl, python, js, wsId };
}

function CodeBlock({ label, code }: { label: string; code: string }) {
  const { t } = useTranslation('llm');
  const [copied, setCopied] = useState(false);
  return (
    <div>
      <div className="mb-1 flex items-center justify-between">
        <h4 className="text-xs font-semibold text-ink-700 dark:text-ink-200">{label}</h4>
        <button
          type="button"
          className="btn-ghost text-xs"
          onClick={() => {
            void navigator.clipboard?.writeText(code).then(() => setCopied(true));
          }}
        >
          <Copy className="mr-1 inline h-3 w-3" aria-hidden />
          {copied ? t('code.copied') : t('code.copy')}
        </button>
      </div>
      <pre
        data-i18n-ignore
        className="overflow-x-auto rounded-md bg-ink-100 p-3 font-mono text-xs dark:bg-ink-900"
        tabIndex={0}
      >
        {code}
      </pre>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="card-tight">
      <dt className="text-xs text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="mt-0.5 text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function Playground({ wsId, endpoint, canCall }: { wsId: string; endpoint: LlmEndpoint; canCall: boolean }) {
  const { t } = useTranslation('llm');
  const [messages, setMessages] = useState<PlaygroundMessage[]>([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [footer, setFooter] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const disabled = !canCall || !endpoint.enabled;

  const send = async () => {
    const text = draft.trim();
    if (!text || busy) return;
    const history: PlaygroundMessage[] = [...messages, { role: 'user', content: text }];
    setMessages([...history, { role: 'assistant', content: '' }]);
    setDraft('');
    setBusy(true);
    setError(null);
    setFooter(null);
    abort.current = new AbortController();
    try {
      const done = await streamChat(
        wsId,
        endpoint.name,
        history,
        (piece) =>
          setMessages((cur) => {
            const next = cur.slice();
            const last = next[next.length - 1];
            if (last) next[next.length - 1] = { ...last, content: last.content + piece };
            return next;
          }),
        abort.current.signal,
      );
      if (done.costUsd !== null) {
        setFooter(
          t('playground.cost', {
            tokensIn: formatInteger(done.inputTokens),
            tokensOut: formatInteger(done.outputTokens),
            cost: done.costUsd.toFixed(6),
          }),
        );
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError(errorMessage(e));
    } finally {
      setBusy(false);
      abort.current = null;
    }
  };

  return (
    <section className="card space-y-3" aria-labelledby="llm-playground">
      <h3 id="llm-playground" className="text-sm font-semibold">
        {t('playground.title')}
      </h3>
      <p className="hint">{t('playground.intro')}</p>
      <div
        className="max-h-80 min-h-24 space-y-2 overflow-y-auto rounded-md border border-ink-200 p-3 text-sm dark:border-ink-800"
        aria-live="polite"
        aria-busy={busy}
      >
        {messages.map((m, i) => (
          <div key={i}>
            <span className="text-xs font-semibold text-ink-500 dark:text-ink-400">
              {m.role === 'user' ? t('playground.you') : t('playground.model')}
            </span>
            <p data-i18n-ignore className="whitespace-pre-wrap break-words">
              {m.content}
            </p>
          </div>
        ))}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {footer && <p className="hint tabular-nums">{footer}</p>}
      {disabled && (
        <p className="hint">
          {!canCall ? t('playground.disabledViewer') : t('playground.disabledEndpoint')}
        </p>
      )}
      <form
        className="flex flex-col gap-2 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <label htmlFor="llm-pg-input" className="sr-only">
          {t('playground.placeholder')}
        </label>
        <textarea
          id="llm-pg-input"
          className="input min-h-[2.5rem] flex-1"
          rows={2}
          value={draft}
          disabled={disabled}
          placeholder={t('playground.placeholder')}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              void send();
            }
          }}
        />
        <div className="flex gap-2">
          {busy ? (
            <button type="button" className="btn-secondary" onClick={() => abort.current?.abort()}>
              <Square className="mr-1 inline h-4 w-4" aria-hidden />
              {t('playground.stop')}
            </button>
          ) : (
            <button type="submit" className="btn-primary" disabled={disabled || !draft.trim()}>
              <Send className="mr-1 inline h-4 w-4" aria-hidden />
              {t('playground.send')}
            </button>
          )}
          <button
            type="button"
            className="btn-ghost"
            disabled={busy || messages.length === 0}
            onClick={() => setMessages([])}
          >
            {t('playground.clear')}
          </button>
        </div>
      </form>
    </section>
  );
}

export interface EndpointDetailProps {
  wsId: string;
  endpoint: LlmEndpoint;
  canCall: boolean;
  onBack: () => void;
}

export function EndpointDetail({ wsId, endpoint, canCall, onBack }: EndpointDetailProps) {
  const { t } = useTranslation('llm');
  const series = useQuery({
    queryKey: ['llm-usage-series', endpoint.id],
    queryFn: () => llmApi.usageSeries(endpoint.id, 30),
  });
  const rows = useQuery({
    queryKey: ['llm-usage', wsId, endpoint.id],
    queryFn: () => llmApi.usage(wsId, endpoint.id),
  });
  const totals = series.data?.totals;
  const code = snippets(window.location.origin, endpoint.name, wsId);
  const figure = series.data
    ? {
        data: [
          {
            type: 'bar',
            name: t('detail.chartCalls'),
            x: series.data.daily.map((d) => d.day),
            y: series.data.daily.map((d) => d.calls - d.errors),
          },
          {
            type: 'bar',
            name: t('detail.chartErrors'),
            x: series.data.daily.map((d) => d.day),
            y: series.data.daily.map((d) => d.errors),
          },
        ],
        layout: { barmode: 'stack', title: { text: t('detail.chartTitle') }, height: 260 },
      }
    : null;

  return (
    <div className="space-y-5">
      <button type="button" className="btn-ghost text-sm" onClick={onBack}>
        <ArrowLeft className="mr-1 inline h-4 w-4" aria-hidden />
        {t('detail.back')}
      </button>
      <header>
        <h2 className="font-mono text-lg font-semibold" data-i18n-ignore>
          {endpoint.name}
        </h2>
        <p className="text-sm text-ink-600 dark:text-ink-300" data-i18n-ignore>
          {endpoint.primary_provider_name} / {endpoint.primary_model}
          {endpoint.fallback_model ? ` -> ${endpoint.fallback_provider_name} / ${endpoint.fallback_model}` : ''}
        </p>
      </header>

      <section aria-labelledby="llm-usage-h" className="space-y-3">
        <h3 id="llm-usage-h" className="text-sm font-semibold">
          {t('detail.usage')}
        </h3>
        {series.isError && (
          <p role="alert" className="error">
            {errorMessage(series.error)}
          </p>
        )}
        <dl className="grid grid-cols-2 gap-3 lg:grid-cols-6">
          <Stat label={t('detail.calls')} value={formatInteger(totals?.calls ?? 0)} />
          <Stat label={t('detail.tokensIn')} value={formatInteger(totals?.input_tokens ?? 0)} />
          <Stat label={t('detail.tokensOut')} value={formatInteger(totals?.output_tokens ?? 0)} />
          <Stat label={t('detail.cost')} value={usd(totals?.cost_usd ?? 0)} />
          <Stat label={t('detail.errors')} value={formatInteger(totals?.errors ?? 0)} />
          <Stat
            label={t('detail.p50')}
            value={totals?.p50_latency_ms != null ? `${formatInteger(totals.p50_latency_ms)} ms` : '-'}
          />
        </dl>
        <PlotlyFigure
          figure={figure}
          loading={series.isLoading}
          ariaLabel={t('detail.chartTitle')}
          hideToolbar
          height={260}
        />
        <p className="hint">{t('detail.metadataOnly')}</p>
      </section>

      <Playground wsId={wsId} endpoint={endpoint} canCall={canCall} />

      <section className="card space-y-3" aria-labelledby="llm-code-h">
        <h3 id="llm-code-h" className="text-sm font-semibold">
          {t('code.title')}
        </h3>
        <p className="hint">{t('code.note')}</p>
        <p className="text-xs">
          {t('code.baseUrl')}: <code data-i18n-ignore className="font-mono">{code.base}</code>
        </p>
        <CodeBlock label={t('code.curl')} code={code.curl} />
        <CodeBlock label={t('code.python')} code={code.python} />
        <CodeBlock label={t('code.js')} code={code.js} />
        <p className="hint">{t('code.key')}</p>
      </section>

      <section aria-labelledby="llm-recent-h" className="space-y-2">
        <h3 id="llm-recent-h" className="text-sm font-semibold">
          {t('detail.recent')}
        </h3>
        {rows.data && rows.data.length === 0 ? (
          <p className="hint">{t('detail.recentEmpty')}</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-ink-50 dark:bg-ink-900">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">{t('detail.col.time')}</th>
                  <th scope="col" className="px-3 py-2 font-medium">{t('detail.col.model')}</th>
                  <th scope="col" className="px-3 py-2 font-medium">{t('detail.col.status')}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">{t('detail.col.tokens')}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">{t('detail.col.cost')}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">{t('detail.col.latency')}</th>
                </tr>
              </thead>
              <tbody>
                {(rows.data ?? []).map((r) => (
                  <tr key={r.id} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="whitespace-nowrap px-3 py-1.5">{formatDateTime(r.created_at)}</td>
                    <td className="px-3 py-1.5 font-mono" data-i18n-ignore>
                      {r.model}
                      {r.fallback_used ? ` (${t('detail.fallbackUsed')})` : ''}
                    </td>
                    <td className="px-3 py-1.5" data-i18n-ignore>
                      {r.status} {r.http_status}
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {formatInteger(r.input_tokens)} / {formatInteger(r.output_tokens)}
                      {r.estimated ? ` (${t('detail.estimated')})` : ''}
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{usd(r.cost_usd)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{formatInteger(r.latency_ms)} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
