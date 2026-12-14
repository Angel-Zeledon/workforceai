/** What can be done with a finished run: track it, add it to a report, download it, copy code, sweep it. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BookPlus, Download, GitBranch, Save } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { projectsApi } from '@/api/endpoints';
import { scienceApi, type ScienceRun } from '@/api/science';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { CopyButton } from './CopyButton';
import { curlSnippet, downloadBlob, sdkSnippet } from './snippets';
import { INPUT } from './styles';

const NEW = '__new__';

export function RunActions({ wsId, run, canWrite, onSweep }: { wsId: string; run: ScienceRun; canWrite: boolean; onSweep: () => void }) {
  const { t } = useTranslation('science');
  const qc = useQueryClient();
  const [panel, setPanel] = useState<'track' | 'report' | null>(null);
  const [project, setProject] = useState('');
  const [reportId, setReportId] = useState('');
  const [reportName, setReportName] = useState('');
  const [tracked, setTracked] = useState<{ id: string; project: string } | null>(null);
  const [added, setAdded] = useState<string | null>(null);

  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId), enabled: panel === 'track' });
  const reports = useQuery({ queryKey: ['science-reports', wsId], queryFn: () => scienceApi.reports(wsId), enabled: panel === 'report' });

  const track = useMutation({
    mutationFn: () => scienceApi.trackRun(wsId, run.id, { project_id: project }),
    onSuccess: (r) => {
      setTracked({ id: r.tracking_run_id, project: r.project_id });
      void qc.invalidateQueries({ queryKey: ['science-runs', wsId] });
    },
  });
  const addToReport = useMutation({
    mutationFn: async () => {
      const block = { type: 'run' as const, run_id: run.id };
      if (reportId === NEW) return scienceApi.createReport(wsId, { name: reportName.trim(), blocks: [block] });
      const r = await scienceApi.getReport(wsId, reportId);
      return scienceApi.updateReport(wsId, reportId, { blocks: [...r.blocks, block] });
    },
    onSuccess: (r) => {
      setAdded(r.name);
      void qc.invalidateQueries({ queryKey: ['science-reports', wsId] });
      void qc.invalidateQueries({ queryKey: ['science-limits', wsId] });
    },
  });

  const origin = window.location.origin;
  const name = `${run.tool.replace(/\./g, '-')}-${run.id.slice(0, 8)}.json`;

  return (
    <div className="space-y-3" data-testid="run-actions">
      <div className="flex flex-wrap items-center gap-2">
        {canWrite ? (
          <>
            <Button icon={Save} onClick={() => setPanel(panel === 'track' ? null : 'track')} aria-expanded={panel === 'track'}>
              {t('actions.track')}
            </Button>
            <Button icon={BookPlus} onClick={() => setPanel(panel === 'report' ? null : 'report')} aria-expanded={panel === 'report'}>
              {t('actions.addToReport')}
            </Button>
            <Button icon={GitBranch} onClick={onSweep}>
              {t('actions.sweep')}
            </Button>
          </>
        ) : null}
        <Button icon={Download} onClick={() => downloadBlob(new Blob([JSON.stringify(run, null, 2)], { type: 'application/json' }), name)}>
          {t('actions.downloadJson')}
        </Button>
        <CopyButton text={() => curlSnippet(origin, wsId, run.tool, run.params)} label={t('actions.copyCurl')} />
        <CopyButton text={() => sdkSnippet(origin, run.tool, run.params)} label={t('actions.copySdk')} />
        <HelpTip id="science.saveTracking" />
      </div>
      <p className="text-xs text-ink-500 dark:text-ink-400">{t('actions.autoSaved')}</p>

      {panel === 'track' ? (
        <div className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800">
          <label className="text-[13px] font-semibold" htmlFor="sci-track-project">
            {t('actions.project')}
          </label>
          <Select
            id="sci-track-project"
            value={project}
            onChange={setProject}
            options={[{ value: '', label: t('actions.pickProject') }, ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))]}
          />
          {projects.data && projects.data.length === 0 ? <p className="text-xs text-ink-500 dark:text-ink-400">{t('actions.noProjects')}</p> : null}
          <Button variant="primary" disabled={!project || track.isPending} onClick={() => track.mutate()}>
            {t('actions.trackNow')}
          </Button>
          {track.isError ? (
            <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
              {errorMessage(track.error)}
            </p>
          ) : null}
          {tracked ? (
            <p className="text-sm" role="status">
              {t('actions.tracked')}{' '}
              <Link className="text-accent-600 underline dark:text-accent-400" to={`/workspaces/${wsId}/projects/${tracked.project}/tracking?run=${tracked.id}`}>
                {t('actions.openTracking')}
              </Link>
            </p>
          ) : null}
        </div>
      ) : null}

      {panel === 'report' ? (
        <div className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800">
          <label className="text-[13px] font-semibold" htmlFor="sci-add-report">
            {t('actions.report')}
          </label>
          <Select
            id="sci-add-report"
            value={reportId}
            onChange={setReportId}
            options={[{ value: '', label: t('actions.pickReport') }, ...(reports.data?.items ?? []).map((r) => ({ value: r.id, label: r.name })), { value: NEW, label: t('actions.newReport') }]}
          />
          {reportId === NEW ? (
            <input aria-label={t('actions.newReportName')} className={INPUT} value={reportName} onChange={(e) => setReportName(e.target.value)} placeholder={t('actions.newReportName')} />
          ) : null}
          <Button variant="primary" disabled={!reportId || (reportId === NEW && !reportName.trim()) || addToReport.isPending} onClick={() => addToReport.mutate()}>
            {t('actions.addNow')}
          </Button>
          {addToReport.isError ? (
            <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
              {errorMessage(addToReport.error)}
            </p>
          ) : null}
          {added ? (
            <p className="text-sm" role="status">
              {t('actions.added', { name: added })}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
