/* global Office, OfficeRuntime, document */
// Settings panel: the API key and server address go to OfficeRuntime.storage
// (read by functions.js), never into the workbook. The key is write-only here.
(function () {
  var KEY = 'mlflow.apiKey';
  var BASE = 'mlflow.baseUrl';
  var es = false;
  var TEXT = {
    en: {t: 'Connect Excel to an mlflow model.', k: 'API key (predict scope)', b: 'mlflow address', s: 'Save', c: 'Remove key',
      has: 'A key is saved.', none: 'No key saved yet.', ok: 'Saved.', rm: 'Key removed.', bad: 'The address must start with https://',
      n: 'The key stays on this device (add-in storage), never in the workbook. After changing it, edit a formula to recalculate.'},
    es: {t: 'Conecta Excel con un modelo de mlflow.', k: 'Clave de API (permiso predict)', b: 'Dirección de mlflow', s: 'Guardar', c: 'Quitar clave',
      has: 'Hay una clave guardada.', none: 'Aún no hay clave guardada.', ok: 'Guardado.', rm: 'Clave eliminada.', bad: 'La dirección debe empezar por https://',
      n: 'La clave se queda en este equipo (almacén del complemento), nunca en el libro. Si la cambias, edita una fórmula para recalcular.'}
  };
  function $(id) { return document.getElementById(id); }
  function T() { return TEXT[es ? 'es' : 'en']; }
  async function status(prefix) {
    var key = await OfficeRuntime.storage.getItem(KEY);
    var base = await OfficeRuntime.storage.getItem(BASE);
    $('b').value = base || '';
    $('s').textContent = (prefix ? prefix + ' ' : '') + (key ? T().has : T().none);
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
      var base = $('b').value.trim().replace(/\/+$/, '');
      if (base && !/^https:\/\//i.test(base)) { $('s').textContent = T().bad; return; }
      if (key) await OfficeRuntime.storage.setItem(KEY, key);
      if (base) await OfficeRuntime.storage.setItem(BASE, base);
      $('k').value = '';
      await status(T().ok);
    };
    $('clear').onclick = async function () {
      await OfficeRuntime.storage.removeItem(KEY);
      await status(T().rm);
    };
  });
})();
