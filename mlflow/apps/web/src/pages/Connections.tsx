/**
 * /workspaces/:wsId/connections — Phase 4 catalog connections.
 *
 * A Connection = "how to reach a backend" (Postgres host/port,
 * Snowflake account, S3 bucket). The credentials live in a linked
 * Secret. DataSources reference a Connection + the specific table /
 * file to expose.
 *
 * Per-kind config schemas are inlined here for v1; future cuts can
 * pull them from a `/connections/schema/{kind}` endpoint instead.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { Plug } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { Dialog } from '@/components/Dialog';
import { errorMessage } from '@/api/client';
import { connectionsApi, dataSourcesApi, secretsApi } from '@/api/endpoints';
import { isTestWarning, useConnectionTestError } from '@/components/connectionTestError';
import { Button } from '@/components/ui/Button';
import { ConnectionFields, MaturityBadge } from '@/components/ConnectionForm';
import { ConnectorForm, FILE_FIELD } from '@/components/connectors/ConnectorForm';
import { ConnectorGallery } from '@/components/connectors/ConnectorGallery';
import {
  buildSpecConfig,
  missingSpecFields,
  useConnectorCatalog,
} from '@/components/connectors/connectors.helpers';
import type { ConnectorCatalog } from '@/api/connectorsApi';
import { ShopifyRedirectHint } from '@/components/ShopifyRedirectHint';
import {
  buildConnectionConfig,
  missingRequiredFields,
  kindUsesSecret,
  needsShopifyAuthorization,
  secretIsRequired,
  secretKindFor,
  useKindLabel,
  useMaturity,
} from '@/components/connectionForm.helpers';
import type { Connection } from '@/api/types';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';

import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

export function Connections() {
  const { t } = useTranslation('settings');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const maturityOf = useMaturity();
  const qc = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const { canWrite } = useWorkspaceAccess(wsId);
  const [browseConn, setBrowseConn] = useState<Connection | null>(null);

  const list = useQuery({
    queryKey: ['connections', wsId],
    queryFn: () => connectionsApi.list(wsId),
    enabled: !!wsId,
  });

  const testConn = useMutation({
    mutationFn: (cid: string) => connectionsApi.test(wsId, cid),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['connections', wsId] }),
  });

  // Shopify, client's store: the owner approves the agency app in Shopify, which comes back
  // to this page with ?shopify=connected or ?shopify_error=<code>.
  const authorize = useMutation({
    mutationFn: (cid: string) => connectionsApi.shopifyAuthorize(wsId, cid),
    onSuccess: (r) => window.location.assign(r.authorize_url),
  });
  const [params, setParams] = useSearchParams();
  const shopifyDone = params.get('shopify') === 'connected';
  const shopifyError = params.get('shopify_error');

  const remove = useMutation({
    mutationFn: (cid: string) => connectionsApi.delete(wsId, cid),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['connections', wsId] }),
  });
  const [deleting, setDeleting] = useState<Connection | null>(null);
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId && deleting !== null,
  });
  const dependents = deleting
    ? (sources.data ?? []).filter(
        (ds) => (ds.config as { connection_id?: string } | undefined)?.connection_id === deleting.id,
      )
    : [];
  const closeDelete = () => {
    remove.reset();
    setDeleting(null);
  };

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, list.data?.length ?? 0);

  return (
    <div className="space-y-6">
      <SectionHeader title={<WithHelp id="data.connection">{t('connections.title')}</WithHelp>} description={t('connections.subtitle')} action={
          canWrite ? (
            <button type="button" className="btn-primary" onClick={() => setCreateOpen(true)}>
              {t('connections.newButton')}
            </button>
          ) : undefined
        } />

      {list.error && (
        <div role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(list.error)}
        </div>
      )}
      {(shopifyDone || shopifyError) && (
        <div
          role={shopifyError ? 'alert' : 'status'}
          data-testid="shopify-authorization-result"
          className={
            shopifyError
              ? 'card flex items-start justify-between gap-3 text-sm text-danger-700 dark:text-danger-400'
              : 'card flex items-start justify-between gap-3 text-sm text-success-700 dark:text-success-400'
          }
        >
          <span>
            {shopifyError
              ? t(`connections.shopify.errors.${shopifyError}` as 'connections.shopify.errors.shopify_oauth_failed', {
                  defaultValue: t('connections.shopify.errors.shopify_oauth_failed'),
                })
              : t('connections.shopify.connected')}
          </span>
          <button
            type="button"
            className="text-xs text-ink-500 hover:underline"
            onClick={() => setParams({}, { replace: true })}
          >
            {t('actions.close', { ns: 'common' })}
          </button>
        </div>
      )}
      {authorize.error && (
        <div role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(authorize.error)}
        </div>
      )}
      {testConn.error && (
        <div role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(testConn.error)}
        </div>
      )}
      {list.isLoading && (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      )}
      {list.data && list.data.length === 0 && (
        <EmptyState
          icon={Plug}
          title={t('connections.emptyTitle')}
          description={t('connections.emptyBody')}
          action={canWrite ? { label: t('connections.newButton'), onClick: () => setCreateOpen(true) } : undefined}
        />
      )}
      {list.data && list.data.length > 0 && (
        <ul className="space-y-2">
          {paginate(list.data, page).map((c) => (
            <ConnectionRow
              key={c.id}
              connection={c}
              maturity={maturityOf(c.kind)}
              onTest={canWrite ? () => testConn.mutate(c.id) : undefined}
              onAuthorize={
                canWrite && needsShopifyAuthorization(c.kind, c.config)
                  ? () => authorize.mutate(c.id)
                  : undefined
              }
              authorizing={authorize.isPending && authorize.variables === c.id}
              onBrowse={canWrite ? () => setBrowseConn(c) : undefined}
              onDelete={canWrite ? () => setDeleting(c) : undefined}
              testing={testConn.isPending && testConn.variables === c.id}
            />
          ))}
        </ul>
      )}
      <Pagination page={page} total={list.data?.length ?? 0} onPage={setPage} />

      <NewConnectionDialog
        open={createOpen}
        wsId={wsId}
        onClose={() => setCreateOpen(false)}
        onSaved={() => {
          setCreateOpen(false);
          qc.invalidateQueries({ queryKey: ['connections', wsId] });
        }}
      />

      <Dialog
        open={deleting !== null}
        onClose={closeDelete}
        title={t('connections.deleteTitle')}
        description={deleting ? t('connections.deleteConfirm', { name: deleting.name }) : undefined}
        size="sm"
      >
        {dependents.length > 0 && (
          <div
            role="alert"
            className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
          >
            <p>{t('connections.deleteInUse', { count: dependents.length })}</p>
            <ul className="mt-1 list-disc pl-4 break-all">
              {dependents.slice(0, 5).map((ds) => (
                <li key={ds.id}>{ds.name}</li>
              ))}
            </ul>
            {dependents.length > 5 && (
              <p className="mt-1">
                {t('connections.deleteInUseMore', { count: dependents.length - 5 })}
              </p>
            )}
          </div>
        )}
        {remove.error && <ErrorBanner error={remove.error} className="mb-3" />}
        <div className="flex items-center justify-end gap-2">
          <Button variant="ghost" onClick={closeDelete}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button
            variant="secondary"
            className="!border-red-600 !bg-red-600 !text-white hover:!border-red-700 hover:!bg-red-700"
            disabled={remove.isPending}
            onClick={() => {
              if (deleting) remove.mutate(deleting.id, { onSuccess: closeDelete });
            }}
          >
            {remove.isPending ? t('connections.deleting') : t('actions.delete', { ns: 'common' })}
          </Button>
        </div>
      </Dialog>

      {browseConn && (
        <BrowseTablesDialog
          wsId={wsId}
          connection={browseConn}
          onClose={() => setBrowseConn(null)}
          onRegistered={() => {
            // Invalidate the workspace data-sources so the project
            // detail page picks the new row up immediately.
            qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
          }}
        />
      )}
    </div>
  );
}

function ConnectionRow({
  connection,
  maturity,
  onTest,
  onAuthorize,
  authorizing = false,
  onBrowse,
  onDelete,
  testing,
}: {
  connection: Connection;
  maturity?: string;
  /** Test, browse and delete are absent for read-only workspace roles. */
  onTest?: () => void;
  /** Shopify connection to a client's store: open Shopify to approve the app. */
  onAuthorize?: () => void;
  authorizing?: boolean;
  onBrowse?: () => void;
  onDelete?: () => void;
  testing: boolean;
}) {
  const { t } = useTranslation('settings');
  const status = connection.last_test_status;
  const testErrorText = useConnectionTestError();
  return (
    <li className="card flex items-start gap-4">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-medium">{connection.name}</span>
          <span className="pill-neutral">{connection.kind}</span>
          <MaturityBadge maturity={maturity} />
          {status === 'ok' && <span className="pill-success">{t('connections.statusOk')}</span>}
          {status === 'error' && (
            <span className="pill bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300">
              {t('connections.statusError')}
            </span>
          )}
        </div>
        <p className="text-xs text-ink-500 mt-1 break-all">
          {Object.entries(connection.config)
            .filter(([k]) => k !== 'password')
            .map(([k, v]) => `${k}=${String(v)}`)
            .join(' · ') || t('connections.noConfig')}
        </p>
        {connection.last_test_error && (
          <p
            className={
              status === 'ok' && isTestWarning(connection.last_test_error_code)
                ? 'text-xs text-amber-700 dark:text-amber-300 mt-1'
                : 'text-xs text-danger-700 dark:text-danger-400 mt-1'
            }
            data-testid="connection-test-message"
          >
            {testErrorText(connection.last_test_error_code, connection.last_test_error)}
          </p>
        )}
        {onAuthorize && (
          <div className="mt-2">
            <ShopifyRedirectHint />
          </div>
        )}
        {connection.last_tested_at && (
          <p className="text-xs text-ink-500 mt-1">
            {t('connections.testedAt', { when: formatDateTime(connection.last_tested_at) })}
          </p>
        )}
      </div>
      <div className="flex flex-col gap-1 shrink-0">
        {onAuthorize && (
          <button
            type="button"
            className="btn-secondary text-xs"
            onClick={onAuthorize}
            disabled={authorizing}
          >
            {authorizing ? t('connections.shopify.authorizing') : t('connections.shopify.authorize')}
          </button>
        )}
        {onTest && (
          <button
            type="button"
            className="btn-secondary text-xs"
            onClick={onTest}
            disabled={testing}
          >
            {testing ? t('connections.testing') : t('connections.test')}
          </button>
        )}
        {onBrowse && (
        <button
          type="button"
          className="btn-primary text-xs"
          onClick={onBrowse}
          disabled={connection.last_test_status !== 'ok'}
          title={
            connection.last_test_status === 'ok'
              ? t('connections.browseHint')
              : t('connections.testFirstHint')
          }
        >
          {t('connections.browseTables')}
        </button>
        )}
        {onDelete && (
          <button
            type="button"
            className="text-xs text-danger-700 dark:text-danger-400 hover:underline"
            onClick={onDelete}
          >
            {t('actions.delete', { ns: 'common' })}
          </button>
        )}
      </div>
    </li>
  );
}

function BrowseTablesDialog({
  wsId,
  connection,
  onClose,
  onRegistered,
}: {
  wsId: string;
  connection: Connection;
  onClose: () => void;
  onRegistered: () => void;
}) {
  const { t } = useTranslation('settings');
  const [selected, setSelected] = useState('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [registered, setRegistered] = useState<string | null>(null);

  const tables = useQuery({
    queryKey: ['connections', wsId, connection.id, 'tables'],
    queryFn: () => connectionsApi.tables(wsId, connection.id),
  });

  const register = useMutation({
    mutationFn: () =>
      connectionsApi.registerAsDataSource(wsId, {
        connection_id: connection.id,
        table: selected,
        name: name.trim() || undefined,
        description: description.trim() || undefined,
      }),
    onSuccess: (ds) => {
      setRegistered(String((ds as { name?: string }).name ?? selected));
      onRegistered();
    },
  });

  // Default the DataSource name to ``<connection>:<table>`` so it
  // reads self-documenting in the data-sources list.
  const defaultName = selected ? `${connection.name}:${selected}` : '';

  return (
    <Dialog
      open={true}
      onClose={onClose}
      title={t('connections.browse.title', { name: connection.name })}
      size="md"
    >
      <div className="space-y-4">
        {tables.isLoading && (
          <div className="text-sm text-ink-500">{t('connections.browse.listing')}</div>
        )}
        {tables.error && (
          <div className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(tables.error)}
          </div>
        )}
        {tables.data && tables.data.tables.length === 0 && (
          <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-6 text-center">
            <p className="text-sm text-ink-500">{t('connections.browse.empty')}</p>
          </div>
        )}
        {tables.data && tables.data.tables.length > 0 && (
          <div>
            <div className="flex items-center gap-1">
              <label className="field" htmlFor="table">
              {t('connections.browse.tableLabel')}
            </label>
              <HelpTip id="data.conTable" />
            </div>
            <select
              id="table"
              className="input w-full"
              value={selected}
              onChange={(e) => {
                setSelected(e.target.value);
                setName('');
              }}
            >
              <option value="">{t('connections.browse.pickTable')}</option>
              {tables.data.tables.map((tbl) => (
                <option key={tbl} value={tbl}>
                  {tbl}
                </option>
              ))}
            </select>
            <p className="hint mt-1">
              {t('connections.browse.tableCount', { count: tables.data.tables.length })}
            </p>
          </div>
        )}

        {selected && (
          <>
            <div>
              <div className="flex items-center gap-1">
                <label className="field" htmlFor="ds-name">
                {t('connections.browse.nameLabel')}
              </label>
                <HelpTip id="data.hfName" />
              </div>
              <input
                id="ds-name"
                className="input w-full"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={defaultName}
              />
            </div>
            <div>
              <div className="flex items-center gap-1">
                <label className="field" htmlFor="ds-desc">
                {t('connections.browse.descriptionLabel')}
              </label>
                <HelpTip id="data.conDescription" />
              </div>
              <textarea
                id="ds-desc"
                className="input w-full"
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
          </>
        )}

        {registered && (
          <div className="rounded-md bg-success-50 dark:bg-success-500/15 px-3 py-2 text-sm text-success-700 dark:text-success-300">
            <Trans
              t={t}
              i18nKey="connections.browse.registered"
              values={{ name: registered }}
              components={{ strong: <strong /> }}
            />{' '}
            <Link
              to={`/workspaces/${wsId}/datasets`}
              className="font-medium underline underline-offset-2"
            >
              {t('connections.browse.viewDatasets')}
            </Link>
          </div>
        )}
        {register.error && (
          <ErrorBanner error={register.error} />
        )}

        <div className="flex justify-end gap-2 pt-2">
          <button type="button" className="btn-secondary" onClick={onClose}>
            {registered ? t('actions.close', { ns: 'common' }) : t('actions.cancel', { ns: 'common' })}
          </button>
          {!registered && (
            <button
              type="button"
              className="btn-primary"
              disabled={!selected || register.isPending}
              onClick={() => register.mutate()}
            >
              {register.isPending ? t('connections.browse.submitting') : t('connections.browse.submit')}
            </button>
          )}
        </div>
      </div>
    </Dialog>
  );
}

const NEW_CONNECTION_KINDS = [
  'postgres',
  'mysql',
  'sqlserver',
  'oracle',
  'redshift',
  'snowflake',
  'bigquery',
  'spark',
  'shopify',
  'woocommerce',
  'hubspot',
  'klaviyo',
  'holded',
  'google_sheets',
  'http',
  'csv_upload',
];

function NewConnectionDialog({
  open,
  wsId,
  onClose,
  onSaved,
}: {
  open: boolean;
  wsId: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useTranslation('settings');
  const kindLabel = useKindLabel();
  const [name, setName] = useState('');
  const [kind, setKind] = useState('postgres');
  const maturityOf = useMaturity();
  const [values, setValues] = useState<Record<string, string>>({});
  const [secretId, setSecretId] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [databaseFile, setDatabaseFile] = useState<File | null>(null);
  const { t: tc } = useTranslation('connectors');
  // The grouped gallery and generated forms when the catalogue endpoint answers; else the old list.
  const { catalog, isFull } = useConnectorCatalog(new Set(), new Set(['huggingface', 'wandb', 'comet']));
  const connectable: ConnectorCatalog | undefined = catalog && {
    ...catalog,
    connectors: catalog.connectors.filter((c) => !c.upload_format && c.registered !== false),
  };
  const spec = isFull ? connectable?.connectors.find((c) => c.kind === kind) : undefined;
  const useSpec = !!spec && !spec.legacy_form;

  const save = useMutation({
    mutationFn: async () => {
      let sid = secretId;
      let createdSecret: string | null = null;
      if (!sid && newPassword && kindUsesSecret(kind, values)) {
        const secret = await secretsApi.create(wsId, {
          name: `${name.trim()}-credentials`,
          value: newPassword,
          kind: secretKindFor(kind, values),
        });
        sid = secret.id;
        createdSecret = secret.id;
      }
      try {
        if (useSpec && spec && spec.fields.some((f) => f.key === FILE_FIELD) && databaseFile) {
          return await connectionsApi.uploadDatabase(wsId, databaseFile, name.trim(), kind);
        }
        return await connectionsApi.create(wsId, {
          name: name.trim(),
          kind,
          config: useSpec && spec ? buildSpecConfig(spec, values) : buildConnectionConfig(kind, values),
          secret_id: kindUsesSecret(kind, values) ? sid || undefined : undefined,
        });
      } catch (err) {
        // Don't leave an orphan secret behind; a retry would stack duplicates.
        if (createdSecret) await secretsApi.delete(wsId, createdSecret).catch(() => undefined);
        throw err;
      }
    },
    onSuccess: () => {
      setName('');
      setValues({});
      setSecretId('');
      setNewPassword('');
      setDatabaseFile(null);
      onSaved();
    },
  });

  const missingSpec =
    useSpec && spec
      ? missingSpecFields(spec, values).filter((k) => !(k === FILE_FIELD && databaseFile))
      : [];
  const missing = useSpec ? missingSpec : missingRequiredFields(kind, values);
  const needsKey = secretIsRequired(kind, values) && !secretId && !newPassword.trim();
  const missingHint =
    missing.length > 0
      ? useSpec
        ? tc('form.missing', { fields: missing.join(', ') })
        : t('connections.create.missing', {
            fields: (missing as ReturnType<typeof missingRequiredFields>)
              .map((l) => t(`connectionForm.fields.${l}`))
              .join(', '),
          })
      : undefined;

  return (
    <Dialog open={open} onClose={onClose} title={t('connections.create.title')} size="md">
      <div className="space-y-3">
        <HelpLabel help="data.conName" label=<span className="muted small">{t('connections.create.nameLabel')}</span> className="field">
          <input
            className="input w-full"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('connections.create.namePlaceholder')}
            autoFocus
          />
        </HelpLabel>
        {isFull && connectable ? (
          <ConnectorGallery
            catalog={connectable}
            selected={kind}
            onSelect={(c) => {
              setKind(c.kind);
              setValues({});
              setDatabaseFile(null);
            }}
          />
        ) : (
          <HelpLabel help="data.connector" label={<span className="muted small">{t('connections.create.kindLabel')}</span>} className="field">
            <select
              className="input w-full"
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setValues({});
              }}
            >
              {NEW_CONNECTION_KINDS.map((k) => (
                <option key={k} value={k}>
                  {kindLabel(k)}
                </option>
              ))}
            </select>
            <MaturityBadge maturity={maturityOf(kind)} />
          </HelpLabel>
        )}
        {useSpec && spec ? (
          <ConnectorForm
            wsId={wsId}
            spec={spec}
            values={values}
            onValuesChange={setValues}
            secretId={secretId}
            onSecretIdChange={setSecretId}
            newPassword={newPassword}
            onNewPasswordChange={setNewPassword}
            databaseFile={databaseFile}
            onDatabaseFileChange={setDatabaseFile}
          />
        ) : (
          <ConnectionFields
            wsId={wsId}
            kind={kind}
            values={values}
            onValuesChange={setValues}
            secretId={secretId}
            onSecretIdChange={setSecretId}
            newPassword={newPassword}
            onNewPasswordChange={setNewPassword}
          />
        )}
        {save.error && (
          <ErrorBanner error={save.error} />
        )}
        {missingHint && name.trim() && <p className="text-xs text-ink-500">{missingHint}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button
            type="button"
            className="btn-primary"
            disabled={!name.trim() || missing.length > 0 || needsKey || save.isPending}
            title={missingHint}
            onClick={() => save.mutate()}
          >
            {save.isPending ? t('states.saving', { ns: 'common' }) : t('actions.create', { ns: 'common' })}
          </button>
        </div>
      </div>
    </Dialog>
  );
}
