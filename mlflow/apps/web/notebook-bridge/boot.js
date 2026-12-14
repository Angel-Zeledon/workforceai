/**
 * Wires the bridge into the real JupyterLite page (loaded as a module from
 * lab/index.html by the Dockerfile). `bridge-config.js` (served by nginx from
 * the APP_ORIGIN env var) sets `window.__PYCARET_APP_ORIGIN__` first.
 *
 * Needs `"exposeAppInBrowser": true` in jupyter-lite.json so `window.jupyterapp`
 * exists. Does nothing when the page is not framed.
 */

import { createHostBridge } from './bridge.js';
import { createCollabAdapter } from './collab.js';

const appOrigin = globalThis.__PYCARET_APP_ORIGIN__;

if (window.parent !== window && appOrigin) {
  const started = Date.now();
  const timer = setInterval(async () => {
    const app = window.jupyterapp ?? window.jupyterlab;
    if (!app) {
      if (Date.now() - started > 180_000) clearInterval(timer);
      return;
    }
    clearInterval(timer);
    await app.restored;
    let bridge = null;
    // Live co-editing: the open notebook's shared model, found by its drive path.
    const collab = createCollabAdapter({
      open: (path) => {
        for (const w of app.shell.widgets('main')) {
          if (w.context && w.context.path === path && w.context.model && w.context.model.sharedModel) {
            return { model: w.context.model.sharedModel, widget: w };
          }
        }
        return null;
      },
      emit: (type, fields) => bridge && bridge.emit(type, fields),
    });
    bridge = createHostBridge({
      collab,
      win: window,
      parent: window.parent,
      appOrigin,
      contents: app.serviceManager.contents,
      runCommand: (id, args) => app.commands.execute(id, args),
      // Without a service worker the kernel's filesystem is not the drive.
      needsKernelWrite: () => !('serviceWorker' in navigator),
      writeKernelFile: async (name, base64) => {
        const all = Array.from(app.shell.widgets('main'));
        const w = all.find((x) => x.sessionContext && x.sessionContext.session && x.sessionContext.session.kernel);
        if (!w) throw new Error('no kernel');
        const code = [
          'import base64',
          `open(${JSON.stringify(name)}, "wb").write(base64.b64decode(${JSON.stringify(base64)}))`,
        ].join(String.fromCharCode(10));
        const reply = await w.sessionContext.session.kernel.requestExecute({
          code,
          silent: true,
          store_history: false,
        }).done;
        if (!reply || reply.content.status !== 'ok') throw new Error('kernel refused the file');
      },
      discardDocuments: async () => {
        for (const w of Array.from(app.shell.widgets('main'))) {
          // Not dirty: closing then never asks "Save your work?".
          try {
            if (w.context && w.context.model) w.context.model.dirty = false;
          } catch {
            /* read-only model */
          }
          try {
            w.close();
          } catch {
            /* already gone */
          }
        }
        await new Promise((r) => setTimeout(r, 50));
      },
      readNotebook: (path) => {
        for (const w of app.shell.widgets('main')) {
          if (w.context && w.context.path === path && w.context.model) return w.context.model.toJSON();
        }
        return null;
      },
    });
    bridge.start();
  }, 250);
}
