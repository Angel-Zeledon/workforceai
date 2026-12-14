/**
 * Adverse-action reason codes of a deployment: the table that turns model inputs into the reasons a
 * person reads (English and Spanish), how many to give and how they are worked out, a preview on sample
 * rows, the stability check and a printable notice. Shown when the deployment has its yes/no decision on.
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, FileText, Loader2, Plus, Trash2, Wand2 } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import {
  reasonCodesApi,
  type Baseline,
  type CheckReport,
  type Lang,
  type Method,
  type Preview,
  type PreviewRow,
  type ReasonCodes,
  type ReasonEntry,
} from '@/api/reasonCodes';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime, formatInteger, formatNumber, formatPercent } from '@/i18n/format';
import {
  blankEntry,
  cleanEntries,
  parseFeatures,
  patch,
  printHtml,
  tableProblem,
  unmapped,
} from '@/components/deploy/reasonCodes.helpers';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-900 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:opacity-60 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'mb-1 flex items-center gap-1 text-[12px] font-medium text-ink-600 dark:text-ink-300';

interface Draft {
  enabled: boolean;
  adverse: 'yes' | 'no';
  topN: number;
  method: Method;
  baseline: Baseline;
  language: Lang;
  entries: ReasonEntry[];
}

function fromServer(d: ReasonCodes): Draft {
  return {
    enabled: d.enabled,
    adverse: d.adverse_decision,
    topN: d.top_n,
    method: d.method,
    baseline: d.baseline,
    language: d.language,
    entries: d.entries.map((e) => ({ ...e, features: [...e.features], text: { ...e.text } })),
  };
}

function Notice({ tone, children }: { tone: 'warn' | 'danger' | 'info'; children: ReactNode }) {
  const cls =
    tone === 'danger'
      ? 'bg-danger-50 text-danger-700 dark:bg-danger-500/15 dark:text-danger-400'
      : tone === 'warn'
        ? 'bg-warn-50 text-warn-700 dark:bg-warn-500/15 dark:text-warn-500'
        : 'bg-ink-50 text-ink-700 dark:bg-ink-800 dark:text-ink-200';
  return (
    <p role="status" className={`flex items-start gap-2 rounded-lg px-3 py-2 text-[13px] ${cls}`}>
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

export function ReasonCodesCard({ deploymentId, canWrite }: { deploymentId: string; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['deployments', deploymentId, 'reason-codes'];
  const query = useQuery({ queryKey: key, queryFn: () => reasonCodesApi.get(deploymentId), retry: false });
  const server = query.data;
  const [draft, setDraft] = useState<Draft | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [noticeFor, setNoticeFor] = useState<PreviewRow | null>(null);

  useEffect(() => {
    if (server) setDraft(fromServer(server));
  }, [server]);

  const dirty = useMemo(
    () => !!server && !!draft && JSON.stringify(fromServer(server)) !== JSON.stringify(draft),
    [server, draft],
  );

  const save = useMutation({
    mutationFn: (d: Draft) =>
      reasonCodesApi.save(deploymentId, {
        enabled: d.enabled,
        adverse_decision: d.adverse,
        top_n: d.topN,
        method: d.method,
        baseline: d.baseline,
        language: d.language,
        entries: cleanEntries(d.entries),
      }),
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      setPreview(null);
    },
  });
  const suggest = useMutation({
    mutationFn: () => reasonCodesApi.suggest(deploymentId),
    onSuccess: (data) => setDraft((d) => (d ? { ...d, entries: data.entries } : d)),
  });
  const run = useMutation({
    mutationFn: (d: Draft) =>
      reasonCodesApi.preview(deploymentId, {
        adverse_decision: d.adverse,
        top_n: d.topN,
        method: d.method,
        baseline: d.baseline,
        language: d.language,
        entries: cleanEntries(d.entries),
        sample: 8,
      }),
    onSuccess: setPreview,
  });
  const check = useMutation({
    mutationFn: () => reasonCodesApi.check(deploymentId),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });

  if (query.isError || !server || !draft) {
    if (query.isError) {
      return (
        <Card header={<>{t('reasonCodes.title')}</>}>
          <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
            {errorMessage(query.error)}
          </p>
        </Card>
      );
    }
    return null;
  }

  const set = (change: Partial<Draft>) => setDraft({ ...draft, ...change });
  const problem = tableProblem(draft.entries, draft.enabled);
  const free = unmapped(draft.entries, server.features);
  const noRule = server.decision_rule === null;
  const locked = !canWrite;
  const problemText = problem
    ? t(`reasonCodes.problem.${problem.kind}`, {
        code: 'code' in problem ? problem.code : '',
        feature: 'feature' in problem ? problem.feature : '',
      })
    : null;

  return (
    <Card
      header={
        <>
          {t('reasonCodes.title')}
          <HelpTip id="deploy.reasonCode" />
        </>
      }
    >
      <div className="space-y-4 text-[13px] text-ink-700 dark:text-ink-200">
        <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('reasonCodes.intro')}</p>
        {noRule ? <Notice tone="warn">{t('reasonCodes.needsRule')}</Notice> : null}

        <div className="flex items-center gap-3">
          <Switch
            checked={draft.enabled}
            disabled={locked || noRule}
            aria-label={t('reasonCodes.switch')}
            onChange={(v) => set({ enabled: v })}
          />
          <span>{draft.enabled ? t('reasonCodes.on', { n: draft.topN }) : t('reasonCodes.off')}</span>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div>
            <span className={LABEL} id="rc-adverse">
              {t('reasonCodes.adverse')}
              <HelpTip id="deploy.reasonAdverse" />
            </span>
            <Select
              aria-labelledby="rc-adverse"
              disabled={locked}
              value={draft.adverse}
              onChange={(v) => set({ adverse: v as 'yes' | 'no' })}
              options={[
                { value: 'yes', label: t('reasonCodes.adverseYes') },
                { value: 'no', label: t('reasonCodes.adverseNo') },
              ]}
            />
          </div>
          <div>
            <span className={LABEL} id="rc-topn">
              {t('reasonCodes.topN')}
            </span>
            <Select
              aria-labelledby="rc-topn"
              disabled={locked}
              value={String(draft.topN)}
              onChange={(v) => set({ topN: Number(v) })}
              options={[1, 2, 3, 4, 5, 6].map((n) => ({ value: String(n), label: String(n) }))}
            />
          </div>
          <div>
            <span className={LABEL} id="rc-method">
              {t('reasonCodes.method')}
              <HelpTip id="deploy.reasonMethod" />
            </span>
            <Select
              aria-labelledby="rc-method"
              disabled={locked}
              value={draft.method}
              onChange={(v) => set({ method: v as Method })}
              options={(['shapley', 'occlusion', 'points_below_max'] as Method[]).map((m) => ({
                value: m,
                label: t(`reasonCodes.methods.${m}`),
              }))}
            />
          </div>
          <div>
            <span className={LABEL} id="rc-baseline">
              {t('reasonCodes.baseline')}
              <HelpTip id="deploy.reasonBaseline" />
            </span>
            <Select
              aria-labelledby="rc-baseline"
              disabled={locked}
              value={draft.baseline}
              onChange={(v) => set({ baseline: v as Baseline })}
              options={[
                { value: 'approved', label: t('reasonCodes.baselineApproved') },
                { value: 'all', label: t('reasonCodes.baselineAll') },
              ]}
            />
          </div>
          <div>
            <span className={LABEL} id="rc-lang">
              {t('reasonCodes.language')}
            </span>
            <Select
              aria-labelledby="rc-lang"
              disabled={locked}
              value={draft.language}
              onChange={(v) => set({ language: v as Lang })}
              options={[
                { value: 'en', label: 'English' },
                { value: 'es', label: 'Español' },
              ]}
            />
          </div>
        </div>

        <section aria-label={t('reasonCodes.tableTitle')} className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t('reasonCodes.tableTitle')}</h3>
            <HelpTip id="deploy.reasonTable" />
            <span className="grow" />
            <Button
              icon={Wand2}
              disabled={locked || suggest.isPending}
              onClick={() => suggest.mutate()}
              title={t('reasonCodes.suggestHint')}
            >
              {t('reasonCodes.suggest')}
            </Button>
            <Button
              icon={Plus}
              disabled={locked}
              onClick={() => set({ entries: [...draft.entries, blankEntry(draft.entries)] })}
            >
              {t('reasonCodes.add')}
            </Button>
          </div>
          {draft.entries.some((e) => e.generic) ? (
            <Notice tone="info">{t('reasonCodes.warn.generic_text')}</Notice>
          ) : null}
          {server.warnings
            .filter((w) => w.kind !== 'generic_text')
            .map((w) => (
              <Notice key={w.kind} tone={w.kind === 'forbidden_used' || w.kind === 'protected_looking_allowed' ? 'danger' : 'warn'}>
                {t(`reasonCodes.warn.${w.kind}`, { features: w.features.join(', '), codes: w.codes.join(', ') })}
              </Notice>
            ))}
          <ul className="space-y-2">
            {draft.entries.map((e, i) => (
              <li
                key={i}
                className={`grid grid-cols-1 gap-2 rounded-lg border p-2.5 sm:grid-cols-[5rem_minmax(0,1fr)_minmax(0,1.3fr)_minmax(0,1.3fr)_auto] ${
                  e.allowed ? 'border-ink-200 dark:border-ink-700' : 'border-danger-200 bg-danger-50/40 dark:border-danger-500/40 dark:bg-danger-500/5'
                }`}
              >
                <div>
                  <div className="flex items-center gap-1">
                    <label className={LABEL} htmlFor={`rc-code-${i}`}>
                    {t('reasonCodes.colCode')}
                  </label>
                    <HelpTip id="deploy.reasonCode" />
                  </div>
                  <input
                    id={`rc-code-${i}`}
                    className={INPUT}
                    disabled={locked}
                    maxLength={16}
                    value={e.code}
                    onChange={(ev) => set({ entries: patch(draft.entries, i, { code: ev.target.value }) })}
                  />
                </div>
                <div>
                  <div className="flex items-center gap-1">
                    <label className={LABEL} htmlFor={`rc-feat-${i}`}>
                    {t('reasonCodes.colInputs')}
                  </label>
                    <HelpTip id="deploy.rcInputs" />
                  </div>
                  <input
                    id={`rc-feat-${i}`}
                    className={INPUT}
                    disabled={locked}
                    list="rc-features"
                    value={e.features.join(', ')}
                    onChange={(ev) => set({ entries: patch(draft.entries, i, { features: parseFeatures(ev.target.value) }) })}
                  />
                </div>
                <div>
                  <div className="flex items-center gap-1">
                    <label className={LABEL} htmlFor={`rc-en-${i}`}>
                    {t('reasonCodes.colEn')}
                  </label>
                    <HelpTip id="deploy.rcText" />
                  </div>
                  <input
                    id={`rc-en-${i}`}
                    className={INPUT}
                    disabled={locked || !e.allowed}
                    maxLength={200}
                    value={e.text.en}
                    onChange={(ev) => set({ entries: patch(draft.entries, i, { text: { ...e.text, en: ev.target.value } }) })}
                  />
                </div>
                <div>
                  <div className="flex items-center gap-1">
                    <label className={LABEL} htmlFor={`rc-es-${i}`}>
                    {t('reasonCodes.colEs')}
                  </label>
                    <HelpTip id="deploy.rcText" />
                  </div>
                  <input
                    id={`rc-es-${i}`}
                    className={INPUT}
                    disabled={locked || !e.allowed}
                    maxLength={200}
                    value={e.text.es}
                    onChange={(ev) => set({ entries: patch(draft.entries, i, { text: { ...e.text, es: ev.target.value } }) })}
                  />
                </div>
                <div className="flex items-end gap-3 sm:pb-1.5">
                  <span className="inline-flex items-center gap-1"><label className="flex items-center gap-1.5 text-[12px]">
                    <Checkbox
                      checked={e.allowed}
                      disabled={locked}
                      aria-label={t('reasonCodes.allowedFor', { code: e.code })}
                      onChange={(v) => set({ entries: patch(draft.entries, i, { allowed: v }) })}
                    />
                    {t('reasonCodes.colAllowed')}</label><HelpTip id="deploy.reasonNotAllowed" /></span>
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    disabled={locked}
                    aria-label={t('reasonCodes.remove', { code: e.code })}
                    onClick={() => set({ entries: draft.entries.filter((_, k) => k !== i) })}
                  />
                </div>
              </li>
            ))}
          </ul>
          <datalist id="rc-features">
            {server.features.map((f) => (
              <option key={f} value={f} />
            ))}
          </datalist>
          {free.length ? (
            <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('reasonCodes.free', { features: free.join(', ') })}</p>
          ) : null}
        </section>

        {problemText ? <Notice tone="danger">{problemText}</Notice> : null}
        {save.isError ? (
          <p role="alert" className="text-danger-600 dark:text-danger-400">
            {errorMessage(save.error)}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            disabled={locked || !dirty || !!problem || save.isPending}
            onClick={() => save.mutate(draft)}
          >
            {save.isPending ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
            {t('reasonCodes.save')}
          </Button>
          <Button disabled={noRule || !!problem || run.isPending} onClick={() => run.mutate(draft)}>
            {run.isPending ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
            {t('reasonCodes.preview')}
          </Button>
          <Button disabled={locked || noRule || !server.saved || dirty || check.isPending} onClick={() => check.mutate()}>
            {check.isPending ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
            {t('reasonCodes.check')}
          </Button>
          <HelpTip id="deploy.reasonStability" />
          {dirty ? <span className="text-[12px] text-ink-500 dark:text-ink-400">{t('reasonCodes.unsaved')}</span> : null}
        </div>

        {run.isError ? (
          <p role="alert" className="text-danger-600 dark:text-danger-400">
            {errorMessage(run.error)}
          </p>
        ) : null}
        {preview ? (
          <PreviewTable preview={preview} canNotice={server.saved && !dirty} onNotice={setNoticeFor} />
        ) : null}

        {check.isError ? (
          <p role="alert" className="text-danger-600 dark:text-danger-400">
            {errorMessage(check.error)}
          </p>
        ) : null}
        {server.last_check ? <CheckResult report={server.last_check} at={server.last_check_at} /> : null}
      </div>
      {noticeFor ? (
        <NoticeDialog deploymentId={deploymentId} row={noticeFor} language={draft.language} onClose={() => setNoticeFor(null)} />
      ) : null}
    </Card>
  );
}

function PreviewTable({
  preview,
  canNotice,
  onNotice,
}: {
  preview: Preview;
  canNotice: boolean;
  onNotice: (row: PreviewRow) => void;
}) {
  const { t } = useTranslation('deploy');
  return (
    <section aria-label={t('reasonCodes.previewTitle')} className="space-y-2">
      <h3 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t('reasonCodes.previewTitle')}</h3>
      <p className="text-[12px] text-ink-500 dark:text-ink-400">
        {t('reasonCodes.baselineNote', {
          rows: formatInteger(preview.baseline.rows),
          which: t(preview.baseline.baseline === 'approved' ? 'reasonCodes.baselineApproved' : 'reasonCodes.baselineAll'),
        })}
        {preview.baseline.fallback_to_all ? ` ${t('reasonCodes.baselineFallback')}` : ''}
      </p>
      <ul className="space-y-2">
        {preview.rows.map((r) => (
          <li key={r.index} className="rounded-lg border border-ink-200 p-2.5 dark:border-ink-700">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${r.adverse ? 'bg-danger-50 text-danger-700 dark:bg-danger-500/15 dark:text-danger-400' : 'bg-success-50 text-success-700 dark:bg-success-500/15 dark:text-success-400'}`}>
                {r.adverse ? t('reasonCodes.adverseRow') : t('reasonCodes.okRow')}
              </span>
              <span className="text-[12px] text-ink-500 dark:text-ink-400">
                {t('reasonCodes.score', { score: formatNumber(r.score, { maximumFractionDigits: 3 }) })}
              </span>
              <span className="min-w-0 truncate text-[12px] text-ink-500 dark:text-ink-400">
                {Object.entries(r.values)
                  .slice(0, 6)
                  .map(([k, v]) => `${k}=${String(v)}`)
                  .join('  ')}
              </span>
              {r.adverse ? (
                <Button
                  className="ml-auto"
                  icon={FileText}
                  disabled={!canNotice || r.reasons.length === 0}
                  title={canNotice ? undefined : t('reasonCodes.saveFirst')}
                  onClick={() => onNotice(r)}
                >
                  {t('reasonCodes.notice')}
                </Button>
              ) : null}
            </div>
            {r.adverse ? (
              <>
                {r.reasons.length ? (
                  <ol className="mt-2 space-y-1">
                    {r.reasons.map((x) => (
                      <li key={x.code}>
                        <b className="tabular-nums">{x.code}</b> {x.text}{' '}
                        <span className="text-[11px] text-ink-500">({formatNumber(x.impact, { maximumFractionDigits: 3 })})</span>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="mt-2 text-[12px] text-warn-700 dark:text-warn-500">{t('reasonCodes.noReasons')}</p>
                )}
                {r.top_inputs.some((x) => x.excluded) ? (
                  <ul className="mt-2 flex flex-wrap gap-1.5">
                    {r.top_inputs
                      .filter((x) => x.excluded)
                      .map((x) => (
                        <li key={x.feature} className="rounded-md bg-ink-100 px-2 py-0.5 text-[11px] text-ink-700 dark:bg-ink-800 dark:text-ink-200">
                          {t(`reasonCodes.left.${x.excluded!}`, { feature: x.feature })}
                        </li>
                      ))}
                  </ul>
                ) : null}
              </>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

function CheckResult({ report, at }: { report: CheckReport; at: string | null }) {
  const { t } = useTranslation('deploy');
  return (
    <section aria-label={t('reasonCodes.checkTitle')} className="space-y-2">
      <h3 className="flex items-center gap-1 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
        {t('reasonCodes.checkTitle')}
        {at ? <span className="text-[11px] font-normal text-ink-500">{formatDateTime(at)}</span> : null}
      </h3>
      <p className="text-[12px] text-ink-600 dark:text-ink-300">
        {t('reasonCodes.checkSummary', {
          denials: formatInteger(report.denials),
          rows: formatInteger(report.holdout_rows),
          rate: formatPercent(report.denial_rate, 0),
        })}
      </p>
      {report.warnings.length === 0 ? (
        <p className="text-[12px] text-success-700 dark:text-success-400">{t('reasonCodes.checkClean')}</p>
      ) : (
        report.warnings.map((w, i) => (
          <Notice key={i} tone="warn">
            {t(`reasonCodes.checkWarn.${w.kind}`, {
              code: w.code ?? '',
              feature: w.feature ?? '',
              value: formatPercent(w.value ?? 0, 0),
              limit: formatPercent(w.limit ?? 0, 0),
            })}
          </Notice>
        ))
      )}
      <ul className="space-y-1">
        {report.codes.map((c) => (
          <li key={c.code} className="flex items-center gap-2 text-[12px]">
            <b className="w-12 shrink-0 tabular-nums">{c.code}</b>
            <span
              className="h-2 rounded-full bg-accent-500"
              style={{ width: `${Math.max(2, Math.round(c.share * 100))}%`, maxWidth: '40%' }}
              aria-hidden
            />
            <span className="tabular-nums">{formatPercent(c.share, 0)}</span>
            <span className="min-w-0 truncate text-ink-500">{c.text}</span>
          </li>
        ))}
      </ul>
      {report.stability && report.stability.pairs > 0 ? (
        <p className="text-[12px] text-ink-600 dark:text-ink-300">
          {t('reasonCodes.stabilityLine', {
            pairs: formatInteger(report.stability.pairs),
            same: formatPercent(report.stability.top1_agreement ?? 0, 0),
          })}
        </p>
      ) : null}
    </section>
  );
}

function NoticeDialog({
  deploymentId,
  row,
  language,
  onClose,
}: {
  deploymentId: string;
  row: PreviewRow;
  language: Lang;
  onClose: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [f, setF] = useState({
    language,
    kind: 'denial' as 'denial' | 'hold',
    organization: '',
    applicant_name: '',
    reference: '',
    contact: '',
    footer_text: '',
  });
  const make = useMutation({
    mutationFn: () =>
      reasonCodesApi.notice(deploymentId, {
        ...f,
        codes: row.reasons.map((r) => r.code),
        decision_date: new Date().toISOString().slice(0, 10),
      }),
    onSuccess: (html) => {
      printHtml(html);
      onClose();
    },
  });
  const field = (name: 'organization' | 'applicant_name' | 'reference' | 'contact' | 'footer_text', label: string, multi = false) => (
    <div>
      <label className={LABEL} htmlFor={`rcn-${name}`}>
        {label}
      </label>
      {multi ? (
        <textarea id={`rcn-${name}`} className={INPUT} rows={3} maxLength={1200} value={f[name]} onChange={(e) => setF({ ...f, [name]: e.target.value })} />
      ) : (
        <input id={`rcn-${name}`} className={INPUT} maxLength={300} value={f[name]} onChange={(e) => setF({ ...f, [name]: e.target.value })} />
      )}
    </div>
  );
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('reasonCodes.noticeTitle')}
      description={t('reasonCodes.noticePrivacy')}
      footer={
        <>
          <Button onClick={onClose}>{t('reasonCodes.cancel')}</Button>
          <Button variant="primary" disabled={make.isPending} onClick={() => make.mutate()}>
            {t('reasonCodes.noticePrint')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <span className={LABEL} id="rcn-lang">
              {t('reasonCodes.noticeLanguage')}
            </span>
            <Select
              aria-labelledby="rcn-lang"
              value={f.language}
              onChange={(v) => setF({ ...f, language: v as Lang })}
              options={[
                { value: 'en', label: 'English' },
                { value: 'es', label: 'Español' },
              ]}
            />
          </div>
          <div>
            <span className={LABEL} id="rcn-kind">
              {t('reasonCodes.noticeKind')}
            </span>
            <Select
              aria-labelledby="rcn-kind"
              value={f.kind}
              onChange={(v) => setF({ ...f, kind: v as 'denial' | 'hold' })}
              options={[
                { value: 'denial', label: t('reasonCodes.kindDenial') },
                { value: 'hold', label: t('reasonCodes.kindHold') },
              ]}
            />
          </div>
        </div>
        {field('organization', t('reasonCodes.noticeOrg'))}
        {field('applicant_name', t('reasonCodes.noticeName'))}
        {field('reference', t('reasonCodes.noticeRef'))}
        {field('contact', t('reasonCodes.noticeContact'))}
        {field('footer_text', t('reasonCodes.noticeFooter'), true)}
        {make.isError ? (
          <p role="alert" className="text-danger-600 dark:text-danger-400">
            {errorMessage(make.error)}
          </p>
        ) : null}
      </div>
    </Dialog>
  );
}
