/**
 * Complemento de Gmail de mymlflow Oficinas (panel lateral).
 *
 * Reglas que este archivo respeta:
 *  - La identidad es el token de identidad de Google de la persona (ScriptApp.getIdentityToken()); no hay claves ni
 *    contraseñas aquí. La plataforma lo verifica contra Google y lo liga al dominio y a una persona de la empresa.
 *  - NUNCA envía correo: solo GmailApp.createDraftReply (un borrador que la persona revisa y envía). No se pide ningún
 *    permiso de envío (ver appsscript.json) y la plataforma no tiene ninguna ruta de envío.
 *  - Todo lo demás (permisos, reglas, presupuestos, DLP, auditoría) lo decide el servidor.
 *
 * Antes de publicar, cambia BASE y ORG (docs/runbooks/slack-y-gmail.md).
 */
var BASE = 'https://TU-DOMINIO-DE-LA-PLATAFORMA/api/v1';
var ORG = 'ID-DE-TU-ORGANIZACION';

function call_(op, payload) {
  var res = UrlFetchApp.fetch(BASE + '/channels/gmail/' + ORG + '/addon/' + op, {
    method: 'post',
    contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + ScriptApp.getIdentityToken() },
    payload: JSON.stringify(payload || {}),
    muteHttpExceptions: true
  });
  var body = {};
  try { body = JSON.parse(res.getContentText()); } catch (e) { body = {}; }
  if (res.getResponseCode() >= 400) { throw new Error(body.message || 'No pude completar eso ahora. Inténtalo de nuevo.'); }
  return body;
}

function mailOf_(e) {
  var msg = GmailApp.getMessageById(e.gmail.messageId);
  return { subject: msg.getSubject(), from: msg.getFrom(), body: msg.getPlainBody(), thread_id: msg.getThread().getId() };
}

function card_(title, text, buttons) {
  var section = CardService.newCardSection().addWidget(CardService.newTextParagraph().setText(text));
  (buttons || []).forEach(function (b) { section.addWidget(b); });
  return CardService.newCardBuilder().setHeader(CardService.newCardHeader().setTitle(title)).addSection(section).build();
}

function button_(label, fn, params) {
  return CardService.newTextButton().setText(label).setOnClickAction(CardService.newAction().setFunctionName(fn).setParameters(params || {}));
}

function onGmailMessage(e) {
  e.gmail && GmailApp.setCurrentMessageAccessToken(e.gmail.accessToken);
  var ctx;
  try { ctx = call_('context'); } catch (err) { return card_('mymlflow Oficinas', String(err.message)); }
  var params = { messageId: e.gmail.messageId, accessToken: e.gmail.accessToken };
  var buttons = [
    button_('Resumir este correo', 'doSummarize', params),
    button_('Preparar un borrador de respuesta', 'doDraft', params)
  ];
  (ctx.office_ids || []).forEach(function (id) {
    buttons.push(button_('Crear un pedido para ' + id, 'doExtract', { messageId: e.gmail.messageId, accessToken: e.gmail.accessToken, officeId: id }));
  });
  return card_('mymlflow Oficinas', 'Hola ' + (ctx.name || '') + '. Nunca envío nada por ti: los borradores quedan en tu bandeja.', buttons);
}

function doSummarize(e) {
  GmailApp.setCurrentMessageAccessToken(e.parameters.accessToken);
  var r = call_('summarize', mailOf_({ gmail: { messageId: e.parameters.messageId } }));
  return card_('Resumen', r.answered ? r.text + (r.agent ? '\n\nRespondió ' + r.agent : '') : 'No pude resumirlo ahora.');
}

function doDraft(e) {
  GmailApp.setCurrentMessageAccessToken(e.parameters.accessToken);
  var m = mailOf_({ gmail: { messageId: e.parameters.messageId } });
  var r = call_('draft-reply', m);
  if (!r.answered) { return card_('Borrador', 'No pude preparar el borrador ahora.'); }
  // Un borrador, nada más: la persona lo abre, lo revisa y lo envía ella.
  GmailApp.getMessageById(e.parameters.messageId).createDraftReply(r.text);
  return card_('Borrador listo', 'Dejé un borrador de respuesta en tu bandeja. Revísalo antes de enviarlo.');
}

function doExtract(e) {
  GmailApp.setCurrentMessageAccessToken(e.parameters.accessToken);
  var m = mailOf_({ gmail: { messageId: e.parameters.messageId } });
  m.office_id = e.parameters.officeId;
  var r = call_('extract-request', m);
  return card_('Pedido', r.answered || r.request_id ? 'Creé el pedido. Lo verás en la aplicación.' : 'No pude crear el pedido ahora.');
}

function onCompose(e) {
  return card_('mymlflow Oficinas', 'Para adjuntar un entregable, ábrelo en la aplicación y descárgalo: el complemento nunca envía por ti.');
}
