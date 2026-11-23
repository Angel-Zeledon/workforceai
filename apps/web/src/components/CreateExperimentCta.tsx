/**
 * "Create experiment with this dataset" — the next step after looking at a
 * data source. Experiments live in a project, so the link goes to the new
 * experiment form of the workspace's project (with a picker when there are
 * several) with the data source preselected via `?dataSource=`.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { FlaskConical } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { projectsApi } from '@/api/endpoints';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

export function CreateExperimentCta({
  wsId,
  dataSourceId,
  className = '',
}: {
  wsId: string;
  dataSourceId: string;
  className?: string;
}) {
  const { t } = useTranslation('data');
  const { canWrite } = useWorkspaceAccess(wsId);
  const [picked, setPicked] = useState('');
  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: !!wsId && canWrite,
  });
  if (!canWrite || !projects.data) return null;

  const list = projects.data;
  const base = `/workspaces/${wsId}`;
  if (list.length === 0) {
    return (
      <Link to={base} className={`btn-secondary ${className}`}>
        <FlaskConical className="h-4 w-4" aria-hidden />
        {t('nextStep.createProjectFirst')}
      </Link>
    );
  }
  const projectId = list.some((p) => p.id === picked) ? picked : list[0].id;
  return (
    <div className={`flex flex-wrap items-center gap-2 ${className}`}>
      {list.length > 1 && (
        <select
          aria-label={t('nextStep.projectAria')}
          className="input w-auto max-w-[12rem] text-sm"
          value={projectId}
          onChange={(e) => setPicked(e.target.value)}
        >
          {list.map((p) => (
            <option key={p.id} value={p.id} data-i18n-ignore>
              {p.name}
            </option>
          ))}
        </select>
      )}
      <Link
        to={`${base}/projects/${projectId}/experiments/new?dataSource=${encodeURIComponent(dataSourceId)}`}
        className="btn-primary"
      >
        <FlaskConical className="h-4 w-4" aria-hidden />
        {t('nextStep.createExperiment')}
      </Link>
    </div>
  );
}
