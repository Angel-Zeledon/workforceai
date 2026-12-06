/**
 * Settings > Clients (agency mode, Team plan): the clients of the workspace,
 * their logo and colour, read-only view links, the "prepared by" profile and
 * the monthly usage table with its CSV export.
 */
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Building2, Copy, Download, ImageIcon, Link2, Pencil, Plus, Trash2 } from 'lucide-react';
import { agencyApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { usagePlanPath } from '@/api/planLimit';
import type { AgencyClient, ClientLink, ClientLinkCreated, ClientUsageTotals } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Switch } from '@/components/ui/Switch';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatBytes, formatDateTime, formatInteger, formatNumber, formatRelativeTime } from '@/i18n/format';

const MAX_LOGO_BYTES = 200 * 1024;
const HEX = /^#[0-9a-fA-F]{6}$/;

/** The client's logo (the route needs the bearer token, so it is fetched as a blob), else an initial. */
export function ClientLogo({
  wsId,
  client,
  size = 32,
}: {
  wsId: string;
  client: Pick<AgencyClient, 'id' | 'name' | 'has_logo' | 'logo_version' | 'brand_color'>;
  size?: number;
}) {
  const { t } = useTranslation('settings');
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!client.has_logo) {
      setUrl(null);
      return;
    }
    let dead = false;
    let made: string | null = null;
    void agencyApi
      .logo(wsId, client.id, client.logo_version)
      .then((blob) => {
        if (dead) return;
        made = URL.createObjectURL(blob);
        setUrl(made);
      })
      .catch(() => setUrl(null));
    return () => {
      dead = true;
      if (made) URL.revokeObjectURL(made);
    };
  }, [wsId, client.id, client.has_logo, client.logo_version]);
  const box = { width: size, height: size };
  if (url) {
    return (
      <img
        src={url}
        alt={t('agency.logoOf', { name: client.name })}
        style={box}
        className="shrink-0 rounded-md border border-ink-200 bg-white object-contain dark:border-ink-700"
      />
    );
  }
  return (
    <span
      aria-hidden
      style={{ ...box, background: client.brand_color ?? undefined }}
      className="flex shrink-0 items-center justify-center rounded-md bg-accent-600 text-[13px] font-semibold text-white"
    >
      {client.name.slice(0, 1).toUpperCase()}
    </span>
  );
}

function pickLogo(file: File | undefined, setError: (m: string | null) => void, t: (k: 'agency.logoNote') => string) {
  if (!file) return null;
  if (file.size > MAX_LOGO_BYTES) {
    setError(t('agency.logoNote'));
    return null;
  }
  setError(null);
  return file;
}

function ClientDialog({
  wsId,
  client,
  onClose,
}: {
  wsId: string;
  client: AgencyClient | null;
  onClose: () => void;
}) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const [name, setName] = useState(client?.name ?? '');
  const [contactName, setContactName] = useState(client?.contact_name ?? '');
  const [contactEmail, setContactEmail] = useState(client?.contact_email ?? '');
  const [color, setColor] = useState(client?.brand_color ?? '');
  const [logoError, setLogoError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ['agency', wsId] });
  const colorOk = color === '' || HEX.test(color);

  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        contact_name: contactName.trim() || null,
        contact_email: contactEmail.trim() || null,
        brand_color: color === '' ? null : color.toLowerCase(),
      };
      return client ? agencyApi.update(wsId, client.id, body) : agencyApi.create(wsId, body);
    },
    onSuccess: () => {
      void refresh();
      onClose();
    },
  });
  const upload = useMutation({
    mutationFn: (file: File) => agencyApi.setLogo(wsId, client!.id, file),
    onSuccess: refresh,
  });
  const removeLogo = useMutation({
    mutationFn: () => agencyApi.removeLogo(wsId, client!.id),
    onSuccess: refresh,
  });
  // The dialog keeps its own copy of the client; the list refreshes behind it.
  const fresh = useQuery({
    queryKey: ['agency', wsId],
    queryFn: () => agencyApi.overview(wsId),
    enabled: !!client,
  });
  const current = fresh.data?.clients.find((c) => c.id === client?.id) ?? client;

  return (
    <Dialog open onClose={onClose} title={client ? t('agency.dialogEdit') : t('agency.dialogNew')}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && colorOk && !save.isPending) save.mutate();
        }}
      >
        <div>
          <label className="field" htmlFor="cl-name">
            {t('agency.name')}
          </label>
          <input id="cl-name" className="input" maxLength={80} required autoFocus value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="field" htmlFor="cl-contact">
              {t('agency.contactName')}
            </label>
            <input id="cl-contact" className="input" maxLength={120} value={contactName} onChange={(e) => setContactName(e.target.value)} />
          </div>
          <div>
            <label className="field" htmlFor="cl-email">
              {t('agency.contactEmail')}
            </label>
            <input id="cl-email" type="email" className="input" maxLength={254} value={contactEmail} onChange={(e) => setContactEmail(e.target.value)} />
          </div>
        </div>
        <div>
          <label className="field" htmlFor="cl-color">
            <WithHelp id="workspace.client">{t('agency.color')}</WithHelp>
          </label>
          <div className="flex items-center gap-2">
            <input
              type="color"
              aria-label={t('agency.color')}
              className="h-8 w-10 cursor-pointer rounded border border-ink-200 bg-transparent p-0.5 dark:border-ink-700"
              value={HEX.test(color) ? color : '#2563eb'}
              onChange={(e) => setColor(e.target.value)}
            />
            <input
              id="cl-color"
              className="input w-32 font-mono"
              maxLength={7}
              placeholder="#2563eb"
              aria-label={t('agency.colorHex')}
              aria-invalid={!colorOk}
              value={color}
              onChange={(e) => setColor(e.target.value)}
            />
          </div>
          <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">{t('agency.colorNote')}</p>
        </div>
        <div>
          <p className="field">{t('agency.logo')}</p>
          {current ? (
            <div className="flex flex-wrap items-center gap-2">
              <ClientLogo wsId={wsId} client={current} size={36} />
              <input
                ref={fileRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="sr-only"
                aria-label={t('agency.logoUpload')}
                onChange={(e) => {
                  const f = pickLogo(e.target.files?.[0], setLogoError, t);
                  e.target.value = '';
                  if (f) upload.mutate(f);
                }}
              />
              <Button icon={ImageIcon} disabled={upload.isPending} onClick={() => fileRef.current?.click()}>
                {current.has_logo ? t('agency.logoReplace') : t('agency.logoUpload')}
              </Button>
              {current.has_logo && (
                <Button icon={Trash2} disabled={removeLogo.isPending} onClick={() => removeLogo.mutate()}>
                  {t('agency.logoRemove')}
                </Button>
              )}
              <span className="text-[12px] text-ink-500 dark:text-ink-400">{t('agency.logoNote')}</span>
            </div>
          ) : (
            <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('agency.logoFirst')}</p>
          )}
          {(logoError || upload.error || removeLogo.error) && (
            <p role="alert" className="mt-1 text-[12.5px] text-red-600 dark:text-red-400">
              {logoError ?? errorMessage(upload.error ?? removeLogo.error)}
            </p>
          )}
        </div>
        {save.error && (
          <p role="alert" className="error">
            {errorMessage(save.error)}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={onClose}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button type="submit" variant="primary" disabled={!name.trim() || !colorOk || save.isPending}>
            {save.isPending ? t('agency.saving') : t('agency.save')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function linkState(l: ClientLink): 'active' | 'revoked' | 'expired' {
  if (l.revoked_at) return 'revoked';
  return l.active ? 'active' : 'expired';
}

function LinksDialog({ wsId, client, onClose }: { wsId: string; client: AgencyClient; onClose: () => void }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const key = ['agency', wsId, 'links', client.id];
  const links = useQuery({ queryKey: key, queryFn: () => agencyApi.links(wsId, client.id) });
  const [label, setLabel] = useState('');
  const [days, setDays] = useState(30);
  const [fresh, setFresh] = useState<ClientLinkCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const create = useMutation({
    mutationFn: () => agencyApi.createLink(wsId, client.id, { label: label.trim(), expires_in_days: days }),
    onSuccess: (r) => {
      setFresh(r);
      setLabel('');
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => agencyApi.revokeLink(wsId, client.id, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  const copy = async () => {
    if (!fresh) return;
    try {
      await navigator.clipboard.writeText(fresh.url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <Dialog open onClose={onClose} size="lg" title={t('agency.linksTitle', { name: client.name })}>
      <div className="space-y-4">
        <p className="text-[13px] text-ink-600 dark:text-ink-300">
          <WithHelp id="workspace.clientLink">{t('agency.linksIntro', { name: client.name })}</WithHelp>
        </p>
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <div className="min-w-[10rem] flex-1">
            <label className="field" htmlFor="lk-label">
              {t('agency.linkLabel')}
            </label>
            <input id="lk-label" className="input" maxLength={80} placeholder={t('agency.linkLabelPlaceholder')} value={label} onChange={(e) => setLabel(e.target.value)} />
          </div>
          <div>
            <label className="field" htmlFor="lk-days">
              {t('agency.linkDays')}
            </label>
            <select id="lk-days" className="input" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={7}>{t('agency.days_7')}</option>
              <option value={30}>{t('agency.days_30')}</option>
              <option value={90}>{t('agency.days_90')}</option>
              <option value={365}>{t('agency.days_365')}</option>
            </select>
          </div>
          <Button type="submit" variant="primary" icon={Link2} disabled={create.isPending}>
            {t('agency.linkCreate')}
          </Button>
        </form>
        {create.error && (
          <p role="alert" className="error">
            {errorMessage(create.error)}
          </p>
        )}
        {fresh && (
          <div role="status" className="rounded-lg border border-accent-200 bg-accent-50 p-3 dark:border-accent-500/30 dark:bg-accent-500/10">
            <p className="text-[13px] font-medium text-ink-900 dark:text-ink-50">{t('agency.linkNewTitle')}</p>
            <p className="text-[12px] text-ink-600 dark:text-ink-300">{t('agency.linkNewNote')}</p>
            <div className="mt-2 flex items-center gap-2">
              <input readOnly aria-label={t('agency.linkNewTitle')} className="input flex-1 font-mono text-[12px]" value={fresh.url} onFocus={(e) => e.currentTarget.select()} />
              <Button icon={Copy} onClick={() => void copy()}>
                {copied ? t('agency.copied') : t('agency.copy')}
              </Button>
            </div>
          </div>
        )}
        {links.error && (
          <p role="alert" className="error">
            {errorMessage(links.error)}
          </p>
        )}
        {links.data && links.data.length === 0 && <p className="text-[13px] text-ink-500">{t('agency.linkNone')}</p>}
        <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
          {(links.data ?? []).map((l) => {
            const st = linkState(l);
            return (
              <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div className="min-w-0">
                  <p className="truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">
                    {l.label || client.name}{' '}
                    <span className={st === 'active' ? 'pill-success' : 'pill-neutral'}>
                      {t(st === 'active' ? 'agency.linkActive' : st === 'revoked' ? 'agency.linkRevoked' : 'agency.linkExpired')}
                    </span>
                  </p>
                  <p className="text-[12px] text-ink-500 dark:text-ink-400">
                    {l.expires_at ? t('agency.linkUntil', { date: formatDateTime(l.expires_at) }) : null} ·{' '}
                    {t('agency.linkViews', { count: l.view_count })}
                    {l.last_viewed_at ? ` · ${t('agency.linkLast', { when: formatRelativeTime(l.last_viewed_at) })}` : ''}
                  </p>
                </div>
                {st === 'active' && (
                  <Button icon={Trash2} disabled={revoke.isPending} onClick={() => revoke.mutate(l.id)}>
                    {t('agency.linkRevoke')}
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </Dialog>
  );
}

function ProfileCard({ wsId, canEdit }: { wsId: string; canEdit: boolean }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['agency', wsId], queryFn: () => agencyApi.overview(wsId) });
  const profile = q.data?.agency;
  const [name, setName] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [logoError, setLogoError] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ['agency', wsId] });
  const save = useMutation({
    mutationFn: (body: { name?: string | null; show_prepared_by?: boolean }) => agencyApi.putProfile(wsId, body),
    onSuccess: refresh,
  });
  const upload = useMutation({ mutationFn: (f: File) => agencyApi.setProfileLogo(wsId, f), onSuccess: refresh });
  const removeLogo = useMutation({ mutationFn: () => agencyApi.removeProfileLogo(wsId), onSuccess: refresh });
  if (!profile) return null;
  const shown = name ?? profile.name ?? '';
  return (
    <Card header={<WithHelp id="workspace.preparedBy">{t('agency.profileTitle')}</WithHelp>}>
      <p className="mb-3 text-[12.5px] text-ink-500 dark:text-ink-400">{t('agency.profileBody')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[12rem] flex-1">
          <label className="field" htmlFor="ag-name">
            {t('agency.profileName')}
          </label>
          <input
            id="ag-name"
            className="input"
            maxLength={80}
            disabled={!canEdit}
            value={shown}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => name !== null && name !== (profile.name ?? '') && save.mutate({ name: name.trim() || null })}
          />
        </div>
        <div className="flex items-center gap-2">
          <Switch
            checked={profile.show_prepared_by}
            disabled={!canEdit || save.isPending}
            aria-label={t('agency.profileShow')}
            onChange={(v) => save.mutate({ show_prepared_by: v })}
          />
          <span className="text-[13px] text-ink-700 dark:text-ink-200">{t('agency.profileShow')}</span>
        </div>
      </div>
      {canEdit && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="sr-only"
            aria-label={t('agency.profileLogo')}
            onChange={(e) => {
              const f = pickLogo(e.target.files?.[0], setLogoError, t);
              e.target.value = '';
              if (f) upload.mutate(f);
            }}
          />
          <Button icon={ImageIcon} disabled={upload.isPending} onClick={() => fileRef.current?.click()}>
            {profile.has_logo ? t('agency.logoReplace') : t('agency.profileLogo')}
          </Button>
          {profile.has_logo && (
            <Button icon={Trash2} disabled={removeLogo.isPending} onClick={() => removeLogo.mutate()}>
              {t('agency.logoRemove')}
            </Button>
          )}
          <span className="text-[12px] text-ink-500 dark:text-ink-400">{t('agency.logoNote')}</span>
        </div>
      )}
      {(logoError || save.error || upload.error || removeLogo.error) && (
        <p role="alert" className="mt-2 text-[12.5px] text-red-600 dark:text-red-400">
          {logoError ?? errorMessage(save.error ?? upload.error ?? removeLogo.error)}
        </p>
      )}
    </Card>
  );
}

function compute(t: ReturnType<typeof useTranslation<'settings'>>['t'], s: number): string {
  if (s >= 3600) return t('agency.hours', { value: formatNumber(s / 3600, { maximumFractionDigits: 1 }) });
  if (s >= 60) return t('agency.minutes', { value: formatNumber(s / 60, { maximumFractionDigits: 1 }) });
  return t('agency.seconds', { value: formatNumber(s, { maximumFractionDigits: 1 }) });
}

function monthNow(): string {
  const d = new Date();
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
}

function UsageCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const [month, setMonth] = useState(monthNow());
  const q = useQuery({ queryKey: ['agency', wsId, 'usage', month], queryFn: () => agencyApi.usage(wsId, month), enabled: /^\d{4}-\d{2}$/.test(month) });
  const csv = useMutation({ mutationFn: () => agencyApi.usageCsv(wsId, month) });
  const cells = (u: ClientUsageTotals) => (
    <>
      <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(u.runs)}</td>
      <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(u.trials)}</td>
      <td className="px-2 py-1.5 text-right tabular-nums">{compute(t, u.compute_seconds)}</td>
      <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(u.predictions)}</td>
      <td className="px-2 py-1.5 text-right tabular-nums">{formatBytes(u.storage_bytes)}</td>
    </>
  );
  return (
    <Card
      header={
        <>
          <span>{t('agency.usageTitle')}</span>
          <span className="ml-auto flex items-center gap-2">
            <label className="sr-only" htmlFor="us-month">
              {t('agency.month')}
            </label>
            <input id="us-month" type="month" className="input w-36 py-1" value={month} onChange={(e) => setMonth(e.target.value)} />
            <Button icon={Download} disabled={csv.isPending} onClick={() => csv.mutate()}>
              {t('agency.downloadCsv')}
            </Button>
          </span>
        </>
      }
    >
      <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('agency.usageBody')}</p>
      {(q.error || csv.error) && (
        <p role="alert" className="error">
          {errorMessage(q.error ?? csv.error)}
        </p>
      )}
      {q.data && q.data.clients.length === 0 && <p className="text-[13px] text-ink-500">{t('agency.usageEmpty')}</p>}
      {q.data && q.data.clients.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[34rem] text-[12.5px]">
            <thead>
              <tr className="text-left text-ink-500 dark:text-ink-400">
                <th className="px-2 py-1.5 font-medium">{t('agency.colProject')}</th>
                <th className="px-2 py-1.5 text-right font-medium">{t('agency.colRuns')}</th>
                <th className="px-2 py-1.5 text-right font-medium">{t('agency.colTrials')}</th>
                <th className="px-2 py-1.5 text-right font-medium">
                  <WithHelp id="workspace.computeTime">{t('agency.colCompute')}</WithHelp>
                </th>
                <th className="px-2 py-1.5 text-right font-medium">{t('agency.colPredictions')}</th>
                <th className="px-2 py-1.5 text-right font-medium">{t('agency.colStorage')}</th>
              </tr>
            </thead>
            {q.data.clients.map((g) => (
              <tbody key={g.client_id ?? 'none'} className="border-t border-[#f1f1f3] dark:border-ink-800">
                <tr className="bg-ink-50/60 font-semibold text-ink-900 dark:bg-ink-800/40 dark:text-ink-50">
                  <td className="px-2 py-1.5">
                    {g.client || t('agency.noClient')} <span className="font-normal text-ink-500">({t('agency.total')})</span>
                  </td>
                  {cells(g.totals)}
                </tr>
                {g.projects.map((p) => (
                  <tr key={p.project_id}>
                    <td className="px-2 py-1.5 pl-5">{p.project}</td>
                    {cells(p)}
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </div>
      )}
    </Card>
  );
}

export function Clients() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const access = useWorkspaceAccess(wsId);
  const q = useQuery({ queryKey: ['agency', wsId], queryFn: () => agencyApi.overview(wsId) });
  const [editing, setEditing] = useState<AgencyClient | 'new' | null>(null);
  const [linksFor, setLinksFor] = useState<AgencyClient | null>(null);
  const [removing, setRemoving] = useState<AgencyClient | null>(null);
  const remove = useMutation({
    mutationFn: (c: AgencyClient) => agencyApi.remove(wsId, c.id),
    onSuccess: () => {
      setRemoving(null);
      void qc.invalidateQueries({ queryKey: ['agency', wsId] });
      void qc.invalidateQueries({ queryKey: ['projects'] });
    },
  });
  const admin = access.isAdmin;
  const data = q.data;

  return (
    <section className="space-y-4" aria-labelledby="clients-title">
      <SectionHeader
        id="clients-title"
        title={t('agency.title')}
        description={t('agency.subtitle')}
        help={<HelpTip id="workspace.client" />}
        action={
          admin && data?.enabled ? (
            <Button variant="primary" icon={Plus} onClick={() => setEditing('new')}>
              {t('agency.add')}
            </Button>
          ) : undefined
        }
      />
      {q.error && (
        <p role="alert" className="error">
          {errorMessage(q.error)}
        </p>
      )}
      {data && !data.enabled && (
        <Card>
          <p className="text-[13.5px] font-medium text-ink-900 dark:text-ink-50">{t('agency.teamOnlyTitle')}</p>
          <p className="mt-1 text-[12.5px] text-ink-500 dark:text-ink-400">{t('agency.teamOnlyBody')}</p>
          <Link to={usagePlanPath(wsId)} className="mt-2 inline-block text-[13px] text-accent-600 hover:underline dark:text-accent-400">
            {t('agency.upgrade')}
          </Link>
        </Card>
      )}
      {data?.enabled && (
        <>
          {!admin && <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('agency.adminOnly')}</p>}
          {data.clients.length === 0 ? (
            <Card>
              <div className="flex items-start gap-3">
                <Building2 className="mt-0.5 h-5 w-5 text-ink-400" aria-hidden />
                <div>
                  <p className="text-[13.5px] font-medium text-ink-900 dark:text-ink-50">{t('agency.empty')}</p>
                  <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('agency.emptyBody')}</p>
                </div>
              </div>
            </Card>
          ) : (
            <ul className="divide-y divide-[#f1f1f3] rounded-xl border border-[#ececef] bg-white dark:divide-ink-800 dark:border-ink-800 dark:bg-ink-900">
              {data.clients.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-3 px-3.5 py-2.5">
                  <ClientLogo wsId={wsId} client={c} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[13.5px] font-medium text-ink-900 dark:text-ink-50">{c.name}</p>
                    <p className="truncate text-[12px] text-ink-500 dark:text-ink-400">
                      {t('agency.projects', { count: c.project_count ?? 0 })}
                      {c.contact_name || c.contact_email ? ` · ${[c.contact_name, c.contact_email].filter(Boolean).join(' · ')}` : ''}
                    </p>
                  </div>
                  {admin && (
                    <div className="flex flex-wrap gap-1.5">
                      <Button icon={Link2} onClick={() => setLinksFor(c)}>
                        {t('agency.links')}
                      </Button>
                      <Button icon={Pencil} aria-label={`${t('agency.edit')} ${c.name}`} onClick={() => setEditing(c)}>
                        {t('agency.edit')}
                      </Button>
                      <Button icon={Trash2} aria-label={`${t('agency.delete')} ${c.name}`} onClick={() => setRemoving(c)}>
                        {t('agency.delete')}
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
          <ProfileCard wsId={wsId} canEdit={admin} />
          {admin && <UsageCard wsId={wsId} />}
        </>
      )}
      {editing && <ClientDialog wsId={wsId} client={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
      {linksFor && <LinksDialog wsId={wsId} client={linksFor} onClose={() => setLinksFor(null)} />}
      <ConfirmDialog
        open={!!removing}
        title={t('agency.deleteTitle')}
        body={removing ? t('agency.deleteBody', { name: removing.name }) : ''}
        confirmLabel={t('agency.confirmDelete')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </section>
  );
}
