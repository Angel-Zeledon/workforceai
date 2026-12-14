/**
 * Settings of the Traces tab: how long traces are kept, which apps' traces are
 * limited to one project's readers, and masking rules applied when traces are
 * stored. Every member reads and can test masking; only workspace admins change
 * anything (`can_manage` from the API, which enforces the same).
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Lock, Pencil, Plus, Trash2, X } from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { projectsApi } from '@/api/endpoints';
import { MASK_DETECTORS, genaiApi } from '@/api/genai';
import type { GenaiSettings, MaskDetector, MaskRule, MaskTestResult } from '@/api/genai';
import { DEFAULT_REPLACEMENT, maskRuleBody } from './helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

function useServices(wsId: string) {
  return useQuery({ queryKey: ['genai-services', wsId], queryFn: () => genaiApi.services(wsId) });
}

/** Free-text app name with the names seen in traces as suggestions; blank means every app. */
function ServiceInput({
  id,
  value,
  onChange,
  services,
  label,
  disabled,
}: {
  id: string;
  value: string;
  onChange: (v: string) => void;
  services: string[];
  label: string;
  disabled?: boolean;
}) {
  const { t } = useTranslation('genai');
  return (
    <div className="flex items-center gap-1">
      <label className="block text-xs">
      {label}
      <input
        className="input mt-1 w-full"
        list={`${id}-list`}
        value={value}
        maxLength={120}
        disabled={disabled}
        placeholder={t('settings.allApps')}
        onChange={(e) => onChange(e.target.value)}
      />
      <datalist id={`${id}-list`}>
        {services.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>
    </label>
      <HelpTip id="deploy.genaiAllApps" />
    </div>
  );
}

function MatchList({ result }: { result: MaskTestResult }) {
  const { t } = useTranslation('genai');
  return (
    <div className="space-y-2">
      <p className="text-xs font-medium">{t('masking.result', { count: result.total })}</p>
      <CodeBox raw className="max-h-60 whitespace-pre-wrap break-words">
        {result.masked}
      </CodeBox>
      {result.matches.length > 0 && (
        <ul className="flex flex-wrap gap-1.5 text-xs">
          {result.matches.map((m) => (
            <li key={`${m.name}-${m.detector}`} className="pill-neutral">
              <span data-i18n-ignore>{m.name}</span>: {m.count}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RetentionCard({ wsId, settings }: { wsId: string; settings: GenaiSettings }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const [value, setValue] = useState(settings.retention_days == null ? '' : String(settings.retention_days));
  const n = Number(value);
  const valid = value.trim() === '' || (Number.isInteger(n) && n >= 1 && n <= settings.max_retention_days);
  const save = useMutation({
    mutationFn: () => genaiApi.putSettings(wsId, { retention_days: value.trim() === '' ? null : n }),
    onSuccess: (s) => {
      qc.setQueryData(['genai-settings', wsId], s);
      void qc.invalidateQueries({ queryKey: ['genai-config', wsId] });
    },
  });
  return (
    <section aria-labelledby="genai-retention-h" className="card space-y-3">
      <div>
        <h3 id="genai-retention-h" className="text-sm font-semibold">
          {t('settings.retentionTitle')} <HelpTip id="workspace.genaiRetention" />
        </h3>
        <p className="hint">
          {t('settings.retentionNow', { count: settings.effective_retention_days })}{' '}
          {settings.retention_days == null ? t('settings.retentionDefault') : null}
        </p>
      </div>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid) save.mutate();
        }}
      >
        <HelpLabel help="workspace.genaiRetention" label={t('settings.retentionDays')} className="block text-xs">
          <input
            className="input mt-1 w-32"
            type="number"
            inputMode="numeric"
            min={1}
            max={settings.max_retention_days}
            value={value}
            disabled={!settings.can_manage}
            placeholder={String(settings.effective_retention_days)}
            onChange={(e) => setValue(e.target.value)}
          />
        </HelpLabel>
        {settings.can_manage && (
          <button type="submit" className="btn-primary" disabled={!valid || save.isPending}>
            {t('settings.save')}
          </button>
        )}
        <p className="hint w-full">{t('settings.retentionHint', { max: settings.max_retention_days })}</p>
        {!valid && <p className="error w-full">{t('settings.retentionInvalid', { max: settings.max_retention_days })}</p>}
        {save.isError && (
          <p role="alert" className="error w-full">
            {errorMessage(save.error)}
          </p>
        )}
        {save.isSuccess && (
          <p role="status" className="hint w-full">
            {t('settings.saved')}
          </p>
        )}
      </form>
    </section>
  );
}

function AppProjectsCard({ wsId, settings, services }: { wsId: string; settings: GenaiSettings; services: string[] }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: settings.can_manage,
  });
  const [service, setService] = useState('');
  const [projectId, setProjectId] = useState('');
  const put = useMutation({
    mutationFn: (body: { service: string; project_id: string | null }) => genaiApi.putAppProject(wsId, body),
    onSuccess: (r) => {
      qc.setQueryData<GenaiSettings>(['genai-settings', wsId], (cur) => (cur ? { ...cur, app_projects: r.app_projects } : cur));
      void qc.invalidateQueries({ queryKey: ['genai-traces', wsId] });
      setService('');
      setProjectId('');
    },
  });
  const list = projects.data ?? [];
  return (
    <section aria-labelledby="genai-appproj-h" className="card space-y-3">
      <div>
        <h3 id="genai-appproj-h" className="text-sm font-semibold">
          {t('settings.appsTitle')} <HelpTip id="workspace.genaiAppProject" />
        </h3>
        <p className="hint">{t('settings.appsIntro')}</p>
      </div>
      {settings.app_projects.length === 0 ? (
        <p className="hint">{t('settings.appsEmpty')}</p>
      ) : (
        <ul className="divide-y divide-ink-100 text-sm dark:divide-ink-800">
          {settings.app_projects.map((m) => (
            <li key={m.service} className="flex flex-wrap items-center gap-2 py-2">
              <Lock className="h-3.5 w-3.5 text-ink-500" aria-hidden />
              <span className="font-mono" data-i18n-ignore>
                {m.service}
              </span>
              <span className="text-ink-500">{t('settings.appsTo')}</span>
              <span className="font-medium" data-i18n-ignore>
                {m.project_name ?? m.project_id}
              </span>
              {settings.can_manage && (
                <button
                  type="button"
                  className="btn-ghost ml-auto p-1 text-ink-500 hover:text-danger-700"
                  aria-label={t('settings.appsRemove', { service: m.service })}
                  disabled={put.isPending}
                  onClick={() => put.mutate({ service: m.service, project_id: null })}
                >
                  <X className="h-3.5 w-3.5" aria-hidden />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {settings.can_manage && (
        <form
          className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            if (service.trim() && projectId) put.mutate({ service: service.trim(), project_id: projectId });
          }}
        >
          <HelpLabel help="deploy.genaiService" label={t('settings.appsService')} className="block text-xs">
            <input
              className="input mt-1 w-full"
              list="genai-appproj-services"
              value={service}
              maxLength={120}
              onChange={(e) => setService(e.target.value)}
            />
            <datalist id="genai-appproj-services">
              {services.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </HelpLabel>
          <HelpLabel help="workspace.genaiAppProject" label={t('settings.appsProject')} className="block text-xs">
            <select className="input mt-1 w-full" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
              <option value="">{t('settings.appsPickProject')}</option>
              {list.map((p) => (
                <option key={p.id} value={p.id} data-i18n-ignore>
                  {p.name}
                </option>
              ))}
            </select>
          </HelpLabel>
          <button type="submit" className="btn-primary" disabled={!service.trim() || !projectId || put.isPending}>
            {t('settings.appsSave')}
          </button>
        </form>
      )}
      {put.isError && (
        <p role="alert" className="error">
          {errorMessage(put.error)}
        </p>
      )}
    </section>
  );
}

function MaskRuleDialog({
  wsId,
  rule,
  services,
  onClose,
}: {
  wsId: string;
  rule: MaskRule | null;
  services: string[];
  onClose: () => void;
}) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const [form, setForm] = useState({
    name: rule?.name ?? '',
    detector: (rule?.detector ?? 'email') as MaskDetector,
    pattern: rule?.pattern ?? '',
    replacement: rule?.replacement ?? '',
    service: rule?.service ?? '',
    enabled: rule?.enabled ?? true,
  });
  const [sample, setSample] = useState('');
  const set = (patch: Partial<typeof form>) => setForm((cur) => ({ ...cur, ...patch }));
  const body = maskRuleBody(form);
  const ready = body.name !== '' && (form.detector !== 'regex' || form.pattern.trim() !== '');
  const save = useMutation({
    mutationFn: () => (rule ? genaiApi.patchMaskRule(rule.id, body) : genaiApi.createMaskRule(wsId, body)),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['genai-mask-rules', wsId] });
      onClose();
    },
  });
  const test = useMutation({
    mutationFn: () => genaiApi.testMask(wsId, { text: sample, service: body.service ?? null, rules: [body] }),
  });
  return (
    <Dialog
      open
      onClose={onClose}
      size="md"
      title={rule ? t('masking.editTitle') : t('masking.addTitle')}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel')}
          </button>
          <button type="button" className="btn-primary" disabled={!ready || save.isPending} onClick={() => save.mutate()}>
            {t('masking.saveRule')}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        <HelpLabel help="deploy.genaiMaskName" label={t('masking.name')} className="block text-xs">
          <input className="input mt-1 w-full" value={form.name} maxLength={80} onChange={(e) => set({ name: e.target.value })} />
        </HelpLabel>
        <HelpLabel help="workspace.genaiMaskDetector" label={<span className="inline-flex items-center gap-1">
            {t('masking.detector')} 
          </span>} className="block text-xs">
<select
            className="input mt-1 w-full"
            value={form.detector}
            onChange={(e) => set({ detector: e.target.value as MaskDetector })}
          >
            {MASK_DETECTORS.map((d) => (
              <option key={d} value={d}>
                {t(`masking.detectors.${d}`)}
              </option>
            ))}
          </select>
</HelpLabel>
        {form.detector === 'regex' && (
          <HelpLabel help="deploy.genaiMaskPattern" label={t('masking.pattern')} className="block text-xs">
            <input
              className="input mt-1 w-full font-mono"
              value={form.pattern}
              maxLength={300}
              spellCheck={false}
              onChange={(e) => set({ pattern: e.target.value })}
            />
            <span className="hint mt-1 block">{t('masking.patternHint')}</span>
          </HelpLabel>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <HelpLabel help="deploy.genaiMaskReplacement" label={t('masking.replacement')} className="block text-xs">
            <input
              className="input mt-1 w-full font-mono"
              value={form.replacement}
              maxLength={40}
              placeholder={DEFAULT_REPLACEMENT[form.detector]}
              onChange={(e) => set({ replacement: e.target.value })}
            />
          </HelpLabel>
          <ServiceInput
            id="genai-mask-service"
            label={t('masking.service')}
            value={form.service}
            services={services}
            onChange={(v) => set({ service: v })}
          />
        </div>
        <div className="flex items-center gap-1">
          <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
          {t('masking.enabled')}
        </label>
          <HelpTip id="deploy.genaiMaskEnabled" />
        </div>
        {save.isError && (
          <p role="alert" className="error">
            {errorMessage(save.error)}
          </p>
        )}

        <fieldset className="space-y-2 border-t border-ink-200 pt-3 dark:border-ink-800">
          <legend className="text-xs font-medium">{t('masking.tryRule')}</legend>
          <textarea
            className="input w-full text-xs"
            rows={3}
            maxLength={20000}
            aria-label={t('masking.sample')}
            placeholder={t('masking.samplePlaceholder')}
            value={sample}
            onChange={(e) => setSample(e.target.value)}
          />
          <button
            type="button"
            className="btn-secondary text-xs"
            disabled={!ready || !sample.trim() || test.isPending}
            onClick={() => test.mutate()}
          >
            {t('masking.testRule')}
          </button>
          {test.isError && (
            <p role="alert" className="error">
              {errorMessage(test.error)}
            </p>
          )}
          {test.data && <MatchList result={test.data} />}
        </fieldset>
      </div>
    </Dialog>
  );
}

function MaskTestBox({ wsId, services }: { wsId: string; services: string[] }) {
  const { t } = useTranslation('genai');
  const [text, setText] = useState('');
  const [service, setService] = useState('');
  const test = useMutation({
    mutationFn: () => genaiApi.testMask(wsId, { text, ...(service.trim() ? { service: service.trim() } : {}) }),
  });
  return (
    <div className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800">
      <p className="text-xs font-medium">{t('masking.testTitle')}</p>
      <p className="hint">{t('masking.testIntro')}</p>
      <textarea
        className="input w-full text-xs"
        rows={4}
        maxLength={20000}
        aria-label={t('masking.sample')}
        placeholder={t('masking.samplePlaceholder')}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-[12rem] flex-1">
          <ServiceInput id="genai-mask-test-service" label={t('masking.testService')} value={service} services={services} onChange={setService} />
        </div>
        <button type="button" className="btn-secondary" disabled={!text.trim() || test.isPending} onClick={() => test.mutate()}>
          {t('masking.test')}
        </button>
      </div>
      {test.isError && (
        <p role="alert" className="error">
          {errorMessage(test.error)}
        </p>
      )}
      {test.data && <MatchList result={test.data} />}
    </div>
  );
}

function MaskingCard({ wsId, canManage, services }: { wsId: string; canManage: boolean; services: string[] }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const rules = useQuery({ queryKey: ['genai-mask-rules', wsId], queryFn: () => genaiApi.maskRules(wsId) });
  const [editing, setEditing] = useState<MaskRule | 'new' | null>(null);
  const [removing, setRemoving] = useState<MaskRule | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: ['genai-mask-rules', wsId] });
  const toggle = useMutation({
    mutationFn: (r: MaskRule) => genaiApi.patchMaskRule(r.id, { enabled: !r.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (r: MaskRule) => genaiApi.deleteMaskRule(r.id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });
  const list = rules.data ?? [];
  return (
    <section aria-labelledby="genai-masking-h" className="card space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="genai-masking-h" className="text-sm font-semibold">
            {t('masking.title')} <HelpTip id="workspace.genaiMasking" />
          </h3>
          <p className="hint max-w-2xl">{t('masking.intro')}</p>
        </div>
        {canManage && (
          <button type="button" className="btn-primary text-xs" onClick={() => setEditing('new')}>
            <Plus className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('masking.add')}
          </button>
        )}
      </div>
      {rules.isError && (
        <p role="alert" className="error">
          {errorMessage(rules.error)}
        </p>
      )}
      {rules.data && list.length === 0 && <p className="hint">{t('masking.empty')}</p>}
      {list.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-ink-200 text-xs text-ink-500 dark:border-ink-800">
              <tr>
                <th scope="col" className="px-2 py-1.5 font-medium">{t('masking.name')}</th>
                <th scope="col" className="px-2 py-1.5 font-medium">{t('masking.detector')}</th>
                <th scope="col" className="px-2 py-1.5 font-medium">{t('masking.replacement')}</th>
                <th scope="col" className="px-2 py-1.5 font-medium">{t('masking.service')}</th>
                <th scope="col" className="px-2 py-1.5 font-medium">{t('masking.enabled')}</th>
                {canManage && <th scope="col" className="px-2 py-1.5" />}
              </tr>
            </thead>
            <tbody>
              {list.map((r) => (
                <tr key={r.id} className="border-t border-ink-100 align-top dark:border-ink-800">
                  <td className="px-2 py-1.5 font-medium" data-i18n-ignore>
                    {r.name}
                  </td>
                  <td className="px-2 py-1.5 text-xs">
                    {t(`masking.detectors.${r.detector}`)}
                    {r.pattern && (
                      <span className="block break-all font-mono text-ink-500" data-i18n-ignore>
                        {r.pattern}
                      </span>
                    )}
                  </td>
                  <td className="px-2 py-1.5 font-mono text-xs" data-i18n-ignore>
                    {r.replacement || DEFAULT_REPLACEMENT[r.detector] || '-'}
                  </td>
                  <td className="px-2 py-1.5 text-xs">
                    {r.service ? <span data-i18n-ignore>{r.service}</span> : t('settings.allApps')}
                  </td>
                  <td className="px-2 py-1.5">
                    {canManage ? (
                      <input
                        type="checkbox"
                        checked={r.enabled}
                        aria-label={t('masking.toggle', { name: r.name })}
                        disabled={toggle.isPending}
                        onChange={() => toggle.mutate(r)}
                      />
                    ) : (
                      <span className={r.enabled ? 'pill-success' : 'pill-neutral'}>
                        {r.enabled ? t('masking.on') : t('masking.off')}
                      </span>
                    )}
                  </td>
                  {canManage && (
                    <td className="whitespace-nowrap px-2 py-1.5 text-right">
                      <button
                        type="button"
                        className="btn-ghost p-1"
                        aria-label={t('masking.edit', { name: r.name })}
                        onClick={() => setEditing(r)}
                      >
                        <Pencil className="h-3.5 w-3.5" aria-hidden />
                      </button>
                      <button
                        type="button"
                        className="btn-ghost p-1 text-danger-700 dark:text-danger-400"
                        aria-label={t('masking.delete', { name: r.name })}
                        onClick={() => setRemoving(r)}
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden />
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {toggle.isError && (
        <p role="alert" className="error">
          {errorMessage(toggle.error)}
        </p>
      )}
      <MaskTestBox wsId={wsId} services={services} />
      {editing && (
        <MaskRuleDialog
          key={editing === 'new' ? 'new' : editing.id}
          wsId={wsId}
          rule={editing === 'new' ? null : editing}
          services={services}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={!!removing}
        title={t('masking.deleteTitle')}
        body={t('masking.deleteBody')}
        confirmLabel={t('masking.deleteConfirm')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => {
          setRemoving(null);
          remove.reset();
        }}
      />
    </section>
  );
}

export function TraceSettingsPanel({ wsId }: { wsId: string }) {
  const { t } = useTranslation('genai');
  const settings = useQuery({ queryKey: ['genai-settings', wsId], queryFn: () => genaiApi.settings(wsId) });
  const services = useServices(wsId);
  const s = settings.data;
  const names = services.data ?? [];
  if (settings.isError) {
    return (
      <div className="card space-y-3" role="alert">
        <ErrorBanner error={settings.error} />
        <button type="button" className="btn-secondary" onClick={() => void settings.refetch()}>
          {t('actions.retry')}
        </button>
      </div>
    );
  }
  if (!s) return <p className="hint">{t('detail.loading')}</p>;
  return (
    <div className="space-y-4">
      {!s.can_manage && <p className="hint">{t('settings.adminOnly')}</p>}
      <RetentionCard key={String(s.retention_days)} wsId={wsId} settings={s} />
      <AppProjectsCard wsId={wsId} settings={s} services={names} />
      <MaskingCard wsId={wsId} canManage={s.can_manage} services={names} />
    </div>
  );
}
