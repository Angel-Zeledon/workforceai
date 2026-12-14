/**
 * Superuser-only backup + restore controls.
 *
 * - "Download backup" → GET /api/v1/admin/backup as a tarball.
 * - "Restore from file" → POST /api/v1/admin/restore (multipart) with
 *   confirm=true. Wipes the existing DB + artifact dir.
 *
 * Lives on AdminUsers since it's already gated on superuser.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { api, errorMessage } from '@/api/client';
import { formatInteger } from '@/i18n/format';
import { HelpTip } from '@/components/ui/HelpTip';

export function BackupRestoreCard() {
  const { t } = useTranslation('admin');
  const qc = useQueryClient();
  // File waiting for the typed confirmation before it wipes the database.
  const [pending, setPending] = useState<File | null>(null);
  const [typed, setTyped] = useState('');
  const [restored, setRestored] = useState(false);
  const [busy, setBusy] = useState<'idle' | 'backing-up' | 'restoring'>('idle');
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  async function downloadBackup() {
    setBusy('backing-up');
    setError(null);
    setMessage(null);
    try {
      // The axios client refreshes an expired access token and retries.
      const res = await api.get<Blob>('/admin/backup', { responseType: 'blob' });
      const blob = res.data;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `pycaret-backup-${new Date().toISOString().replace(/[:.]/g, '-')}.tar.gz`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setMessage(t('backupRestore.downloaded'));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy('idle');
    }
  }

  async function restoreBackup(file: File) {
    setPending(null);
    setTyped('');
    setBusy('restoring');
    setError(null);
    setMessage(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('confirm', 'true');
      const res = await api.post<{ restored_rows?: Record<string, number> }>('/admin/restore', fd);
      const result = res.data;
      const total = Object.values(result.restored_rows ?? {}).reduce<number>(
        (acc, n) => acc + (n as number),
        0,
      );
      setMessage(
        t('backupRestore.restored', {
          count: total,
          tables: formatInteger(Object.keys(result.restored_rows ?? {}).length),
        }),
      );
      // The database was replaced: every cached query is stale.
      qc.clear();
      setRestored(true);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy('idle');
      if (fileRef.current) fileRef.current.value = '';
    }
  }

  return (
    <section className="card">
      <div className="mb-2 flex items-center gap-1.5">
        <h2 className="h-section">{t('backupRestore.title')}</h2>
        <HelpTip id="workspace.backup" />
      </div>
      <p className="text-sm text-ink-500 mb-4">{t('backupRestore.body')}</p>
      <div className="flex flex-wrap gap-2">
        <button
          className="btn-secondary"
          disabled={busy !== 'idle'}
          onClick={downloadBackup}
        >
          {busy === 'backing-up' ? t('backupRestore.building') : t('backupRestore.download')}
        </button>
        <label className="btn-secondary cursor-pointer focus-within:ring-2 focus-within:ring-accent-500">
          {busy === 'restoring' ? t('backupRestore.restoring') : t('backupRestore.restore')}
          <input
            ref={fileRef}
            type="file"
            accept=".tar.gz,application/gzip"
            className="sr-only"
            disabled={busy !== 'idle'}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) {
                setPending(f);
                setTyped('');
              }
            }}
          />
        </label>
      </div>
      {pending && (
        <div role="alertdialog" aria-labelledby="restore-confirm-title" className="mt-4 space-y-3 rounded-lg border border-danger-500/50 p-4">
          <h3 id="restore-confirm-title" className="text-sm font-medium text-danger-700 dark:text-danger-400">
            {t('backupRestore.restoreTitle')}
          </h3>
          <p className="text-sm text-ink-700 dark:text-ink-300">
            {t('backupRestore.restoreConfirm', { name: pending.name })}
          </p>
          <HelpLabel htmlFor="restore-word" help="workspace.bkRestoreWord">
            {t('backupRestore.restoreTypeToConfirm', { word: t('backupRestore.restoreWord') })}
          </HelpLabel>
          <input
            id="restore-word"
            className="input"
            value={typed}
            autoComplete="off"
            onChange={(e) => setTyped(e.target.value)}
          />
          <div className="flex flex-wrap gap-2">
            <button
              className="btn-danger"
              disabled={typed.trim() !== t('backupRestore.restoreWord')}
              onClick={() => void restoreBackup(pending)}
            >
              {t('backupRestore.restoreGo')}
            </button>
            <button
              className="btn-secondary"
              onClick={() => {
                setPending(null);
                setTyped('');
                if (fileRef.current) fileRef.current.value = '';
              }}
            >
              {t('backupRestore.cancel')}
            </button>
          </div>
        </div>
      )}
      {message && (
        <p className="mt-3 text-sm text-success-700 dark:text-success-400">
          {message}
        </p>
      )}
      {restored && (
        <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
          <span>{t('backupRestore.reloadHint')}</span>
          <button className="btn-secondary" onClick={() => window.location.reload()}>
            {t('backupRestore.reload')}
          </button>
        </div>
      )}
      {error && <p className="mt-3 text-sm text-danger-700 dark:text-danger-400">{error}</p>}
    </section>
  );
}
