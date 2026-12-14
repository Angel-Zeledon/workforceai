/** Accept, decline and deliver dialogs of a request. */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, deploymentsApi, projectsApi, queriesApi, registryApi } from '@/api/endpoints';
import { pivotApi } from '@/api/pivot';
import {
  DELIVERABLE_KINDS,
  requestsApi,
  type AcceptResult,
  type DataRequest,
  type DeliverableKind,
  type LinkInput,
  type TriageUser,
} from '@/api/requests';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { HelpLabel } from '@/components/workspace/HelpLabel';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export function AcceptDialog({
  wsId,
  request,
  team,
  meId,
  onClose,
  onDone,
}: {
  wsId: string;
  request: DataRequest;
  team: TriageUser[];
  meId: string | null;
  onClose: () => void;
  onDone: (r: AcceptResult) => void;
}) {
  const { t } = useTranslation('requests');
  const canData = request.context.kind === 'query' || request.context.kind === 'pivot';
  const [assignee, setAssignee] = useState(request.assignee?.id ?? meId ?? '');
  const [project, setProject] = useState(true);
  const [projectName, setProjectName] = useState('');
  const [materialize, setMaterialize] = useState(canData);
  const [brief, setBrief] = useState('');
  const [error, setError] = useState<string | null>(null);
  const accept = useMutation({
    mutationFn: () =>
      requestsApi.accept(wsId, request.id, {
        assignee_id: assignee || null,
        create_project: project,
        materialize: materialize && canData,
        project_name: projectName.trim() || null,
        brief: brief.trim() || null,
      }),
    onSuccess: onDone,
    onError: (e) => setError(errorMessage(e)),
  });
  const options = team.map((u) => ({ value: u.id, label: u.name }));
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('accept.title')}
      description={t('accept.body')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.back')}</Button>
          <Button variant="primary" disabled={accept.isPending} onClick={() => accept.mutate()}>
            {accept.isPending ? t('accept.working') : t('actions.accept')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div>
          <HelpLabel htmlFor="ac-assignee" help="data.requestAssignee">{t('accept.assignee')}</HelpLabel>
          <Select id="ac-assignee" options={options} value={assignee} onChange={setAssignee} />
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={project} onChange={(e) => setProject(e.target.checked)} />
          {t('accept.project')}
        </label>
        {project ? (
          <div>
            <HelpLabel htmlFor="ac-project" help="data.requestProject">{t('accept.projectName')}</HelpLabel>
            <input id="ac-project" className={INPUT} value={projectName} maxLength={128} onChange={(e) => setProjectName(e.target.value)} />
          </div>
        ) : null}
        <div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={materialize && canData} disabled={!canData} onChange={(e) => setMaterialize(e.target.checked)} />
            {t('accept.materialize')}
          </label>
          {!canData ? <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">{t('accept.materializeNone')}</p> : null}
        </div>
        <div>
          <HelpLabel htmlFor="ac-brief" help="data.requestBrief">{t('accept.brief')}</HelpLabel>
          <textarea id="ac-brief" className={INPUT} rows={4} value={brief} maxLength={8000}
            placeholder={t('accept.briefPlaceholder')} onChange={(e) => setBrief(e.target.value)} />
        </div>
        {error ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p> : null}
      </div>
    </Dialog>
  );
}

export function DeclineDialog({
  wsId,
  request,
  onClose,
  onDone,
}: {
  wsId: string;
  request: DataRequest;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('requests');
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const decline = useMutation({
    mutationFn: () => requestsApi.decline(wsId, request.id, reason.trim()),
    onSuccess: onDone,
    onError: (e) => setError(errorMessage(e)),
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('decline.title')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.back')}</Button>
          <Button variant="primary" disabled={!reason.trim() || decline.isPending} onClick={() => decline.mutate()}>
            {t('decline.confirm')}
          </Button>
        </>
      }
    >
      <div className="space-y-2">
        <HelpLabel htmlFor="dc-reason" help="data.requestDecline">{t('decline.reason')}</HelpLabel>
        <textarea id="dc-reason" className={INPUT} rows={4} value={reason} maxLength={500}
          placeholder={t('decline.placeholder')} onChange={(e) => setReason(e.target.value)} />
        {error ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p> : null}
      </div>
    </Dialog>
  );
}

/** Items of each kind the team can pick; kinds without a list take an id. */
function useItems(wsId: string, kind: DeliverableKind) {
  return useQuery({
    queryKey: ['request-items', wsId, kind],
    retry: false,
    queryFn: async (): Promise<{ id: string; name: string }[]> => {
      switch (kind) {
        case 'registered_model':
          return (await registryApi.list(wsId)).map((m) => ({ id: m.id, name: m.name }));
        case 'deployment':
          return (await deploymentsApi.list(wsId)).map((d) => ({ id: d.id, name: d.endpoint_slug }));
        case 'project':
          return (await projectsApi.list(wsId)).map((p) => ({ id: p.id, name: p.name }));
        case 'data_source':
          return (await dataSourcesApi.list(wsId)).map((d) => ({ id: d.id, name: d.name }));
        case 'query':
          return (await queriesApi.saved.list(wsId)).items.map((q) => ({ id: q.id, name: q.name }));
        case 'pivot':
          return (await pivotApi.list(wsId)).map((p) => ({ id: p.id, name: p.name }));
        default:
          return [];
      }
    },
  });
}

export function LinkPicker({
  wsId,
  onAdd,
  disabled,
  idPrefix = 'lk',
}: {
  wsId: string;
  onAdd: (l: LinkInput) => void;
  disabled?: boolean;
  /** Ids of the two selects; the page and the deliver dialog can be open together. */
  idPrefix?: string;
}) {
  const { t } = useTranslation('requests');
  const [kind, setKind] = useState<DeliverableKind>('registered_model');
  const [itemId, setItemId] = useState('');
  const items = useItems(wsId, kind);
  const listed = (items.data ?? []).length > 0 || ['registered_model', 'deployment', 'project', 'data_source', 'query', 'pivot'].includes(kind);
  const kindOptions = DELIVERABLE_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }));
  const itemOptions = [{ value: '', label: '' }, ...(items.data ?? []).map((i) => ({ value: i.id, label: i.name }))];
  return (
    <div className="grid gap-2 sm:grid-cols-[1fr_1.4fr_auto] sm:items-end">
      <div>
        <HelpLabel htmlFor={`${idPrefix}-kind`} help="data.requestDeliverables">{t('deliver.kind')}</HelpLabel>
        <Select id={`${idPrefix}-kind`} options={kindOptions} value={kind} onChange={(v) => { setKind(v as DeliverableKind); setItemId(''); }} />
      </div>
      <div>
        <label className="field" htmlFor={`${idPrefix}-item`}>{t('deliver.item')}</label>
        {listed ? (
          <Select id={`${idPrefix}-item`} options={itemOptions} value={itemId} onChange={setItemId} />
        ) : (
          <input id={`${idPrefix}-item`} className={INPUT} value={itemId} maxLength={64} onChange={(e) => setItemId(e.target.value.trim())} />
        )}
      </div>
      <Button
        disabled={!itemId || disabled}
        onClick={() => {
          onAdd({ kind, id: itemId });
          setItemId('');
        }}
      >
        {t('deliver.add')}
      </Button>
    </div>
  );
}

export function DeliverDialog({
  wsId,
  request,
  onClose,
  onDone,
}: {
  wsId: string;
  request: DataRequest;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('requests');
  const [links, setLinks] = useState<LinkInput[]>([]);
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const deliver = useMutation({
    mutationFn: () => requestsApi.deliver(wsId, request.id, { links, note: note.trim() || null }),
    onSuccess: onDone,
    onError: (e) => setError(errorMessage(e)),
  });
  const have = request.deliverables.length + links.length > 0 || note.trim().length > 0;
  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={t('deliver.title')}
      description={t('deliver.body')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.back')}</Button>
          <Button variant="primary" disabled={!have || deliver.isPending} onClick={() => deliver.mutate()}>
            {t('deliver.confirm')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <LinkPicker idPrefix="dl" wsId={wsId} onAdd={(l) => setLinks((cur) => (cur.some((c) => c.kind === l.kind && c.id === l.id) ? cur : [...cur, l]))} />
        {links.length ? (
          <ul className="flex flex-wrap gap-2 text-xs">
            {links.map((l) => (
              <li key={`${l.kind}:${l.id}`} className="pill-accent">
                {t(`kinds.${l.kind}`)} {l.id.slice(0, 8)}
                <button type="button" className="ml-1" aria-label={t('actions.unlink')}
                  onClick={() => setLinks((cur) => cur.filter((c) => c !== l))}>
                  <X className="h-3 w-3" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <div>
          <HelpLabel htmlFor="dl-note" help="data.requestDeliverables">{t('deliver.note')}</HelpLabel>
          <textarea id="dl-note" className={INPUT} rows={3} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
        </div>
        {!have ? <p className="text-xs text-ink-500 dark:text-ink-400">{t('deliver.needs')}</p> : null}
        {error ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p> : null}
      </div>
    </Dialog>
  );
}
