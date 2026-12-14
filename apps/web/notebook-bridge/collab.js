/**
 * Notebook-side half of live co-editing (runs inside the JupyterLite page).
 *
 * The page keeps no copy of the shared document. It does three small things for the app:
 *   - `read`: the open notebook's cells as `{id, type, source}`;
 *   - `apply`: cell operations from other people, each guarded by the text the app believes the cell
 *     has (`from`), so an edit made on this page a moment ago is never overwritten: the operation is
 *     skipped and the app tries again after this page reports its own change;
 *   - `watch`: reports changes (`cells-changed`) and where the cursor is (`cursor`), and `mark`
 *     shows who else is working in which cell.
 *
 * It works on JupyterLab's shared notebook model (`cells`, `insertCell`, `deleteCell`, `moveCell`,
 * `changed`, per cell `getId`, `getSource`, `setSource`, optionally `updateSource`). Everything
 * is feature-checked: if this JupyterLab does not offer a call, the operation is reported as skipped.
 */

export const MAX_OPS = 5000;
export const MAX_CELLS = 5000;
export const MAX_SOURCE = 2_000_000;
const TYPES = ['code', 'markdown', 'raw'];
const STYLE_ID = 'pycaret-collab-style';
const COLOR_RE = /^#[0-9a-fA-F]{6}$/;

const isStr = (v, max = 200) => typeof v === 'string' && v.length <= max;

function cellsOf(model) {
  const list = typeof model.cells === 'function' ? model.cells() : model.cells;
  return Array.from(list ?? []);
}

export function readCells(model) {
  return cellsOf(model).map((c) => ({
    id: String(c.getId()),
    type: TYPES.includes(c.cell_type) ? c.cell_type : 'code',
    source: String(c.getSource() ?? ''),
  }));
}

function indexOf(model, id) {
  return cellsOf(model).findIndex((c) => String(c.getId()) === id);
}

/** Validate one operation from the app; returns it normalised, or `null`. */
export function cleanOp(op) {
  if (op === null || typeof op !== 'object') return null;
  switch (op.op) {
    case 'delete':
      return isStr(op.id, 64) ? { op: 'delete', id: op.id } : null;
    case 'move':
      return isStr(op.id, 64) && Number.isInteger(op.index) && op.index >= 0 ? { op: 'move', id: op.id, index: op.index } : null;
    case 'type':
      return isStr(op.id, 64) && TYPES.includes(op.type) ? { op: 'type', id: op.id, type: op.type } : null;
    case 'insert': {
      const c = op.cell;
      if (!c || !isStr(c.id, 64) || !TYPES.includes(c.type) || !isStr(c.source, MAX_SOURCE)) return null;
      if (!Number.isInteger(op.index) || op.index < 0) return null;
      return { op: 'insert', index: op.index, cell: { id: c.id, type: c.type, source: c.source } };
    }
    case 'splice':
      if (!isStr(op.id, 64) || !isStr(op.from, MAX_SOURCE) || !isStr(op.text, MAX_SOURCE)) return null;
      if (!Number.isInteger(op.start) || !Number.isInteger(op.end) || op.start < 0 || op.end < op.start) return null;
      return { op: 'splice', id: op.id, from: op.from, start: op.start, end: op.end, text: op.text };
    default:
      return null;
  }
}

/** Apply operations in order. Returns how many changed the notebook, how many were skipped and which (by position). */
export function applyOps(model, ops) {
  let applied = 0;
  let skipped = 0;
  /** Positions (in `ops`) of the operations that did not change the notebook. */
  const failed = [];
  for (const [n, raw] of ops.entries()) {
    const op = cleanOp(raw);
    if (!op) {
      skipped++;
      failed.push(n);
      continue;
    }
    try {
      const i = op.op === 'insert' ? -1 : indexOf(model, op.id);
      if (op.op === 'insert') {
        if (indexOf(model, op.cell.id) >= 0) {
          skipped++;
          failed.push(n);
          continue;
        }
        model.insertCell(Math.min(op.index, cellsOf(model).length), {
          cell_type: op.cell.type,
          source: op.cell.source,
          id: op.cell.id,
          metadata: {},
        });
      } else if (i < 0) {
        skipped++;
        failed.push(n);
        continue;
      } else if (op.op === 'delete') {
        model.deleteCell(i);
      } else if (op.op === 'move') {
        model.moveCell(i, Math.min(op.index, cellsOf(model).length - 1));
      } else if (op.op === 'type') {
        const cell = cellsOf(model)[i];
        const source = String(cell.getSource() ?? '');
        model.deleteCell(i);
        model.insertCell(i, { cell_type: op.type, source, id: op.id, metadata: {} });
      } else if (op.op === 'splice') {
        const cell = cellsOf(model)[i];
        if (String(cell.getSource() ?? '') !== op.from) {
          skipped++;
          failed.push(n);
          continue;
        }
        if (typeof cell.updateSource === 'function') cell.updateSource(op.start, op.end, op.text);
        else cell.setSource(op.from.slice(0, op.start) + op.text + op.from.slice(op.end));
      }
      applied++;
    } catch {
      skipped++;
      failed.push(n);
    }
  }
  return { applied, skipped, failed };
}

function ensureStyle(doc) {
  if (!doc || doc.getElementById(STYLE_ID)) return;
  const style = doc.createElement('style');
  style.id = STYLE_ID;
  style.textContent =
    '[data-collab-who]{position:relative;box-shadow:inset 3px 0 0 var(--collab-color,#888)}' +
    '[data-collab-who]::after{content:attr(data-collab-who);position:absolute;top:0;right:0;z-index:5;' +
    'font:600 10px/16px system-ui,sans-serif;padding:0 6px;border-radius:0 0 0 4px;color:#fff;' +
    'background:var(--collab-color,#888);pointer-events:none}';
  (doc.head ?? doc.documentElement).appendChild(style);
}

/**
 * @param {object} opts
 * @param {(file: string) => ({ model: any, widget?: any } | null)} opts.open  The open notebook, by drive path.
 * @param {(type: string, fields: object) => void} opts.emit  Send an event to the app.
 * @param {number} [opts.debounceMs]
 * @param {number} [opts.cursorMs]
 * @param {Document} [opts.document]
 */
export function createCollabAdapter(opts) {
  const debounceMs = opts.debounceMs ?? 120;
  const cursorMs = opts.cursorMs ?? 350;
  const watches = new Map(); // file -> { disconnect, timer, cursorTimer, last }

  function unwatch(file) {
    const w = watches.get(file);
    if (!w) return;
    clearTimeout(w.timer);
    clearInterval(w.cursorTimer);
    try {
      w.disconnect();
    } catch {
      /* already disconnected */
    }
    watches.delete(file);
  }

  function cursorOf(widget) {
    const cell = widget?.content?.activeCell;
    const id = cell?.model?.sharedModel?.getId?.();
    if (!id) return null;
    let anchor;
    let head;
    try {
      const ed = cell.editor;
      const sel = ed?.getSelection?.();
      if (sel && typeof ed.getOffsetAt === 'function') {
        anchor = ed.getOffsetAt(sel.start);
        head = ed.getOffsetAt(sel.end);
      }
    } catch {
      /* the editor is not ready */
    }
    return { cell: String(id), anchor, head };
  }

  return {
    read(file) {
      const nb = opts.open(file);
      if (!nb) return null;
      return readCells(nb.model);
    },
    apply(file, ops) {
      const nb = opts.open(file);
      if (!nb || !Array.isArray(ops) || ops.length > MAX_OPS) return null;
      return applyOps(nb.model, ops);
    },
    watch(file, on) {
      unwatch(file);
      if (!on) return true;
      const nb = opts.open(file);
      if (!nb || !nb.model.changed || typeof nb.model.changed.connect !== 'function') return false;
      const w = { timer: 0, cursorTimer: 0, last: '', disconnect: () => undefined };
      const report = () => {
        w.timer = 0;
        const cells = readCells(nb.model);
        if (cells.length <= MAX_CELLS) opts.emit('cells-changed', { file, cells });
      };
      const handler = () => {
        if (w.timer) clearTimeout(w.timer);
        w.timer = setTimeout(report, debounceMs);
      };
      nb.model.changed.connect(handler);
      w.disconnect = () => nb.model.changed.disconnect(handler);
      w.cursorTimer = setInterval(() => {
        const c = cursorOf(nb.widget);
        const key = c ? `${c.cell}:${c.anchor}:${c.head}` : '';
        if (key !== w.last) {
          w.last = key;
          opts.emit('cursor', { file, cursor: c });
        }
      }, cursorMs);
      watches.set(file, w);
      return true;
    },
    /** `marks`: `[{cell, color, name}]`; cells not listed lose their mark. */
    mark(file, marks) {
      const nb = opts.open(file);
      const widgets = nb?.widget?.content?.widgets;
      if (!widgets || !Array.isArray(marks)) return false;
      const byCell = new Map();
      for (const m of marks.slice(0, 200)) {
        if (m && isStr(m.cell, 64) && COLOR_RE.test(m.color ?? '') && isStr(m.name, 80)) {
          const prev = byCell.get(m.cell);
          byCell.set(m.cell, { color: m.color, name: prev ? `${prev.name}, ${m.name}` : m.name });
        }
      }
      ensureStyle(opts.document ?? (typeof document === 'undefined' ? null : document));
      for (const w of Array.from(widgets)) {
        const id = w?.model?.sharedModel?.getId?.();
        const node = w?.node;
        if (!node || !node.style) continue;
        const m = id ? byCell.get(String(id)) : undefined;
        if (m) {
          node.setAttribute('data-collab-who', m.name);
          node.style.setProperty('--collab-color', m.color);
        } else if (node.hasAttribute('data-collab-who')) {
          node.removeAttribute('data-collab-who');
          node.style.removeProperty('--collab-color');
        }
      }
      return true;
    },
    stop() {
      for (const f of [...watches.keys()]) unwatch(f);
    },
  };
}
