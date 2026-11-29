/**
 * Wires the bridge into the real JupyterLite page (loaded as a module from
 * lab/index.html by the Dockerfile). `bridge-config.js` (served by nginx from
 * the APP_ORIGIN env var) sets `window.__PYCARET_APP_ORIGIN__` first.
 *
 * Needs `"exposeAppInBrowser": true` in jupyter-lite.json so `window.jupyterapp`
 * exists. Does nothing when the page is not framed.
 */

import { createHostBridge } from './bridge.js';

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
    createHostBridge({
      win: window,
      parent: window.parent,
      appOrigin,
      contents: app.serviceManager.contents,
      runCommand: (id, args) => app.commands.execute(id, args),
      readNotebook: (path) => {
        for (const w of app.shell.widgets('main')) {
          if (w.context && w.context.path === path && w.context.model) return w.context.model.toJSON();
        }
        return null;
      },
    }).start();
  }, 250);
}
