import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type * as Y from 'yjs';
import { collabApi } from '@/api/endpoints';
import { parseApiError } from '@/api/errors';
import { CollabProvider, type CollabPeer, type CollabRole, type CollabStatus, type Presence } from './provider';

export function useCollabStatus(notebookId: string, on = true) {
  return useQuery({
    queryKey: ['collab', 'status', notebookId],
    queryFn: () => collabApi.status(notebookId),
    enabled: !!notebookId && on,
    staleTime: 30_000,
    retry: false,
  });
}

export interface UseCollabOptions {
  notebookId: string;
  /** Connect only when true (the install allows it and the page wants it). */
  enabled: boolean;
  /** Content of the notebook, to start a new live document from. */
  seed: () => Promise<Record<string, unknown>> | Record<string, unknown>;
  /** Called by the editor who leads (the oldest) to save the document as a version. */
  autosave?: () => Promise<void>;
  autosaveSeconds?: number;
}

export interface CollabState {
  provider: CollabProvider | null;
  doc: Y.Doc | null;
  status: CollabStatus;
  role: CollabRole;
  capped: boolean;
  peers: CollabPeer[];
  me: CollabPeer | null;
  leader: string | null;
  /** Bumps when someone comments or a version is saved: refetch comments / versions. */
  commentsTick: number;
  savedTick: number;
  errorCode: string | null;
  setPresence: (p: Presence | null) => void;
}

/** One live document per notebook page: connect, follow status, presence and role. */
export function useCollab(opts: UseCollabOptions): CollabState {
  const [status, setStatus] = useState<CollabStatus>('connecting');
  const [role, setRole] = useState<CollabRole>('viewer');
  const [capped, setCapped] = useState(false);
  const [peers, setPeers] = useState<CollabPeer[]>([]);
  const [me, setMe] = useState<CollabPeer | null>(null);
  const [leader, setLeader] = useState<string | null>(null);
  const [doc, setDoc] = useState<Y.Doc | null>(null);
  const [commentsTick, setCommentsTick] = useState(0);
  const [savedTick, setSavedTick] = useState(0);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [provider, setProvider] = useState<CollabProvider | null>(null);
  const seedRef = useRef(opts.seed);
  seedRef.current = opts.seed;
  const autosaveRef = useRef(opts.autosave);
  autosaveRef.current = opts.autosave;
  const changedRef = useRef(false);

  const { notebookId, enabled } = opts;
  useEffect(() => {
    if (!enabled || !notebookId) return undefined;
    const p = new CollabProvider({
      fetchTicket: async () => {
        try {
          return await collabApi.ticket(notebookId);
        } catch (e) {
          const parsed = parseApiError(e);
          throw Object.assign(new Error(parsed.serverMessage ?? 'ticket'), {
            code: parsed.code,
            status: parsed.status,
          });
        }
      },
      wsUrl: (path) => `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}${path}`,
      seed: () => seedRef.current(),
      onStatus: setStatus,
      onPeers: (list, mine, lead) => {
        setPeers(list);
        setMe(mine ? { ...mine } : null);
        setLeader(lead);
      },
      onRole: (r, c) => {
        setRole(r);
        setCapped(c);
      },
      onDoc: (d) => setDoc(d),
      onComments: () => setCommentsTick((n) => n + 1),
      onSaved: () => setSavedTick((n) => n + 1),
      onError: (code) => setErrorCode(code),
    });
    setProvider(p);
    setDoc(p.doc);
    const mark = (_u: Uint8Array, origin: unknown) => {
      if (origin !== 'seed') changedRef.current = true;
    };
    p.doc.on('update', mark);
    p.connect();
    return () => {
      p.doc.off('update', mark);
      p.destroy();
      setProvider(null);
      setDoc(null);
      setStatus('connecting');
    };
  }, [notebookId, enabled]);

  // The leader (oldest editor) saves a version after a quiet spell of edits; the server drops duplicates.
  const every = (opts.autosaveSeconds ?? 60) * 1000;
  useEffect(() => {
    if (!provider || every <= 0) return undefined;
    const id = setInterval(() => {
      if (status === 'live' && role === 'editor' && me && leader === me.conn && changedRef.current) {
        changedRef.current = false;
        void autosaveRef.current?.().catch(() => {
          changedRef.current = true;
        });
      }
    }, every);
    return () => clearInterval(id);
  }, [provider, every, status, role, me, leader]);

  return useMemo(
    () => ({
      provider,
      doc,
      status,
      role,
      capped,
      peers,
      me,
      leader,
      commentsTick,
      savedTick,
      errorCode,
      setPresence: (p: Presence | null) => provider?.setPresence(p),
    }),
    [provider, doc, status, role, capped, peers, me, leader, commentsTick, savedTick, errorCode],
  );
}
