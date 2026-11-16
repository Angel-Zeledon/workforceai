/**
 * Superuser-only backup + restore controls.
 *
 * - "Download backup" → GET /api/v1/admin/backup as a tarball.
 * - "Restore from file" → POST /api/v1/admin/restore (multipart) with
 *   confirm=true. Wipes the existing DB + artifact dir.
 *
 * Lives on AdminUsers since it's already gated on superuser.
 */

import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useAuthStore } from '@/state/auth';
import { formatInteger } from '@/i18n/format';

const API_BASE = '/api/v1';

export function BackupRestoreCard() {
  const { t } = useTranslation('admin');
  const accessToken = useAuthStore((s) => s.accessToken);
  const [busy, setBusy] = useState<'idle' | 'backing-up' | 'restoring'>('idle');
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  async function downloadBackup() {
    setBusy('backing-up');
    setError(null);
    setMessage(null);
    try {
      const res = await fetch(`${API_BASE}/admin/backup`, {
        headers: { Authorization: `Bearer ${accessToken}` },
      });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: ${await res.text()}`);
      }
      const blob = await res.blob();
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
      setError((e as Error).message);
    } finally {
      setBusy('idle');
    }
  }

  async function restoreBackup(file: File) {
    if (!confirm(t('backupRestore.restoreConfirm', { name: file.name }))) {
      return;
    }
    setBusy('restoring');
    setError(null);
    setMessage(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('confirm', 'true');
      const res = await fetch(`${API_BASE}/admin/restore`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}` },
        body: fd,
      });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: ${await res.text()}`);
      }
      const result = await res.json();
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
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('idle');
      if (fileRef.current) fileRef.current.value = '';
    }
  }

  return (
    <section className="card">
      <h2 className="h-section mb-2">{t('backupRestore.title')}</h2>
      <p className="text-sm text-ink-500 mb-4">{t('backupRestore.body')}</p>
      <div className="flex flex-wrap gap-2">
        <button
          className="btn-secondary"
          disabled={busy !== 'idle'}
          onClick={downloadBackup}
        >
          {busy === 'backing-up' ? t('backupRestore.building') : t('backupRestore.download')}
        </button>
        <label className="btn-secondary cursor-pointer">
          {busy === 'restoring' ? t('backupRestore.restoring') : t('backupRestore.restore')}
          <input
            ref={fileRef}
            type="file"
            accept=".tar.gz,application/gzip"
            className="hidden"
            disabled={busy !== 'idle'}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) restoreBackup(f);
            }}
          />
        </label>
      </div>
      {message && (
        <p className="mt-3 text-sm text-success-700 dark:text-success-400">
          {message}
        </p>
      )}
      {error && <p className="mt-3 text-sm text-danger-700 dark:text-danger-400">{error}</p>}
    </section>
  );
}
