/**
 * Deploy a Pipeline behind a slug — invokable from the trial detail and
 * run detail pages so users don't have to bounce through the Pipelines /
 * Deployments tabs after promoting.
 *
 * Same shape as the inline form on PipelineDetail.tsx, lifted into a
 * dialog so it can be triggered from anywhere a Pipeline id is known.
 */

import { useEffect, useId, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { deploymentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useRunLinks } from '@/nav/runLinks';
import { Dialog } from './Dialog';
import { AdvancedSection } from './ui/AdvancedSection';

const SLUG_RE = /^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$/;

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

  // Seed a sensible default slug from the pipeline name on open.
  useEffect(() => {
    if (open && pipelineName && !slug) {
      const seeded = pipelineName
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, 60);
      if (SLUG_RE.test(seeded)) {
        setSlug(seeded);
      }
    }
    if (!open) {
      setSlug('');
      setAuthMode('workspace');
    }
    // intentionally only on open transition
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const slugValid = SLUG_RE.test(slug);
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
        <div>
          <label htmlFor={slugId} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
            {t('fromPipeline.slugLabel')}
          </label>
          <input
            id={slugId}
            aria-describedby={slugHintId}
            className="input"
            value={slug}
            onChange={(e) =>
              setSlug(e.target.value.toLowerCase().replace(/\s+/g, '-'))
            }
            placeholder={t('fromPipeline.slugPlaceholder')}
            required
          />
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
            <label htmlFor={authId} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
              {t('fromPipeline.authLabel')}
            </label>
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
          </div>
        </AdvancedSection>
        {deploy.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
            {errorMessage(deploy.error)}
          </p>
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
