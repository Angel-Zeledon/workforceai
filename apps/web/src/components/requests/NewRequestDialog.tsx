/**
 * The "Ask data science" form, shared by the Requests page and the buttons on the analyst pages.
 * The context (what the person was looking at) travels with the request.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import {
  REQUEST_PRIORITIES,
  requestsApi,
  type DataRequest,
  type RequestContextKind,
  type RequestPriority,
} from '@/api/requests';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { buttonClass } from '@/components/ui/buttonStyles';
import { Select } from '@/components/ui/Select';
import { HelpLabel } from '@/components/workspace/HelpLabel';

export interface RequestContext {
  kind: RequestContextKind;
  id?: string | null;
  name?: string | null;
  /** Extra facts kept with a `question` context (the question text, a dataset id). */
  extra?: Record<string, unknown> | null;
}

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export function NewRequestDialog({
  wsId,
  open,
  onClose,
  context,
  defaultTitle = '',
  defaultQuestion = '',
  onCreated,
}: {
  wsId: string;
  open: boolean;
  onClose: () => void;
  context?: RequestContext;
  defaultTitle?: string;
  defaultQuestion?: string;
  onCreated?: (r: DataRequest) => void;
}) {
  const { t } = useTranslation('requests');
  const qc = useQueryClient();
  const [title, setTitle] = useState(defaultTitle);
  const [question, setQuestion] = useState(defaultQuestion);
  const [metric, setMetric] = useState('');
  const [priority, setPriority] = useState<RequestPriority>('normal');
  const [due, setDue] = useState('');
  const [assignee, setAssignee] = useState('');
  const [sent, setSent] = useState<DataRequest | null>(null);
  const [error, setError] = useState<string | null>(null);

  const team = useQuery({
    queryKey: ['request-triage-users', wsId],
    queryFn: () => requestsApi.triageUsers(wsId),
    enabled: open && !!wsId,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () =>
      requestsApi.create(wsId, {
        title: title.trim(),
        question: question.trim(),
        target_metric: metric.trim() || null,
        priority,
        due_date: due || null,
        assignee_id: assignee || null,
        context_kind: context?.kind ?? 'none',
        context_id: context?.id ?? null,
        context_name: context?.name ?? null,
        context: context?.extra ?? null,
      }),
    onSuccess: (r) => {
      setSent(r);
      setError(null);
      void qc.invalidateQueries({ queryKey: ['requests', wsId] });
      onCreated?.(r);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const close = () => {
    setSent(null);
    setError(null);
    onClose();
  };
  const priorityOptions = REQUEST_PRIORITIES.map((p) => ({ value: p, label: t(`priority.${p}`) }));
  const assigneeOptions = [
    { value: '', label: t('form.anyone') },
    ...(team.data ?? []).map((u) => ({ value: u.id, label: u.name })),
  ];
  const ready = title.trim().length > 0 && question.trim().length > 0;

  return (
    <Dialog
      open={open}
      onClose={close}
      title={t('form.dialogTitle')}
      description={sent ? undefined : t('form.dialogHint')}
      footer={
        sent ? (
          <>
            <Button onClick={close}>{t('detail.close')}</Button>
            <Link
              className={buttonClass('primary')}
              to={`/workspaces/${wsId}/requests?request=${sent.id}`}
              onClick={close}
            >
              {t('form.open')}
            </Link>
          </>
        ) : (
          <>
            <Button onClick={close}>{t('form.cancel')}</Button>
            <Button variant="primary" disabled={!ready || create.isPending} onClick={() => create.mutate()}>
              {create.isPending ? t('form.sending') : t('form.submit')}
            </Button>
          </>
        )
      }
    >
      {sent ? (
        <p role="status" className="text-sm text-ink-800 dark:text-ink-100">
          {t('form.sent', { n: sent.number })}
        </p>
      ) : (
        <div className="space-y-3">
          {context && context.kind !== 'none' ? (
            <p className="rounded-lg bg-ink-50 px-3 py-2 text-xs text-ink-600 dark:bg-ink-800 dark:text-ink-300">
              <span className="font-semibold">{t('context.label')}:</span> {t(`context.${context.kind}`)}
              {context.name ? ` - ${context.name}` : ''}
            </p>
          ) : null}
          <div>
            <HelpLabel htmlFor="rq-title" help="data.requestTitle">{t('form.title')}</HelpLabel>
            <input id="rq-title" className={INPUT} value={title} maxLength={160} placeholder={t('form.titlePlaceholder')}
              onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div>
            <HelpLabel htmlFor="rq-question" help="data.requestQuestion">{t('form.question')}</HelpLabel>
            <textarea id="rq-question" className={INPUT} rows={4} value={question} maxLength={8000}
              placeholder={t('form.questionPlaceholder')} onChange={(e) => setQuestion(e.target.value)} />
          </div>
          <div>
            <HelpLabel htmlFor="rq-metric" help="data.requestMetric">{t('form.metric')}</HelpLabel>
            <input id="rq-metric" className={INPUT} value={metric} maxLength={200} placeholder={t('form.metricPlaceholder')}
              onChange={(e) => setMetric(e.target.value)} />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <HelpLabel htmlFor="rq-priority" help="data.requestPriority">{t('form.priority')}</HelpLabel>
              <Select id="rq-priority" options={priorityOptions} value={priority} onChange={(v) => setPriority(v as RequestPriority)} />
            </div>
            <div>
              <HelpLabel htmlFor="rq-due" help="data.requestDue">{t('form.due')}</HelpLabel>
              <input id="rq-due" type="date" className={INPUT} value={due} onChange={(e) => setDue(e.target.value)} />
            </div>
          </div>
          <div>
            <HelpLabel htmlFor="rq-assignee" help="data.requestAssignee">{t('form.assignee')}</HelpLabel>
            <Select id="rq-assignee" options={assigneeOptions} value={assignee} onChange={setAssignee} />
          </div>
          {error ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p> : null}
        </div>
      )}
    </Dialog>
  );
}
