/* global Office, OfficeRuntime, document */
// Settings panel: the API key and server address go to OfficeRuntime.storage
// (read by functions.js), never into the workbook. The key is write-only here.
// Filled in by the server with its own address when the file is served.
var MLFLOW_DEFAULT_BASE = "https://labs.mymlflow.com";
(function () {
  var KEY = 'mlflow.apiKey@';
  var BASE = 'mlflow.baseUrl';
  var es = false;
  var TEXT = {
    en: {t: 'Connect Excel to a mymlflow model.', k: 'API key (predict scope)', b: 'mymlflow address', s: 'Save', c: 'Remove key',
      has: 'A key is saved.', none: 'No key saved yet.', ok: 'Saved.', rm: 'Key removed.', bad: 'The address must start with https://',
      other: 'This is not the address the add-in came from: do not paste a key for a server you do not trust.',
      n: 'The key stays on this device (add-in storage), for that address only, never in the workbook. After changing it, edit a formula to recalculate.'},
    es: {t: 'Conecta Excel con un modelo de mymlflow.', k: 'Clave de API (permiso predict)', b: 'Dirección de mymlflow', s: 'Guardar', c: 'Quitar clave',
      has: 'Hay una clave guardada.', none: 'Aún no hay clave guardada.', ok: 'Guardado.', rm: 'Clave eliminada.', bad: 'La dirección debe empezar por https://',
      other: 'Esta no es la dirección de la que viene el complemento: no pegues una clave de un servidor en el que no confíes.',
      n: 'La clave se queda en este equipo (almacén del complemento), solo para esa dirección, nunca en el libro. Si la cambias, edita una fórmula para recalcular.'}
  };
  function $(id) { return document.getElementById(id); }
  function T() { return TEXT[es ? 'es' : 'en']; }
  function origin(url) {
    var m = /^(https:\/\/[^\/?#]+)/i.exec(String(url || '').trim());
    return m ? m[1].toLowerCase() : '';
  }
  // The server the add-in talks to; the key is saved for it and for nothing else.
  async function currentBase() {
    return origin(await OfficeRuntime.storage.getItem(BASE)) || origin(MLFLOW_DEFAULT_BASE);
  }
  async function status(prefix) {
    var base = await currentBase();
    var key = await OfficeRuntime.storage.getItem(KEY + base);
    $('b').value = base;
    $('s').textContent = (prefix ? prefix + ' ' : '') + (key ? T().has : T().none) +
      ' (' + base.replace(/^https:\/\//, '') + ')' + (base === origin(MLFLOW_DEFAULT_BASE) ? '' : ' ' + T().other);
  }
  function paint() {
    $('t').textContent = T().t; $('lk').textContent = T().k; $('lb').textContent = T().b;
    $('save').textContent = T().s; $('clear').textContent = T().c; $('n').textContent = T().n;
    document.documentElement.lang = es ? 'es' : 'en';
  }
  Office.onReady(function () {
    es = String((Office.context && Office.context.displayLanguage) || '').toLowerCase().indexOf('es') === 0;
    paint();
    status('');
    $('save').onclick = async function () {
      var key = $('k').value.trim();
      var typed = $('b').value.trim();
      if (typed && !origin(typed)) { $('s').textContent = T().bad; return; }
      if (typed) await OfficeRuntime.storage.setItem(BASE, origin(typed));
      var base = await currentBase();
      if (key) await OfficeRuntime.storage.setItem(KEY + base, key);
      $('k').value = '';
      await status(T().ok);
    };
    $('clear').onclick = async function () {
      await OfficeRuntime.storage.removeItem(KEY + (await currentBase()));
      await status(T().rm);
    };
  });
})();
