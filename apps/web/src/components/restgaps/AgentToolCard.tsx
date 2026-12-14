/** Deployment overview: the model as a JSON-schema tool any agent framework can load. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Bot, Download } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { restGapsApi } from '@/api/restGaps';
import { CopyField } from '@/components/deploy/CopyField';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';

export function AgentToolCard({ slug, active }: { slug: string; active: boolean }) {
  const { t } = useTranslation('restgaps');
  const manifest = useQuery({
    queryKey: ['deployments', slug, 'tool-manifest'],
    queryFn: () => restGapsApi.toolManifest(slug),
    enabled: active,
    retry: false,
  });
  const m = manifest.data;
  const json = m ? JSON.stringify(m, null, 2) : '';
  const download = () => {
    const url = URL.createObjectURL(new Blob([json], { type: 'application/json' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${m?.name.replace(/[^\w.-]+/g, '_') ?? 'tool'}.json`;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return (
    <Card
      header={
        <>
          <Bot className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="platform.agentTool">{t('tool.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3 text-sm text-ink-700 dark:text-ink-200">
        <p>{t('tool.lead')}</p>
        {!active ? <p className="hint">{t('tool.inactive')}</p> : null}
        {active && manifest.isPending ? <p className="hint">{t('tool.loading')}</p> : null}
        {manifest.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {errorMessage(manifest.error)}
          </p>
        ) : null}
        {m ? (
          <div className="space-y-3" data-testid="agent-tool">
            <CopyField label={t('tool.name')} value={m.name} />
            <p>
              {t('tool.call')}: <span className="font-mono text-[12.5px]">{m.invoke.method} {m.invoke.path}</span>
            </p>
            <CopyField label={t('tool.copy')} value={json} multiline />
            <Button icon={Download} onClick={download}>
              {t('tool.download')}
            </Button>
          </div>
        ) : null}
      </div>
    </Card>
  );
}
