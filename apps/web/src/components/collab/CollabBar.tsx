/** Top bar of a live notebook: connection, who is here, role, save a version, comments, versions. */

import { History, MessageSquare, Save, Users } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { CollabPeer, CollabRole, CollabStatus } from '@/collab/provider';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';

const DOT: Record<CollabStatus, string> = {
  live: 'bg-success-500',
  connecting: 'bg-warning-500',
  offline: 'bg-warning-500',
  denied: 'bg-danger-500',
  disabled: 'bg-ink-400',
  full: 'bg-warning-500',
};

// eslint-disable-next-line react-refresh/only-export-components
export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '?') + (parts.length > 1 ? (parts[parts.length - 1][0] ?? '') : '')).toUpperCase();
}

export function PeerAvatars({ peers, me }: { peers: CollabPeer[]; me: CollabPeer | null }) {
  const { t } = useTranslation('workspaces');
  const all = me ? [me, ...peers] : peers;
  return (
    <ul className="flex items-center -space-x-1.5" aria-label={t('notebooks.collab.here')}>
      {all.map((p) => (
        <li
          key={p.conn}
          title={`${p.user.name}${p.conn === me?.conn ? ` (${t('notebooks.collab.you')})` : ''} · ${t(`notebooks.collab.role.${p.role}`)}`}
          className="flex h-7 w-7 items-center justify-center rounded-full border-2 border-white text-[10px] font-semibold text-white dark:border-ink-900"
          style={{ backgroundColor: p.color }}
        >
          {initials(p.user.name)}
        </li>
      ))}
    </ul>
  );
}

export interface CollabBarProps {
  status: CollabStatus;
  role: CollabRole;
  capped: boolean;
  peers: CollabPeer[];
  me: CollabPeer | null;
  saving: boolean;
  commentCount: number;
  onSave: () => void;
  onVersions: () => void;
  onToggleComments: () => void;
  commentsOpen: boolean;
}

export function CollabBar(p: CollabBarProps) {
  const { t } = useTranslation('workspaces');
  const readOnly = p.role !== 'editor';
  return (
    <section className="card space-y-2" aria-label={t('notebooks.collab.title')}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="inline-flex items-center gap-1.5 text-sm font-medium">
          <span className={`h-2 w-2 rounded-full ${DOT[p.status]}`} aria-hidden />
          <span role="status">{t(`notebooks.collab.status.${p.status}`)}</span>
          <HelpTip id="workspace.collabConnection" />
        </span>
        <span className="inline-flex items-center gap-1.5 text-sm">
          <Users className="h-4 w-4 text-ink-500" aria-hidden />
          <PeerAvatars peers={p.peers} me={p.me} />
          <span className="text-ink-600 dark:text-ink-300">
            {p.peers.length === 0 ? t('notebooks.collab.onlyYou') : t('notebooks.collab.others', { count: p.peers.length })}
          </span>
          <HelpTip id="workspace.collabPresence" />
        </span>
        <span className="inline-flex items-center gap-1 text-sm text-ink-600 dark:text-ink-300">
          {t(`notebooks.collab.role.${p.role}`)}
          <HelpTip id="workspace.collabRole" />
        </span>
        <span className="ml-auto flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1">
            <Button icon={Save} disabled={readOnly || p.saving || p.status !== 'live'} onClick={p.onSave}>
              {p.saving ? t('notebooks.collab.saving') : t('notebooks.collab.save')}
            </Button>
            <HelpTip id="workspace.collabSnapshot" />
          </span>
          <span className="inline-flex items-center gap-1">
            <Button icon={History} onClick={p.onVersions}>
              {t('notebooks.collab.versions')}
            </Button>
            <HelpTip id="workspace.collabVersions" />
          </span>
          <span className="inline-flex items-center gap-1">
            <Button icon={MessageSquare} aria-pressed={p.commentsOpen} onClick={p.onToggleComments}>
              {t('notebooks.collab.comments')}
              {p.commentCount > 0 ? ` (${p.commentCount})` : ''}
            </Button>
            <HelpTip id="workspace.collabComments" />
          </span>
        </span>
      </div>
      {p.status === 'offline' && (
        <p className="text-sm text-warning-700 dark:text-warning-400">{t('notebooks.collab.offlineNote')}</p>
      )}
      {p.capped && <p className="text-sm text-warning-700 dark:text-warning-400">{t('notebooks.collab.capped')}</p>}
      {readOnly && !p.capped && p.status === 'live' && (
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('notebooks.collab.readOnly')}</p>
      )}
    </section>
  );
}
