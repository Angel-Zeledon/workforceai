/**
 * Deploy a Pipeline behind a slug — invokable from the trial detail and
 * run detail pages so users don't have to bounce through the Pipelines /
 * Deployments tabs after promoting.
 *
 * Same shape as the inline form on PipelineDetail.tsx, lifted into a
 * dialog so it can be triggered from anywhere a Pipeline id is known.
 */

import { HelpTip } from '@/components/ui/HelpTip';
import { useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { deploymentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { SLUG_RE, nextFreeSlug, normalizeSlugInput, slugProblem } from '@/components/deploy/slug.helpers';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useRunLinks } from '@/nav/runLinks';
import { Dialog } from './Dialog';
import { AdvancedSection } from './ui/AdvancedSection';


export function DeployFromPipelineDialog({
  open,
  onClose,
  pipelineId,
  pipelineName,
  workspaceId,
}: {
  open: boolean;
  onClose: () => void;
  pipelineId: string;
  pipelineName?: string | null;
  /** The pipeline's workspace: only its admins may pick the public mode. */
  workspaceId?: string | null;
}) {
  const { t } = useTranslation('deploy');
  const { isAdmin } = useWorkspaceAccess(workspaceId);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const links = useRunLinks();
  const fieldId = useId();
  const slugId = `${fieldId}-slug`;
  const slugHintId = `${fieldId}-slug-hint`;
  const authId = `${fieldId}-auth`;
  const [slug, setSlug] = useState('');
  const [authMode, setAuthMode] = useState<'workspace' | 'api-key' | 'public'>(
    'workspace',
  );

  // The server proposes a free slug that names the model (name, algorithm,
  // recipe), so two recipes of one algorithm never start with the same one.
  const suggestion = useQuery({
    queryKey: ['pipelines', pipelineId, 'deploy-suggestion'],
    queryFn: () => deploymentsApi.suggestion(pipelineId),
    enabled: open,
    staleTime: 0,
    retry: false,
  });
  const suggested = suggestion.data?.endpoint_slug;
  const [touched, setTouched] = useState(false);

  // Until the suggestion arrives, the pipeline name is a usable default.
  useEffect(() => {
    if (!open) {
      setSlug('');
      setTouched(false);
      setAuthMode('workspace');
      return;
    }
    if (pipelineName && !slug) {
      const seeded = pipelineName
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, 60);
      if (SLUG_RE.test(seeded)) setSlug(seeded);
    }
    // intentionally only on open transition
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // The suggestion replaces that default, never something the user typed.
  useEffect(() => {
    if (open && !touched && suggested && SLUG_RE.test(suggested)) setSlug(suggested);
  }, [open, touched, suggested]);

  const slugValid = SLUG_RE.test(slug);
  const problem = slugProblem(slug);
  const deploy = useMutation({
    mutationFn: () =>
      deploymentsApi.create(pipelineId, {
        endpoint_slug: slug,
        auth_mode: authMode,
      }),
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ['deployments'] });
      onClose();
      navigate(links.deployment(d.id));
    },
  });

  const slugTaken = !!deploy.error && parseApiError(deploy.error).code === 'endpoint_slug_slug_already_in_use';

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={
        pipelineName ? t('fromPipeline.title', { name: pipelineName }) : t('fromPipeline.titleFallback')
      }
      description={t('fromPipeline.description')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (slugValid) deploy.mutate();
        }}
      >
        {suggestion.data?.model && (
          <p className="text-[12px] text-ink-600 dark:text-ink-300" data-testid="deploy-model">
            {t('model.suggested', { summary: modelSummary(t, suggestion.data.model) })}
          </p>
        )}
        <div>
          <div className="mb-1 flex items-center gap-1">
<label htmlFor={slugId} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">{t('fromPipeline.slugLabel')}</label>
<HelpTip id="deploy.endpoint" />
</div>
          <input
            id={slugId}
            aria-describedby={slugHintId}
            className="input"
            value={slug}
            onChange={(e) => {
              setTouched(true);
              setSlug(normalizeSlugInput(e.target.value));
            }}
            placeholder={t('fromPipeline.slugPlaceholder')}
            required
          />
          {problem && (
            <p role="alert" className="mt-1 text-[11px] text-danger-700 dark:text-danger-400">
              {t(`fromPipeline.slugProblem_${problem}`)}
            </p>
          )}
          <p id={slugHintId} className="text-[11px] text-ink-500 dark:text-ink-400 mt-1">
            <Trans
              t={t}
              i18nKey="fromPipeline.slugHint"
              components={{
                code: (
                  <code className="font-mono">
                    POST /api/v1/deployments/{slug || '<slug>'}/predict
                  </code>
                ),
              }}
            />
          </p>
        </div>
        <AdvancedSection formId="deploy" hint={t('fromPipeline.advancedHint')}>
          <div>
            <div className="mb-1 flex items-center gap-1">
<label htmlFor={authId} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">{t('fromPipeline.authLabel')}</label>
<HelpTip id="deploy.accessMode" />
</div>
            <select
              id={authId}
              className="input"
              value={authMode}
              onChange={(e) =>
                setAuthMode(e.target.value as 'workspace' | 'api-key' | 'public')
              }
            >
              <option value="workspace">{t('fromPipeline.authWorkspace')}</option>
              <option value="api-key">{t('fromPipeline.authApiKey')}</option>
              {isAdmin && <option value="public">{t('fromPipeline.authPublic')}</option>}
            </select>
            {authMode === 'public' && (
              <p role="status" className="mt-1 text-xs text-amber-700 dark:text-amber-400">{t('fromPipeline.authPublicWarning')}</p>
            )}
          </div>
        </AdvancedSection>
        {deploy.error && (
          <div role="alert" className="space-y-1.5 text-xs text-danger-700 dark:text-danger-400">
            <p>
              {slugTaken ? t('fromPipeline.slugTaken', { slug }) : errorMessage(deploy.error)}
            </p>
            {slugTaken && (
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setSlug(nextFreeSlug(slug));
                  deploy.reset();
                }}
              >
                {t('fromPipeline.useName', { slug: nextFreeSlug(slug) })}
              </button>
            )}
          </div>
        )}
        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            type="button"
            className="btn-secondary"
            onClick={onClose}
            data-dialog-close
          >
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button
            type="submit"
            className="btn-primary"
            disabled={!slugValid || deploy.isPending}
          >
            {deploy.isPending ? t('fromPipeline.submitting') : t('fromPipeline.submit')}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
