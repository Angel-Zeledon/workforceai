/**
 * mymlflow for Excel: =MLFLOW.PREDECIR() and =MLFLOW.PREDECIR_PROB().
 *
 * An Office custom-functions add-in (shared runtime). The API key and the
 * server address live in OfficeRuntime.storage (per user and per device),
 * never in the workbook.
 */

/* global CustomFunctions, OfficeRuntime */

var MLFLOW_DEFAULTS = {"baseUrl": "https://labs.mymlflow.com", "endpoint": "", "columns": []};

var MLFLOW_LIMITS = {
  CHUNK_ROWS: 500,
  MAX_ROWS: 5000,
  CACHE_MAX: 3000
};

var MLFLOW_TEXT = {
  en: {
    noEndpoint: 'No endpoint: write the model URL or slug as the first argument.',
    badEndpoint: 'The endpoint must be the model slug (or the address of your own mymlflow server).',
    noRange: 'Select a range with a header row and at least one row of data.',
    badHeaders: 'The header row is empty.',
    tooMany: 'Too many rows (max %max%). Use a smaller range.',
    needKey: 'Missing API key: open the mymlflow task pane and paste it.',
    badKey: 'The API key was rejected: check it in the mymlflow task pane (it needs the predict scope).',
    scope: 'This API key cannot predict: create one with the predict scope.',
    notFound: 'Endpoint not found: check the URL or slug.',
    rate: 'Too many requests. Try again in %s s.',
    server: 'The server failed (%s). Try again in a moment.',
    network: 'Could not reach the server.',
    optOutColumn: 'Not scored: this workspace has an opt-out list and none of the columns holds an email or customer id. Add one, or map the column in mymlflow > Compliance.',
    rejected: 'The model could not score these rows (HTTP %s). Check that the headers and values match the model columns.',
    tooBig: 'Too much data in one call: use a smaller range.',
    noProba: 'This model does not return probabilities.',
    noDecision: 'No action rule: turn on the yes/no decision of this deployment in mymlflow.',
    noClass: 'Class "%s" not found. Options: %s',
    unreadable: 'Unreadable answer from the server.',
    cancelled: 'Cancelled.'
  },
  es: {
    noEndpoint: 'Falta el endpoint: escribe la URL o el slug del modelo como primer argumento.',
    badEndpoint: 'El endpoint debe ser el slug del modelo (o la dirección de tu propio servidor mymlflow).',
    noRange: 'Selecciona un rango con fila de cabeceras y al menos una fila de datos.',
    badHeaders: 'La fila de cabeceras está vacía.',
    tooMany: 'Demasiadas filas (máximo %max%). Usa un rango más pequeño.',
    needKey: 'Falta la clave de API: abre el panel de mymlflow y pégala.',
    badKey: 'La clave de API fue rechazada: revísala en el panel de mymlflow (necesita el permiso predict).',
    scope: 'Esta clave de API no puede predecir: crea una con el permiso predict.',
    notFound: 'Endpoint no encontrado: revisa la URL o el slug.',
    rate: 'Demasiadas peticiones. Reintenta en %s s.',
    server: 'El servidor falló (%s). Reintenta en un momento.',
    network: 'No se pudo conectar con el servidor.',
    optOutColumn: 'Sin puntuar: este espacio tiene una lista de oposición y ninguna columna contiene un correo o un id de cliente. Añade una, o indica la columna en mymlflow > Cumplimiento.',
    rejected: 'El modelo no pudo puntuar estas filas (HTTP %s). Revisa que las cabeceras y los valores coincidan con las columnas del modelo.',
    tooBig: 'Demasiados datos en una llamada: usa un rango más pequeño.',
    noProba: 'Este modelo no devuelve probabilidades.',
    noDecision: 'Sin regla de acción: activa la decisión sí/no de este despliegue en mymlflow.',
    noClass: 'No existe la clase "%s". Opciones: %s',
    unreadable: 'Respuesta ilegible del servidor.',
    cancelled: 'Cancelado.'
  }
};

var MLFLOW_STORE_KEY = 'mlflow.apiKey@';
var MLFLOW_STORE_BASE = 'mlflow.baseUrl';
var MLFLOW_STORE_CACHE = 'mlflow.cache.v1';

// Row cache: lives as long as the add-in runtime and is saved (newest rows
// only) to storage so a reopened workbook does not call the model again.
var mlflowCache = null;

function mlflowLang() {
  var loc = '';
  try { loc = String((typeof Office !== 'undefined' && Office.context && Office.context.displayLanguage) || ''); } catch (e) { loc = ''; }
  return loc.toLowerCase().indexOf('es') === 0 ? 'es' : 'en';
}

function mlflowMsg(id, a, b) {
  var s = MLFLOW_TEXT[mlflowLang()][id] || id;
  s = s.replace('%max%', MLFLOW_LIMITS.MAX_ROWS);
  if (a !== undefined) s = s.replace('%s', a);
  if (b !== undefined) s = s.replace('%s', b);
  return s;
}

function MlflowError(id, a, b) {
  this.message = mlflowMsg(id, a, b);
  this.id = id;
}

async function mlflowStoreGet(name) {
  try {
    var v = await OfficeRuntime.storage.getItem(name);
    return v === null || v === undefined ? '' : String(v);
  } catch (e) {
    return '';
  }
}

async function mlflowLoadCache() {
  if (mlflowCache) return mlflowCache;
  mlflowCache = new Map();
  var raw = await mlflowStoreGet(MLFLOW_STORE_CACHE);
  if (raw) {
    try {
      var list = JSON.parse(raw);
      list.forEach(function (pair) { mlflowCache.set(pair[0], pair[1]); });
    } catch (e) { /* a corrupt cache is just empty */ }
  }
  return mlflowCache;
}

async function mlflowSaveCache() {
  if (!mlflowCache) return;
  var list = Array.from(mlflowCache.entries());
  if (list.length > MLFLOW_LIMITS.CACHE_MAX) {
    list = list.slice(list.length - MLFLOW_LIMITS.CACHE_MAX);
    mlflowCache = new Map(list);
  }
  try { await OfficeRuntime.storage.setItem(MLFLOW_STORE_CACHE, JSON.stringify(list)); } catch (e) { /* best effort */ }
}

function mlflowOrigin(url) {
  var m = /^(https:\/\/[^\/?#]+)/i.exec(String(url || '').trim());
  return m ? m[1].toLowerCase() : '';
}

// Only the model slug, or an address on the configured server, is accepted:
// the key is never sent to a host that a cell names.
function mlflowEndpointUrl(endpoint, base) {
  var e = String(endpoint === undefined || endpoint === null ? '' : endpoint).trim();
  if (!e) e = String(MLFLOW_DEFAULTS.endpoint || '').trim();
  if (!e) throw new MlflowError('noEndpoint');
  if (/^[a-z0-9][a-z0-9-]*$/.test(e)) return base + '/api/v1/deployments/' + e + '/predict';
  var m = /^(https:\/\/[^\/?#]+)(\/api\/v1\/deployments\/[a-z0-9][a-z0-9-]*\/predict)\/?$/i.exec(e);
  if (m && m[1].toLowerCase() === base) return m[1].toLowerCase() + m[2];
  throw new MlflowError('badEndpoint');
}

function mlflowFlat(v) {
  if (!Array.isArray(v)) return [v];
  var out = [];
  v.forEach(function (r) {
    if (Array.isArray(r)) r.forEach(function (c) { out.push(c); }); else out.push(r);
  });
  return out;
}

// -> {headers, rows: [{cells, blank}], withLabel}
function mlflowTable(data, values) {
  var headers, rows, withLabel;
  if (values !== undefined && values !== null) {
    if (!Array.isArray(values)) values = [[values]];
    headers = mlflowFlat(data);
    rows = values;
    withLabel = false;
  } else {
    if (!Array.isArray(data) || data.length < 2 || !Array.isArray(data[0])) throw new MlflowError('noRange');
    headers = data[0];
    rows = data.slice(1);
    withLabel = true;
  }
  if (!headers.some(function (h) { return String(h).trim() !== ''; })) throw new MlflowError('badHeaders');
  if (rows.length > MLFLOW_LIMITS.MAX_ROWS) throw new MlflowError('tooMany');
  var clean = rows.map(function (raw) {
    var row = Array.isArray(raw) ? raw : [raw];
    var cells = headers.map(function (_h, i) { return row[i] === undefined ? null : row[i]; });
    var blank = cells.every(function (c) { return c === null || c === ''; });
    return {cells: cells, blank: blank};
  });
  return {headers: headers.map(function (h) { return String(h); }), rows: clean, withLabel: withLabel};
}

async function mlflowSha(text) {
  var digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest)).map(function (b) {
    return (b < 16 ? '0' : '') + b.toString(16);
  }).join('');
}

// Cached answers belong to whoever holds the key: another key (or none) never reads them.
async function mlflowFingerprint(apiKey) {
  return apiKey ? (await mlflowSha('k|' + apiKey)).slice(0, 16) : 'anon';
}

async function mlflowRowKey(url, headers, cells, fp) {
  return 'mlf:' + (await mlflowSha(fp + '|' + url + '|' + JSON.stringify(headers) + '|' + JSON.stringify(cells)));
}

// Cells never show server text or exception text: only these fixed messages.
async function mlflowHttpError(res, hadKey) {
  if (res.status === 401) return new MlflowError(hadKey ? 'badKey' : 'needKey');
  if (res.status === 403) return new MlflowError('scope');
  if (res.status === 404) return new MlflowError('notFound');
  if (res.status === 413) return new MlflowError('tooBig');
  if (res.status === 429) {
    var wait = String(res.headers.get('Retry-After') || '60').replace(/[^0-9]/g, '') || '60';
    return new MlflowError('rate', wait);
  }
  if (res.status >= 500) return new MlflowError('server', res.status);
  if (res.status === 422) {
    try {
      var body = await res.clone().json();
      if (body && body.code === 'opt_out_no_identity_column') return new MlflowError('optOutColumn');
    } catch (e) { /* fall through to the generic message */ }
  }
  return new MlflowError('rejected', res.status);
}

async function mlflowFetchRows(url, headers, pending, apiKey, cache, signal) {
  var out = {};
  var failure = null;
  function fail(chunk, err) { chunk.forEach(function (p) { out[p.key] = {e: err.message}; }); }
  for (var i = 0; i < pending.length; i += MLFLOW_LIMITS.CHUNK_ROWS) {
    var chunk = pending.slice(i, i + MLFLOW_LIMITS.CHUNK_ROWS);
    if (failure) { fail(chunk, failure); continue; }
    if (signal && signal.cancelled) { fail(chunk, new MlflowError('cancelled')); continue; }
    var h = {'Content-Type': 'application/json'};
    if (apiKey) h['X-API-Key'] = apiKey;
    var res;
    try {
      // No cookies: the key travels in a header and the server allows any origin without credentials.
      res = await fetch(url, {
        method: 'POST',
        headers: h,
        credentials: 'omit',
        body: JSON.stringify({columns: headers, values: chunk.map(function (p) { return p.cells; })})
      });
    } catch (e) {
      failure = new MlflowError('network');
      fail(chunk, failure);
      continue;
    }
    if (!res.ok) { failure = await mlflowHttpError(res, !!apiKey); fail(chunk, failure); continue; }
    var body = null;
    try { body = await res.json(); } catch (e2) { body = null; }
    var preds = body && body.predictions;
    if (!Array.isArray(preds) || preds.length !== chunk.length) {
      failure = new MlflowError('unreadable');
      fail(chunk, failure);
      continue;
    }
    chunk.forEach(function (p, idx) {
      var d = preds[idx].decision;
      var item = {p: preds[idx].prediction, pr: preds[idx].probabilities || null, d: d === undefined ? null : d, t: Date.now()};
      out[p.key] = item;
      cache.set(p.key, item);
    });
  }
  return out;
}

// The yes/no follows the deployment's action rule, which can change: older answers are asked again.
var MLFLOW_DECISION_MAX_AGE_MS = 600000;

async function mlflowPredictRows(endpoint, table, signal, maxAgeMs) {
  var base = mlflowOrigin(await mlflowStoreGet(MLFLOW_STORE_BASE)) || mlflowOrigin(MLFLOW_DEFAULTS.baseUrl) || 'https://labs.mymlflow.com';
  var apiKey = await mlflowStoreGet(MLFLOW_STORE_KEY + base);
  var url = mlflowEndpointUrl(endpoint, base);
  var fp = await mlflowFingerprint(apiKey);
  var cache = await mlflowLoadCache();
  var keyed = [];
  for (var i = 0; i < table.rows.length; i++) {
    var r = table.rows[i];
    keyed.push({cells: r.cells, blank: r.blank, key: r.blank ? null : await mlflowRowKey(url, table.headers, r.cells, fp)});
  }
  var results = {};
  var pending = [];
  var seen = {};
  keyed.forEach(function (r) {
    if (!r.key || seen[r.key]) return;
    seen[r.key] = true;
    var hit = cache.has(r.key) ? cache.get(r.key) : null;
    var fresh = hit && (!maxAgeMs || (hit.t && Date.now() - hit.t <= maxAgeMs));
    if (fresh) results[r.key] = hit;
    else pending.push({key: r.key, cells: r.cells});
  });
  if (pending.length) {
    var got = await mlflowFetchRows(url, table.headers, pending, apiKey, cache, signal);
    Object.keys(got).forEach(function (k) { results[k] = got[k]; });
    await mlflowSaveCache();
  }
  return keyed.map(function (r) { return r.blank ? {blank: true} : results[r.key]; });
}

function mlflowShape(table, label, results, pick) {
  var out = [];
  if (table.withLabel) out.push([label]);
  results.forEach(function (r) {
    if (r.blank) out.push(['']);
    else if (r.e) out.push(['ERROR: ' + r.e]);
    else out.push([pick(r)]);
  });
  return out;
}

async function mlflowGuard(fn) {
  try {
    return await fn();
  } catch (e) {
    return [['ERROR: ' + (e instanceof MlflowError ? e.message : mlflowMsg('server', 'internal'))]];
  }
}

/**
 * Predicts with a deployed mymlflow model.
 * @customfunction PREDECIR
 * @param {string} endpoint Model URL (.../predict) or slug.
 * @param {any[][]} data Range with a header row, or just the header cells.
 * @param {any[][]} [values] The rows, when data holds only the headers.
 * @param {CustomFunctions.CancelableInvocation} invocation
 * @returns {any[][]} The predicted values.
 */
async function PREDECIR(endpoint, data, values, invocation) {
  var signal = {cancelled: false};
  if (invocation) invocation.onCanceled = function () { signal.cancelled = true; };
  return mlflowGuard(async function () {
    var table = mlflowTable(data, values);
    var results = await mlflowPredictRows(endpoint, table, signal);
    return mlflowShape(table, 'prediccion', results, function (r) { return r.p; });
  });
}

/**
 * Probability of a class from a deployed mymlflow classifier (without a class,
 * the confidence in the predicted class).
 * @customfunction PREDECIR_PROB
 * @param {string} endpoint Model URL (.../predict) or slug.
 * @param {any[][]} data Range with a header row, or just the header cells.
 * @param {any[][]} [values] The rows, when data holds only the headers; with a full range, the class name.
 * @param {string} [className] The class whose probability you want.
 * @param {CustomFunctions.CancelableInvocation} invocation
 * @returns {any[][]} The probabilities, between 0 and 1.
 */
async function PREDECIR_PROB(endpoint, data, values, className, invocation) {
  var signal = {cancelled: false};
  if (invocation) invocation.onCanceled = function () { signal.cancelled = true; };
  return mlflowGuard(async function () {
    var cls;
    var vals;
    // Excel hands a single cell to a range parameter as a 1x1 matrix, so a
    // full range (header row + data) followed by one cell means "the class".
    if (Array.isArray(data) && data.length >= 2) {
      vals = undefined;
      cls = Array.isArray(values) ? (values[0] || [])[0] : values;
      if (cls === undefined || cls === null || cls === '') cls = className;
    } else {
      vals = values;
      cls = className;
    }
    var table = mlflowTable(data, vals);
    var results = await mlflowPredictRows(endpoint, table, signal);
    var wanted = (cls === undefined || cls === null || cls === '' || typeof cls === 'object') ? null : String(cls);
    return mlflowShape(table, 'prob', results, function (r) {
      if (!r.pr) return 'ERROR: ' + mlflowMsg('noProba');
      var names = Object.keys(r.pr);
      if (wanted === null) {
        var best = 0;
        names.forEach(function (n) { if (r.pr[n] > best) best = r.pr[n]; });
        return best;
      }
      var hit = names.filter(function (n) { return n.toLowerCase() === wanted.toLowerCase(); })[0];
      if (hit === undefined) return 'ERROR: ' + mlflowMsg('noClass', wanted, names.join(', '));
      return r.pr[hit];
    });
  });
}

/**
 * Yes/no from the deployment's action rule (the cut-off saved in mymlflow), the
 * same answer the API, batch files and scheduled lists give.
 * @customfunction PREDECIR_DECISION
 * @param {string} endpoint Model URL (.../predict) or slug.
 * @param {any[][]} data Range with a header row, or just the header cells.
 * @param {any[][]} [values] The rows, when data holds only the headers.
 * @param {CustomFunctions.CancelableInvocation} invocation
 * @returns {any[][]} yes or no for each row.
 */
async function PREDECIR_DECISION(endpoint, data, values, invocation) {
  var signal = {cancelled: false};
  if (invocation) invocation.onCanceled = function () { signal.cancelled = true; };
  return mlflowGuard(async function () {
    var table = mlflowTable(data, values);
    var results = await mlflowPredictRows(endpoint, table, signal, MLFLOW_DECISION_MAX_AGE_MS);
    return mlflowShape(table, 'decision', results, function (r) {
      if (r.d === null || r.d === undefined) return 'ERROR: ' + mlflowMsg('noDecision');
      return r.d;
    });
  });
}

if (typeof CustomFunctions !== 'undefined') {
  CustomFunctions.associate('PREDECIR', PREDECIR);
  CustomFunctions.associate('PREDECIR_PROB', PREDECIR_PROB);
  CustomFunctions.associate('PREDECIR_DECISION', PREDECIR_DECISION);
}
