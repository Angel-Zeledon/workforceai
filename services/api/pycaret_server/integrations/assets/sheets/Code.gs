/**
 * mymlflow for Google Sheets: =PREDECIR(), =PREDECIR_PROB() and =PREDECIR_DECISION().
 *
 * Install: Extensions > Apps Script, replace the content of Code.gs with this
 * file, save, reload the sheet, then mymlflow > API key to paste your key.
 * Your key is stored in your own user properties for this script (never in the sheet), and is only ever sent to your mymlflow server.
 */

// Filled in by mymlflow for the deployment you copied this from.
var MLFLOW_DEFAULTS = {"baseUrl": "https://labs.mymlflow.com", "endpoint": "", "columns": []};

// Custom functions may run 30 s at most and share UrlFetch quotas, so work
// is cut in chunks and stops early (the finished rows stay cached).
var MLFLOW_LIMITS = {
  CHUNK_ROWS: 500,
  MAX_ROWS: 5000,
  BUDGET_MS: 24000,
  CACHE_SECONDS: 21600,
  // The yes/no follows the deployment's action rule, which can change: older answers are asked again.
  DECISION_MAX_AGE_MS: 600000,
  CACHE_BATCH: 100
};

var MLFLOW_TEXT = {
  en: {
    noEndpoint: 'No endpoint: write the model URL or slug as the first argument.',
    badEndpoint: 'The endpoint must be the model slug (or the address of your own mymlflow server).',
    noRange: 'Select a range with a header row and at least one row of data.',
    badHeaders: 'The header row is empty.',
    tooMany: 'Too many rows (max %max%). Use a smaller range.',
    needKey: 'Missing API key: open the mymlflow menu > API key.',
    badKey: 'The API key was rejected: check it in mymlflow > API key (it needs the predict scope).',
    scope: 'This API key cannot predict: create one with the predict scope.',
    notFound: 'Endpoint not found: check the URL or slug.',
    rate: 'Too many requests. Try again in %s s.',
    server: 'The server failed (%s). Try again in a moment.',
    timeout: 'Out of time (30 s limit): recalculate to finish; done rows are cached.',
    network: 'Could not reach the server.',
    optOutColumn: 'Not scored: this workspace has an opt-out list and none of the columns holds an email or customer id. Add one, or map the column in mymlflow > Compliance.',
    rejected: 'The model could not score these rows (HTTP %s). Check that the headers and values match the model columns.',
    tooBig: 'Too much data in one call: use a smaller range.',
    otherHost: 'This address is not the one this script came from. Do not paste a key for a server you do not trust.',
    noProba: 'This model does not return probabilities.',
    noDecision: 'No action rule: turn on the yes/no decision of this deployment in mymlflow.',
    noClass: 'Class "%s" not found. Options: %s',
    unreadable: 'Unreadable answer from the server.'
  },
  es: {
    noEndpoint: 'Falta el endpoint: escribe la URL o el slug del modelo como primer argumento.',
    badEndpoint: 'El endpoint debe ser el slug del modelo (o la dirección de tu propio servidor mymlflow).',
    noRange: 'Selecciona un rango con fila de cabeceras y al menos una fila de datos.',
    badHeaders: 'La fila de cabeceras está vacía.',
    tooMany: 'Demasiadas filas (máximo %max%). Usa un rango más pequeño.',
    needKey: 'Falta la clave de API: abre el menú mymlflow > Clave de API.',
    badKey: 'La clave de API fue rechazada: revísala en mymlflow > Clave de API (necesita el permiso predict).',
    scope: 'Esta clave de API no puede predecir: crea una con el permiso predict.',
    notFound: 'Endpoint no encontrado: revisa la URL o el slug.',
    rate: 'Demasiadas peticiones. Reintenta en %s s.',
    server: 'El servidor falló (%s). Reintenta en un momento.',
    timeout: 'Se acabó el tiempo (límite de 30 s): recalcula para terminar; las filas hechas están en caché.',
    network: 'No se pudo conectar con el servidor.',
    optOutColumn: 'Sin puntuar: este espacio tiene una lista de oposición y ninguna columna contiene un correo o un id de cliente. Añade una, o indica la columna en mymlflow > Cumplimiento.',
    rejected: 'El modelo no pudo puntuar estas filas (HTTP %s). Revisa que las cabeceras y los valores coincidan con las columnas del modelo.',
    tooBig: 'Demasiados datos en una llamada: usa un rango más pequeño.',
    otherHost: 'Esta dirección no es la de la que viene este script. No pegues una clave de un servidor en el que no confíes.',
    noProba: 'Este modelo no devuelve probabilidades.',
    noDecision: 'Sin regla de acción: activa la decisión sí/no de este despliegue en mymlflow.',
    noClass: 'No existe la clase "%s". Opciones: %s',
    unreadable: 'Respuesta ilegible del servidor.'
  }
};

var MLFLOW_PROP_KEY = 'MLFLOW_API_KEY@';
var MLFLOW_PROP_BASE = 'MLFLOW_BASE_URL';

function mlflowLang_() {
  var loc = '';
  try { loc = String(Session.getActiveUserLocale() || ''); } catch (e) { loc = ''; }
  return loc.toLowerCase().indexOf('es') === 0 ? 'es' : 'en';
}

function mlflowMsg_(id, a, b) {
  var s = MLFLOW_TEXT[mlflowLang_()][id] || id;
  s = s.replace('%max%', MLFLOW_LIMITS.MAX_ROWS);
  if (a !== undefined) s = s.replace('%s', a);
  if (b !== undefined) s = s.replace('%s', b);
  return s;
}

function MlflowError_(id, a, b) {
  this.message = mlflowMsg_(id, a, b);
  this.id = id;
}

function mlflowOrigin_(url) {
  var m = /^(https:\/\/[^\/?#]+)/i.exec(String(url || '').trim());
  return m ? m[1].toLowerCase() : '';
}

// The server this sheet talks to, and the key saved for exactly that server:
// a key is never sent anywhere else, whatever a formula says.
function mlflowProps_() {
  var user = PropertiesService.getUserProperties();
  var base = mlflowOrigin_(user.getProperty(MLFLOW_PROP_BASE)) || mlflowOrigin_(MLFLOW_DEFAULTS.baseUrl) || 'https://labs.mymlflow.com';
  return {key: user.getProperty(MLFLOW_PROP_KEY + base) || '', base: base};
}

// Only the model slug, or an address on the configured server, is accepted.
function mlflowEndpointUrl_(endpoint, base) {
  var e = String(endpoint === undefined || endpoint === null ? '' : endpoint).trim();
  if (!e) e = String(MLFLOW_DEFAULTS.endpoint || '').trim();
  if (!e) throw new MlflowError_('noEndpoint');
  if (/^[a-z0-9][a-z0-9-]*$/.test(e)) return base + '/api/v1/deployments/' + e + '/predict';
  var m = /^(https:\/\/[^\/?#]+)(\/api\/v1\/deployments\/[a-z0-9][a-z0-9-]*\/predict)\/?$/i.exec(e);
  if (m && m[1].toLowerCase() === base) return m[1].toLowerCase() + m[2];
  throw new MlflowError_('badEndpoint');
}

function mlflowFlat_(v) {
  if (!Array.isArray(v)) return [v];
  var out = [];
  for (var i = 0; i < v.length; i++) {
    var r = v[i];
    if (Array.isArray(r)) { for (var j = 0; j < r.length; j++) out.push(r[j]); } else { out.push(r); }
  }
  return out;
}

function mlflowCell_(v) {
  if (v instanceof Date) return v.toISOString();
  if (v === undefined) return null;
  return v;
}

// -> {headers: [...], rows: [{cells, blank}], withLabel: bool}
function mlflowTable_(data, values) {
  var headers, rows, withLabel;
  if (values !== undefined) {
    if (!Array.isArray(values)) values = [[values]];
    headers = mlflowFlat_(data);
    rows = values;
    withLabel = false;
  } else {
    if (!Array.isArray(data) || data.length < 2 || !Array.isArray(data[0])) throw new MlflowError_('noRange');
    headers = data[0];
    rows = data.slice(1);
    withLabel = true;
  }
  var any = false;
  for (var i = 0; i < headers.length; i++) { if (String(headers[i]).trim() !== '') any = true; }
  if (!any) throw new MlflowError_('badHeaders');
  if (rows.length > MLFLOW_LIMITS.MAX_ROWS) throw new MlflowError_('tooMany');
  var clean = [];
  for (var r = 0; r < rows.length; r++) {
    var row = Array.isArray(rows[r]) ? rows[r] : [rows[r]];
    var cells = [];
    var blank = true;
    for (var c = 0; c < headers.length; c++) {
      var cell = mlflowCell_(row[c]);
      if (cell !== null && cell !== '') blank = false;
      cells.push(cell);
    }
    clean.push({cells: cells, blank: blank});
  }
  return {headers: headers.map(function (h) { return String(h); }), rows: clean, withLabel: withLabel};
}

function mlflowHex_(bytes) {
  var s = '';
  for (var i = 0; i < bytes.length; i++) {
    var b = (bytes[i] + 256) % 256;
    s += (b < 16 ? '0' : '') + b.toString(16);
  }
  return s;
}

// Cached answers belong to whoever holds the key: a different key (or none) never reads them.
function mlflowFingerprint_(apiKey) {
  if (!apiKey) return 'anon';
  var d = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, 'k|' + apiKey, Utilities.Charset.UTF_8);
  return mlflowHex_(d).slice(0, 16);
}

function mlflowRowKey_(url, headers, cells, fp) {
  var raw = fp + '|' + url + '|' + JSON.stringify(headers) + '|' + JSON.stringify(cells);
  var digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, raw, Utilities.Charset.UTF_8);
  return 'mlf:' + mlflowHex_(digest);
}

function mlflowCacheGet_(cache, keys) {
  var found = {};
  for (var i = 0; i < keys.length; i += MLFLOW_LIMITS.CACHE_BATCH) {
    var part = cache.getAll(keys.slice(i, i + MLFLOW_LIMITS.CACHE_BATCH));
    for (var k in part) {
      if (Object.prototype.hasOwnProperty.call(part, k) && part[k]) {
        try { found[k] = JSON.parse(part[k]); } catch (e) { /* ignore a corrupt entry */ }
      }
    }
  }
  return found;
}

function mlflowCachePut_(cache, entries) {
  var keys = Object.keys(entries);
  for (var i = 0; i < keys.length; i += MLFLOW_LIMITS.CACHE_BATCH) {
    var batch = {};
    keys.slice(i, i + MLFLOW_LIMITS.CACHE_BATCH).forEach(function (k) { batch[k] = JSON.stringify(entries[k]); });
    try { cache.putAll(batch, MLFLOW_LIMITS.CACHE_SECONDS); } catch (e) { /* the cache is best effort */ }
  }
}

// Cells never show server text or exception text: only these fixed messages.
function mlflowHttpError_(res, hadKey) {
  var code = res.getResponseCode();
  if (code === 401) return new MlflowError_(hadKey ? 'badKey' : 'needKey');
  if (code === 403) return new MlflowError_('scope');
  if (code === 404) return new MlflowError_('notFound');
  if (code === 413) return new MlflowError_('tooBig');
  if (code === 429) {
    var h = res.getHeaders ? res.getHeaders() : {};
    var wait = String(h['Retry-After'] || h['retry-after'] || '60').replace(/[^0-9]/g, '') || '60';
    return new MlflowError_('rate', wait);
  }
  if (code >= 500) return new MlflowError_('server', code);
  if (code === 422) {
    try {
      if (JSON.parse(res.getContentText()).code === 'opt_out_no_identity_column') return new MlflowError_('optOutColumn');
    } catch (e) { /* fall through to the generic message */ }
  }
  return new MlflowError_('rejected', code);
}

// Predict the unique, uncached rows. Returns {key: {p, pr} | {e}}.
function mlflowFetchRows_(url, headers, pending, apiKey, started, cache) {
  var out = {};
  var failure = null;
  function fail(chunk, err) {
    chunk.forEach(function (p) { out[p.key] = {e: err.message}; });
  }
  for (var i = 0; i < pending.length; i += MLFLOW_LIMITS.CHUNK_ROWS) {
    var chunk = pending.slice(i, i + MLFLOW_LIMITS.CHUNK_ROWS);
    if (failure) { fail(chunk, failure); continue; }
    if (Date.now() - started > MLFLOW_LIMITS.BUDGET_MS) { fail(chunk, new MlflowError_('timeout')); continue; }
    var opts = {
      method: 'post',
      contentType: 'application/json',
      payload: JSON.stringify({columns: headers, values: chunk.map(function (p) { return p.cells; })}),
      muteHttpExceptions: true,
      headers: apiKey ? {'X-API-Key': apiKey} : {}
    };
    var res;
    try {
      res = UrlFetchApp.fetch(url, opts);
    } catch (e) {
      failure = new MlflowError_('network');
      fail(chunk, failure);
      continue;
    }
    if (res.getResponseCode() !== 200) {
      failure = mlflowHttpError_(res, !!apiKey);
      fail(chunk, failure);
      continue;
    }
    var body;
    try { body = JSON.parse(res.getContentText()); } catch (e2) { body = null; }
    var preds = body && body.predictions;
    if (!Array.isArray(preds) || preds.length !== chunk.length) {
      failure = new MlflowError_('unreadable');
      fail(chunk, failure);
      continue;
    }
    var fresh = {};
    chunk.forEach(function (p, idx) {
      var d = preds[idx].decision;
      var item = {p: preds[idx].prediction, pr: preds[idx].probabilities || null, d: d === undefined ? null : d, t: Date.now()};
      out[p.key] = item;
      fresh[p.key] = item;
    });
    mlflowCachePut_(cache, fresh);
  }
  return out;
}

// One result per data row: {p, pr} | {e} | {blank: true}.
function mlflowPredictRows_(endpoint, table, maxAgeMs) {
  var started = Date.now();
  var props = mlflowProps_();
  var url = mlflowEndpointUrl_(endpoint, props.base);
  var fp = mlflowFingerprint_(props.key);
  var cache = CacheService.getUserCache();
  var keyed = table.rows.map(function (r) {
    return {cells: r.cells, blank: r.blank, key: r.blank ? null : mlflowRowKey_(url, table.headers, r.cells, fp)};
  });
  var keys = [];
  var firstCells = {};
  keyed.forEach(function (r) {
    if (r.key && !firstCells[r.key]) { firstCells[r.key] = r.cells; keys.push(r.key); }
  });
  var results = mlflowCacheGet_(cache, keys);
  if (maxAgeMs) {
    Object.keys(results).forEach(function (k) {
      var hit = results[k];
      if (!hit || !hit.t || Date.now() - hit.t > maxAgeMs) delete results[k];
    });
  }
  var pending = keys.filter(function (k) { return !results[k]; })
    .map(function (k) { return {key: k, cells: firstCells[k]}; });
  if (pending.length) {
    var got = mlflowFetchRows_(url, table.headers, pending, props.key, started, cache);
    Object.keys(got).forEach(function (k) { results[k] = got[k]; });
  }
  return keyed.map(function (r) { return r.blank ? {blank: true} : results[r.key]; });
}

function mlflowGuard_(fn) {
  try {
    return fn();
  } catch (e) {
    return [['ERROR: ' + (e instanceof MlflowError_ ? e.message : mlflowMsg_('server', 'internal'))]];
  }
}

function mlflowShape_(table, label, results, pick) {
  var out = [];
  if (table.withLabel) out.push([label]);
  results.forEach(function (r) {
    if (r.blank) out.push(['']);
    else if (r.e) out.push(['ERROR: ' + r.e]);
    else out.push([pick(r)]);
  });
  return out;
}

/**
 * Predicts with a deployed mymlflow model.
 *
 * With one range (headers in its first row) the answer has the same height as
 * the range, so you can write it next to your data. With a header range and a
 * separate values range, only the predictions come back.
 *
 * @param {string} endpoint Model URL (.../predict) or slug.
 * @param {A1:D10} data Range with a header row, or just the header cells.
 * @param {A2:D10} values Optional: the rows when data holds only the headers.
 * @return The predicted values.
 * @customfunction
 */
function PREDECIR(endpoint, data, values) {
  return mlflowGuard_(function () {
    var table = mlflowTable_(data, values);
    var results = mlflowPredictRows_(endpoint, table);
    return mlflowShape_(table, 'prediccion', results, function (r) { return r.p; });
  });
}

/**
 * Probability of a class from a deployed mymlflow classifier. Without a class it
 * is the confidence in the predicted class.
 *
 * @param {string} endpoint Model URL (.../predict) or slug.
 * @param {A1:D10} data Range with a header row, or just the header cells.
 * @param {A2:D10} values Optional: the rows when data holds only the headers.
 * @param {string} className Optional: the class whose probability you want.
 * @return The probabilities, between 0 and 1.
 * @customfunction
 */
function PREDECIR_PROB(endpoint, data, values, className) {
  return mlflowGuard_(function () {
    var cls;
    var vals;
    if (Array.isArray(values)) { vals = values; cls = className; } else { vals = undefined; cls = values; }
    var table = mlflowTable_(data, vals);
    var results = mlflowPredictRows_(endpoint, table);
    var wanted = (cls === undefined || cls === null || cls === '') ? null : String(cls);
    return mlflowShape_(table, 'prob', results, function (r) {
      if (!r.pr) return 'ERROR: ' + mlflowMsg_('noProba');
      var names = Object.keys(r.pr);
      if (wanted === null) {
        var best = 0;
        names.forEach(function (n) { if (r.pr[n] > best) best = r.pr[n]; });
        return best;
      }
      var hit = names.filter(function (n) { return n.toLowerCase() === wanted.toLowerCase(); })[0];
      if (hit === undefined) return 'ERROR: ' + mlflowMsg_('noClass', wanted, names.join(', '));
      return r.pr[hit];
    });
  });
}

/**
 * Yes/no from the deployment's action rule (the cut-off saved in mymlflow), the
 * same answer the API, batch files and scheduled lists give.
 *
 * @param {string} endpoint Model URL (.../predict) or slug.
 * @param {A1:D10} data Range with a header row, or just the header cells.
 * @param {A2:D10} values Optional: the rows when data holds only the headers.
 * @return yes or no for each row.
 * @customfunction
 */
function PREDECIR_DECISION(endpoint, data, values) {
  return mlflowGuard_(function () {
    var table = mlflowTable_(data, values);
    var results = mlflowPredictRows_(endpoint, table, MLFLOW_LIMITS.DECISION_MAX_AGE_MS);
    return mlflowShape_(table, 'decision', results, function (r) {
      if (r.d === null || r.d === undefined) return 'ERROR: ' + mlflowMsg_('noDecision');
      return r.d;
    });
  });
}

// ---- settings sidebar ------------------------------------------------------

function onOpen() {
  SpreadsheetApp.getUi().createMenu('mymlflow')
    .addItem(mlflowLang_() === 'es' ? 'Clave de API' : 'API key', 'mlflowShowSidebar')
    .addToUi();
}

function mlflowShowSidebar() {
  var html = HtmlService.createHtmlOutput(MLFLOW_SIDEBAR_HTML.replace(/%LANG%/g, mlflowLang_()))
    .setTitle('mymlflow');
  SpreadsheetApp.getUi().showSidebar(html);
}

// The key is only ever written: the sidebar learns whether one exists, never its value.
function mlflowSettingsStatus() {
  var p = mlflowProps_();
  var home = mlflowOrigin_(MLFLOW_DEFAULTS.baseUrl);
  return {hasKey: !!p.key, base: p.base, host: p.base.replace(/^https:\/\//, ''), isDefault: p.base === home, endpoint: MLFLOW_DEFAULTS.endpoint};
}

function mlflowSaveSettings(apiKey, baseUrl) {
  var user = PropertiesService.getUserProperties();
  var typed = String(baseUrl || '').trim();
  if (typed) {
    var origin = mlflowOrigin_(typed);
    if (!origin) throw new Error('https://');
    user.setProperty(MLFLOW_PROP_BASE, origin);
  }
  var key = String(apiKey || '').trim();
  // The key is saved for the server shown in the sidebar, nowhere else.
  if (key) user.setProperty(MLFLOW_PROP_KEY + mlflowProps_().base, key);
  return mlflowSettingsStatus();
}

function mlflowClearKey() {
  PropertiesService.getUserProperties().deleteProperty(MLFLOW_PROP_KEY + mlflowProps_().base);
  return mlflowSettingsStatus();
}

var MLFLOW_SIDEBAR_HTML = '<!doctype html><html><head><base target="_top"><style>' +
  'body{font-family:Arial,sans-serif;font-size:13px;margin:14px;color:#222}' +
  'label{display:block;margin:12px 0 4px;font-weight:600}' +
  'input{width:100%;box-sizing:border-box;padding:7px;border:1px solid #bbb;border-radius:6px}' +
  'button{margin:12px 6px 0 0;padding:7px 12px;border-radius:6px;border:1px solid #888;background:#fff;cursor:pointer}' +
  'button.p{background:#2563eb;color:#fff;border-color:#2563eb}' +
  '#s{margin-top:12px;color:#555}small{color:#666}' +
  '</style></head><body>' +
  '<div id="t"></div>' +
  '<label id="lk"></label><input id="k" type="password" autocomplete="off" placeholder="pck_...">' +
  '<label id="lb"></label><input id="b" type="text" placeholder="https://labs.mymlflow.com">' +
  '<button class="p" id="save"></button><button id="clear"></button>' +
  '<p id="s"></p><p><small id="n"></small></p>' +
  '<script>' +
  'var ES="%LANG%"==="es";' +
  'var T=ES?{t:"Conecta tus hojas con un modelo de mymlflow.",k:"Clave de API (permiso predict)",b:"Dirección de mymlflow",s:"Guardar",c:"Quitar clave",' +
  'has:"Hay una clave guardada.",none:"Aún no hay clave guardada.",ok:"Guardado.",rm:"Clave eliminada.",' +
  'other:"Esta no es la dirección de la que viene el script: no pegues una clave de un servidor en el que no confíes.",' +
  'n:"La clave se guarda en tus propiedades de usuario del script, para esa dirección y ninguna otra, nunca en la hoja. Si la cambias, edita una fórmula para recalcular."}:' +
  '{t:"Connect your sheets to a mymlflow model.",k:"API key (predict scope)",b:"mymlflow address",s:"Save",c:"Remove key",' +
  'has:"A key is saved.",none:"No key saved yet.",ok:"Saved.",rm:"Key removed.",' +
  'other:"This is not the address the script came from: do not paste a key for a server you do not trust.",' +
  'n:"The key is kept in your own script user properties, for that address only, never in the sheet. After changing it, edit a formula to recalculate."};' +
  'function $(i){return document.getElementById(i)}' +
  '$("t").textContent=T.t;$("lk").textContent=T.k;$("lb").textContent=T.b;$("save").textContent=T.s;$("clear").textContent=T.c;$("n").textContent=T.n;' +
  'function show(st,m){$("s").textContent=(m?m+" ":"")+(st.hasKey?T.has:T.none)+" ("+st.host+")"+(st.isDefault?"":" "+T.other);$("b").value=st.base||"";}' +
  'google.script.run.withSuccessHandler(function(st){show(st)}).mlflowSettingsStatus();' +
  '$("save").onclick=function(){google.script.run.withSuccessHandler(function(st){$("k").value="";show(st,T.ok)})' +
  '.withFailureHandler(function(e){$("s").textContent=e.message}).mlflowSaveSettings($("k").value,$("b").value)};' +
  '$("clear").onclick=function(){google.script.run.withSuccessHandler(function(st){show(st,T.rm)}).mlflowClearKey()};' +
  '</script></body></html>';
