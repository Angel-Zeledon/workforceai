/**
 * The notebook as shared cells: everyone edits the same text, and each cell shows who is in it.
 * Used for notebooks that run on a server (the page itself has no editor of its own to attach
 * to); the browser notebook edits inside its own page and uses `bridgeSync` instead.
 */

import { useEffect, useLayoutEffect, useReducer, useRef } from 'react';
import { ArrowDown, ArrowUp, MessageSquare, Plus, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type * as Y from 'yjs';
import {
  cellsOf,
  deleteCell,
  insertCellAfter,
  moveCellAfter,
  newCellId,
  setCellSource,
  setCellType,
  type CellType,
  type CellView,
} from '@/collab/model';
import type { CollabPeer, Presence } from '@/collab/provider';
import { diffText } from '@/collab/textdiff';
import { HelpTip } from '@/components/ui/HelpTip';

// eslint-disable-next-line react-refresh/only-export-components
export function useDocCells(doc: Y.Doc | null): CellView[] {
  const [, bump] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    if (!doc) return undefined;
    doc.on('update', bump);
    return () => doc.off('update', bump);
  }, [doc]);
  return doc ? cellsOf(doc) : [];
}

function CellEditor({
  value,
  disabled,
  onChange,
  onCursor,
  label,
  mono,
}: {
  value: string;
  disabled: boolean;
  onChange: (v: string) => void;
  onCursor: (anchor: number, head: number) => void;
  label: string;
  mono: boolean;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const prev = useRef(value);
  const sel = useRef({ s: 0, e: 0 });
  const typed = useRef(false);

  // A change that did not come from this textarea (another person typed): keep the caret where it was,
  // moved past the change, instead of letting it jump to the end.
  useLayoutEffect(() => {
    const ta = ref.current;
    if (!ta) return;
    if (typed.current) {
      typed.current = false;
    } else if (prev.current !== value && document.activeElement === ta) {
      const sp = diffText(prev.current, value);
      if (sp) {
        const shift = sp.text.length - (sp.end - sp.start);
        const adj = (p: number) => (p <= sp.start ? p : p >= sp.end ? p + shift : sp.start + sp.text.length);
        const s = adj(sel.current.s);
        const e = adj(sel.current.e);
        ta.setSelectionRange(s, e);
        sel.current = { s, e };
      }
    }
    prev.current = value;
  }, [value]);

  return (
    <textarea
      ref={ref}
      className={`input w-full resize-y ${mono ? 'font-mono text-xs' : ''}`}
      rows={Math.min(24, Math.max(2, value.split('\n').length))}
      value={value}
      disabled={disabled}
      aria-label={label}
      spellCheck={!mono}
      onChange={(e) => {
        typed.current = true;
        sel.current = { s: e.target.selectionStart, e: e.target.selectionEnd };
        onChange(e.target.value);
      }}
      onSelect={(e) => {
        const t = e.currentTarget;
        sel.current = { s: t.selectionStart, e: t.selectionEnd };
        onCursor(t.selectionStart, t.selectionEnd);
      }}
    />
  );
}

export function CollabCells({
  doc,
  peers,
  canEdit,
  selected,
  commentCounts,
  onSelect,
  onPresence,
}: {
  doc: Y.Doc;
  peers: CollabPeer[];
  canEdit: boolean;
  selected: string | null;
  commentCounts: Record<string, number>;
  onSelect: (cellId: string) => void;
  onPresence: (p: Presence | null) => void;
}) {
  const { t } = useTranslation('workspaces');
  const cells = useDocCells(doc);
  const here = (id: string) => peers.filter((p) => p.p?.cell === id);

  return (
    <div className="space-y-3">
      {cells.length === 0 && <p className="text-sm text-ink-500">{t('notebooks.collab.emptyDoc')}</p>}
      {cells.map((c, i) => {
        const others = here(c.id);
        return (
          <section
            key={c.id}
            aria-label={t('notebooks.collab.cellLabel', { n: i + 1 })}
            className={`card space-y-1.5 ${selected === c.id ? 'ring-2 ring-accent-500' : ''}`}
            style={others.length ? { borderLeft: `4px solid ${others[0].color}` } : undefined}
            onFocus={() => onSelect(c.id)}
          >
            <div className="flex flex-wrap items-center gap-2 text-xs text-ink-500 dark:text-ink-400">
              <span className="font-medium">{t('notebooks.collab.cellLabel', { n: i + 1 })}</span>
              <span className="inline-flex items-center gap-1">
                <select
                  className="input !py-0.5 text-xs"
                  value={c.type}
                  disabled={!canEdit}
                  aria-label={t('notebooks.collab.cellType')}
                  onChange={(e) => setCellType(doc, c.id, e.target.value as CellType)}
                >
                  <option value="code">{t('notebooks.collab.cell.code')}</option>
                  <option value="markdown">{t('notebooks.collab.cell.markdown')}</option>
                  <option value="raw">{t('notebooks.collab.cell.raw')}</option>
                </select>
                <HelpTip id="workspace.collabCellType" />
              </span>
              {others.map((p) => (
                <span
                  key={p.conn}
                  className="rounded px-1.5 py-0.5 font-semibold text-white"
                  style={{ backgroundColor: p.color }}
                >
                  {p.user.name}
                  {p.p?.typing ? ' …' : ''}
                </span>
              ))}
              <span className="ml-auto flex items-center gap-1">
                <button
                  type="button"
                  className="btn-ghost inline-flex items-center gap-1"
                  onClick={() => onSelect(c.id)}
                  aria-label={t('notebooks.collab.commentOnCell', { n: i + 1 })}
                >
                  <MessageSquare className="h-3.5 w-3.5" aria-hidden />
                  {commentCounts[c.id] ? commentCounts[c.id] : ''}
                </button>
                {canEdit && (
                  <>
                    <button
                      type="button"
                      className="btn-ghost"
                      disabled={i === 0}
                      aria-label={t('notebooks.collab.cell.up')}
                      onClick={() => moveCellAfter(doc, c.id, i >= 2 ? cells[i - 2].id : null)}
                    >
                      <ArrowUp className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    <button
                      type="button"
                      className="btn-ghost"
                      disabled={i === cells.length - 1}
                      aria-label={t('notebooks.collab.cell.down')}
                      onClick={() => moveCellAfter(doc, c.id, cells[i + 1].id)}
                    >
                      <ArrowDown className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    <button
                      type="button"
                      className="btn-ghost"
                      aria-label={t('notebooks.collab.cell.add')}
                      onClick={() => insertCellAfter(doc, c.id, { id: newCellId(), type: 'code', source: '' })}
                    >
                      <Plus className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    <button
                      type="button"
                      className="btn-ghost text-danger-700 dark:text-danger-400"
                      aria-label={t('notebooks.collab.cell.delete')}
                      onClick={() => deleteCell(doc, c.id)}
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  </>
                )}
              </span>
            </div>
            <CellEditor
              value={c.source}
              disabled={!canEdit}
              mono={c.type !== 'markdown'}
              label={t('notebooks.collab.cellSource', { n: i + 1 })}
              onChange={(v) => {
                setCellSource(doc, c.id, v);
                onPresence({ cell: c.id, typing: true });
              }}
              onCursor={(anchor, head) => onPresence({ cell: c.id, anchor, head })}
            />
          </section>
        );
      })}
      {canEdit && cells.length === 0 && (
        <button
          type="button"
          className="btn-secondary"
          onClick={() => insertCellAfter(doc, null, { id: newCellId(), type: 'code', source: '' })}
        >
          {t('notebooks.collab.cell.add')}
        </button>
      )}
    </div>
  );
}
