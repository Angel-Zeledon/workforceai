/**
 * Notebook-side half of the bridge (runs inside the JupyterLite page).
 *
 * The page on the notebook origin holds no app session. It only does what the
 * app asks over `postMessage`, and only for messages that come from the page
 * that framed it (`event.source === parent`) AND from the configured app origin
 * (`event.origin === appOrigin`). Everything else is dropped without a reply.
 *
 * The request field is `file`, never `path`: JupyterLite's page runs a Comlink
 * listener on `window` that treats any message with a string `path` as one of
 * its own calls and throws (`slice(...).reduce is not a function`).
 *
 * Requests: `hello`, `load {file, content}`, `export {file}`,
 * `add-file {name, bytes}`. The drive is wiped on every `load`, so another
 * notebook's files never stay readable by the next (possibly hostile) one.
 */

import {
  EVENTS,
  FILE_NAME_RE,
  MAX_ID_LEN,
  NOTEBOOK_PATH_RE,
  REQUESTS,
  isEnvelope,
  makeMessage,
  utf8Length,
} from './protocol.js';

// Generous on purpose: the app enforces the server's limit and, when a notebook
// is over it, needs the text (and so its size) to say by how much.
const DEFAULT_MAX_NOTEBOOK_BYTES = 64 * 1024 * 1024;
const DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024;

/** Base64 of bytes, in chunks (spreading a large array overflows the stack). */
export function bytesToBase64(bytes) {
  let bin = '';
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + step));
  }
  return btoa(bin);
}

/**
 * @param {object} opts
 * @param {{ addEventListener: Function, removeEventListener: Function }} opts.win
 *   Window to listen on.
 * @param {{ postMessage: Function } | null} opts.parent  The embedding window.
 * @param {string} opts.appOrigin  Exact origin of the app (no wildcard).
 * @param {{ get: Function, save: Function, delete: Function }} opts.contents
 *   JupyterLab contents manager.
 * @param {(command: string, args?: object) => Promise<unknown>} opts.runCommand
 * @param {() => boolean} [opts.needsKernelWrite]
 *   True when the kernel's filesystem is NOT synced with the drive (no service
 *   worker in this browser): "add-file" then also writes the file into the
 *   kernel through `writeKernelFile`, or fails with `kernel_unavailable`.
 * @param {(name: string, base64: string) => Promise<unknown>} [opts.writeKernelFile]
 * @param {() => unknown} [opts.discardDocuments]
 *   Closes every open document WITHOUT asking to save. Called before a load, so
 *   the tab of the previous notebook neither stays around (and gets exported by
 *   mistake) nor asks "Save your work?" when it is closed.
 * @param {(path: string) => unknown} [opts.readNotebook]
 *   Returns the notebook JSON of the open document (its in-memory model), or
 *   null when it is not open. Preferred by `export`: no save, no dialog.
 * @param {object} [opts.collab]
 *   Live co-editing adapter (`collab.js`): `read`, `apply`, `watch`, `mark`. Without it the
 *   `cells-*` requests answer `collab_unavailable`.
 * @param {number} [opts.maxNotebookBytes]
 * @param {number} [opts.maxFileBytes]
 * @returns {{ start: () => void, stop: () => void, emit: (type: string, fields: object) => void }}
 */
export function createHostBridge(opts) {
  const { win, parent, appOrigin, contents, runCommand } = opts;
  const maxNotebook = opts.maxNotebookBytes ?? DEFAULT_MAX_NOTEBOOK_BYTES;
  const maxFile = opts.maxFileBytes ?? DEFAULT_MAX_FILE_BYTES;

  if (!appOrigin || appOrigin === '*' || appOrigin === 'null') {
    throw new Error('appOrigin must be one exact origin');
  }

  const reply = (msg) => {
    if (parent) parent.postMessage(msg, appOrigin);
  };

  async function wipe() {
    const listing = await contents.get('', { content: true });
    for (const item of listing.content ?? []) {
      await contents.delete(item.path);
    }
  }

  const goodFile = (req) => typeof req.file === 'string' && NOTEBOOK_PATH_RE.test(req.file);

  const handlers = {
    async hello() {
      return {};
    },

    async load(req) {
      if (typeof req.file !== 'string' || !NOTEBOOK_PATH_RE.test(req.file)) {
        return { error: 'bad_path' };
      }
      if (typeof req.content !== 'string' || utf8Length(req.content) > maxNotebook) {
        return { error: 'too_large' };
      }
      let nb;
      try {
        nb = JSON.parse(req.content);
      } catch {
        return { error: 'bad_notebook' };
      }
      if (nb === null || typeof nb !== 'object' || !Array.isArray(nb.cells)) {
        return { error: 'bad_notebook' };
      }
      if (opts.discardDocuments) {
        try {
          await opts.discardDocuments();
        } catch {
          /* best effort: the drive is wiped below either way */
        }
      }
      await wipe();
      await contents.save(req.file, {
        type: 'notebook',
        format: 'json',
        content: nb,
      });
      await runCommand('docmanager:open', { path: req.file });
      // One notebook, no Launcher tab. Cosmetic: never fail a load over it.
      try {
        await runCommand('application:close-other-tabs');
      } catch {
        /* this JupyterLab has no such command */
      }
      return {};
    },

    async export(req) {
      if (typeof req.file !== 'string' || !NOTEBOOK_PATH_RE.test(req.file)) {
        return { error: 'bad_path' };
      }
      let text = null;
      if (opts.readNotebook) {
        // The open document's own model: what is on screen, with no save (a save
        // of a document JupyterLab holds read-only opens a "Cannot Save" dialog).
        try {
          const nb = await opts.readNotebook(req.file);
          if (nb !== null && typeof nb === 'object') text = JSON.stringify(nb);
        } catch {
          /* fall back to the drive copy below */
        }
      }
      if (text === null) {
        // Not open (yet): flush the focused document, then read the drive copy.
        try {
          await runCommand('docmanager:save');
        } catch {
          /* no notebook focused: the drive copy is still the latest saved one */
        }
        const model = await contents.get(req.file, { content: true, type: 'notebook' });
        text = JSON.stringify(model.content);
      }
      if (utf8Length(text) > maxNotebook) return { error: 'too_large' };
      return { content: text };
    },

    async 'cells-read'(req) {
      if (!goodFile(req) || !opts.collab) return { error: opts.collab ? 'bad_path' : 'collab_unavailable' };
      const cells = opts.collab.read(req.file);
      return cells ? { cells } : { error: 'bad_notebook' };
    },

    async 'cells-apply'(req) {
      if (!goodFile(req) || !opts.collab) return { error: opts.collab ? 'bad_path' : 'collab_unavailable' };
      const out = opts.collab.apply(req.file, req.ops);
      return out ? out : { error: 'bad_notebook' };
    },

    async 'cells-watch'(req) {
      if (!goodFile(req) || !opts.collab) return { error: opts.collab ? 'bad_path' : 'collab_unavailable' };
      return opts.collab.watch(req.file, req.on === true) ? {} : { error: 'collab_unavailable' };
    },

    async 'cells-mark'(req) {
      if (!goodFile(req) || !opts.collab) return { error: opts.collab ? 'bad_path' : 'collab_unavailable' };
      return opts.collab.mark(req.file, req.marks) ? {} : { error: 'bad_notebook' };
    },

    async 'add-file'(req) {
      if (typeof req.name !== 'string' || !FILE_NAME_RE.test(req.name) || req.name.includes('..')) {
        return { error: 'bad_name' };
      }
      if (Object.prototype.toString.call(req.bytes) !== '[object ArrayBuffer]' || req.bytes.byteLength > maxFile) {
        return { error: 'too_large' };
      }
      const content = bytesToBase64(new Uint8Array(req.bytes));
      await contents.save(req.name, { type: 'file', format: 'base64', content });
      if (opts.needsKernelWrite?.()) {
        // No service worker: the drive is not what the kernel reads. Write the
        // file where the notebook code will look for it, or say so.
        try {
          await opts.writeKernelFile(req.name, content);
        } catch {
          return { error: 'kernel_unavailable' };
        }
      }
      return { name: req.name, size: req.bytes.byteLength };
    },
  };

  async function onMessage(event) {
    // Strict gate: the framing page, on the app origin, speaking our protocol.
    if (event.source !== parent || event.origin !== appOrigin) return;
    const data = event.data;
    if (!isEnvelope(data) || !REQUESTS.includes(data.type)) return;
    const id = data.id;
    if (typeof id !== 'string' || id.length === 0 || id.length > MAX_ID_LEN) return;
    let out;
    try {
      out = await handlers[data.type](data);
    } catch {
      out = { error: 'failed' };
    }
    reply(makeMessage('result', { id, ok: !out.error, ...out }));
  }

  return {
    /** Send an event of the live co-editing adapter (`cells-changed`, `cursor`) to the app. */
    emit(type, fields) {
      if (EVENTS.includes(type)) reply(makeMessage(type, fields));
    },
    start() {
      win.addEventListener('message', onMessage);
      reply(makeMessage('ready'));
    },
    stop() {
      win.removeEventListener('message', onMessage);
    },
  };
}
