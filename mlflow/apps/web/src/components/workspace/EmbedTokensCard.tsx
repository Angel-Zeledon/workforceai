/** Settings > Security > Embedded views: signed, expiring tokens with allowed parent sites. */
import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Copy, Frame } from 'lucide-react';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import {
  parseAttributes,
  rowSecurityApi,
  splitList,
  type EmbedTokenCreated,
  type EmbedTokenRead,
  type EmbedTokenWrite,
} from '@/api/rowSecurity';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { formatDate } from '@/i18n/format';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { copyText } from '@/lib/copyText';

const HOURS = [1, 8, 24, 168, 720];

export function EmbedTokensCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const tokens = useQuery({ queryKey: ['embed-tokens', wsId], queryFn: () => rowSecurityApi.embedTokens(wsId) });
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId) });
  const [kind, setKind] = useState<'data_source' | 'dashboard'>('data_source');
  const [object, setObject] = useState('');
  const [origins, setOrigins] = useState('');
  const [hours, setHours] = useState(1);
  const [attrs, setAttrs] = useState('');
  const [label, setLabel] = useState('');
  const [created, setCreated] = useState<EmbedTokenCreated | null>(null);
  const [target, setTarget] = useState<EmbedTokenRead | null>(null);

  const body: EmbedTokenWrite | null =
    object.trim() && splitList(origins).length
      ? {
          kind,
          object_id: object.trim(),
          origins: splitList(origins),
          attrs: parseAttributes(attrs),
          ttl_seconds: hours * 3600,
          label: label.trim() || undefined,
        }
      : null;

  const create = useMutation({
    mutationFn: (b: EmbedTokenWrite) => rowSecurityApi.createEmbedToken(wsId, b),
    onSuccess: (r) => {
      setCreated(r);
      void qc.invalidateQueries({ queryKey: ['embed-tokens', wsId] });
      void qc.invalidateQueries({ queryKey: ['billing', wsId] });
    },
  });
  const revoke = useMutation({
    mutationFn: (tk: EmbedTokenRead) => rowSecurityApi.revokeEmbedToken(wsId, tk.id),
    onSuccess: () => {
      setTarget(null);
      void qc.invalidateQueries({ queryKey: ['embed-tokens', wsId] });
    },
  });

  return (
    <Card
      header={
        <>
          <Frame className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('security.embed.title')}</span>
          <HelpTip id="workspace.embedToken" />
        </>
      }
    >
      <p className="mb-4 text-sm text-ink-500 dark:text-ink-400">{t('security.embed.intro')}</p>

      {created && (
        <div role="status" className="mb-4 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-950">
          <div className="mb-1 inline-flex items-center gap-1 font-medium">
            {t('security.embed.token')}
            <HelpTip id="workspace.embedShownOnce" />
          </div>
          <div className="flex items-center gap-2">
            <code className="min-w-0 flex-1 break-all rounded bg-white px-2 py-1 text-xs dark:bg-ink-900">{created.token}</code>
            <Button icon={Copy} aria-label={t('security.embed.copy')} onClick={() => void copyText(created.token)} />
          </div>
          <p className="hint mt-2">{t('security.embed.tokenNote')}</p>
          <p className="hint mt-1">
            {t('security.embed.frameAncestors')}: <code>{created.frame_ancestors}</code>
          </p>
          <div className="mt-2">
            <Button onClick={() => setCreated(null)}>{t('security.embed.dismiss')}</Button>
          </div>
        </div>
      )}

      {tokens.error && <ErrorBanner error={tokens.error} className="mb-3" />}
      {tokens.data && tokens.data.length === 0 && <p className="hint mb-3">{t('security.embed.none')}</p>}
      {tokens.data && tokens.data.length > 0 && (
        <div className="table-scroll mb-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-ink-500">
              <tr>
                <th className="py-2 pr-3 text-left font-medium">
                  <span className="inline-flex items-center gap-1">{t('security.embed.label')}<HelpTip id="workspace.embedLabel" /></span>
                </th>
                <th className="py-2 pr-3 text-left font-medium">
                  <span className="inline-flex items-center gap-1">{t('security.embed.origins')}<HelpTip id="workspace.embedOrigins" /></span>
                </th>
                <th className="py-2 pr-3 text-left font-medium">{t('security.embed.expires')}</th>
                <th className="py-2 pr-3 text-left font-medium">
                  <span className="inline-flex items-center gap-1">{t('security.embed.status')}<HelpTip id="workspace.embedStatus" /></span>
                </th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {tokens.data.map((tk) => (
                <tr key={tk.id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                  <td className="py-2 pr-3">{tk.label ?? tk.object_id}</td>
                  <td className="py-2 pr-3">{tk.origins.join(', ')}</td>
                  <td className="py-2 pr-3">{formatDate(tk.expires_at)}</td>
                  <td className="py-2 pr-3">{t(`security.embed.statuses.${tk.status}`)}</td>
                  <td className="py-2 text-right">
                    {tk.status === 'active' && (
                      <Button className="!text-red-600 dark:!text-red-400" onClick={() => setTarget(tk)}>
                        {t('security.embed.revoke')}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form
        className="grid gap-4 md:grid-cols-3"
        onSubmit={(e) => {
          e.preventDefault();
          setCreated(null);
          if (body) create.mutate(body);
        }}
      >
        <div>
          <label className="field" htmlFor={`${id}-kind`}>{t('security.embed.kind')}</label>
          <select id={`${id}-kind`} className="input" value={kind} onChange={(e) => { setKind(e.target.value as 'data_source' | 'dashboard'); setObject(''); }}>
            <option value="data_source">{t('security.embed.kinds.data_source')}</option>
            <option value="dashboard">{t('security.embed.kinds.dashboard')}</option>
          </select>
        </div>
        <div>
          <label className="field" htmlFor={`${id}-obj`}>{t('security.embed.object')}</label>
          {kind === 'data_source' ? (
            <select id={`${id}-obj`} className="input" value={object} onChange={(e) => setObject(e.target.value)}>
              <option value="">{t('security.rls.pickSource')}</option>
              {sources.data?.map((s) => (<option key={s.id} value={s.id}>{s.name}</option>))}
            </select>
          ) : (
            <input id={`${id}-obj`} className="input" value={object} onChange={(e) => setObject(e.target.value)} />
          )}
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-orig`} help="workspace.embedOrigins">{t('security.embed.origins')}</HelpLabel>
          <input id={`${id}-orig`} className="input" value={origins} placeholder={t('security.embed.originsPlaceholder')} onChange={(e) => setOrigins(e.target.value)} />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-ttl`} help="workspace.embedLifetime">{t('security.embed.lifetime')}</HelpLabel>
          <select id={`${id}-ttl`} className="input" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {HOURS.map((h) => (<option key={h} value={h}>{t(`security.embed.hours.${h}` as 'security.embed.hours.1')}</option>))}
          </select>
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-attrs`} help="workspace.embedAttrs">{t('security.embed.attrs')}</HelpLabel>
          <textarea id={`${id}-attrs`} className="input" rows={2} value={attrs} placeholder={t('security.embed.attrsPlaceholder')} onChange={(e) => setAttrs(e.target.value)} />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-lbl`} help="workspace.embedLabel">{t('security.embed.label')}</HelpLabel>
          <input id={`${id}-lbl`} className="input" value={label} placeholder={t('security.embed.labelPlaceholder')} onChange={(e) => setLabel(e.target.value)} />
        </div>
        <div className="md:col-span-3">
          <Button type="submit" variant="primary" disabled={!body || create.isPending}>
            {create.isPending ? t('security.embed.creating') : t('security.embed.create')}
          </Button>
        </div>
        {create.error && <ErrorBanner error={create.error} />}
      </form>

      <ConfirmDialog
        open={!!target}
        title={t('security.embed.revokeTitle')}
        body={t('security.embed.revokeBody')}
        confirmLabel={t('security.embed.revokeConfirm')}
        pending={revoke.isPending}
        error={revoke.error ? errorMessage(revoke.error) : undefined}
        onConfirm={() => target && revoke.mutate(target)}
        onClose={() => setTarget(null)}
      />
    </Card>
  );
}
