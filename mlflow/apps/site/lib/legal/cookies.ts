import { note, p, sec, table, ul, type LegalDoc } from './types';

const HEAD: [string, string][][] = [
  [['Name', 'Nombre'], ['Type', 'Tipo'], ['Purpose', 'Finalidad'], ['Duration', 'Duración']],
];
const head = HEAD[0];

export const cookies: LegalDoc = {
  slug: 'cookies',
  title: { en: 'Cookie Policy', es: 'Política de cookies' },
  description: {
    en: 'Every cookie and browser-storage item used by the mymlflow websites and apps, with its purpose and duration.',
    es: 'Todas las cookies y elementos de almacenamiento del navegador que usan los sitios y apps de mymlflow, con su finalidad y duración.',
  },
  sections: [
    sec('summary', 'Summary', 'Resumen',
      p(
        'We checked the code of the website, the learning site, the portal, mymlflow Labs and mymlflow Office. They use **only strictly necessary cookies and browser storage**: to keep you signed in, complete a sign-in, and remember choices you make yourself (language, view, dismissed tips). **There is no analytics, advertising, social-media or tracking technology** and no third-party cookies, and fonts are served from our own servers.',
        'Revisamos el código del sitio web, el sitio de aprendizaje, el portal, mymlflow Laboratorio y mymlflow Oficinas. Usan **solo cookies y almacenamiento del navegador estrictamente necesarios**: para mantener su sesión, completar un inicio de sesión y recordar elecciones que usted mismo hace (idioma, vista, avisos descartados). **No hay analítica, publicidad, redes sociales ni tecnología de rastreo**, ni cookies de terceros, y las tipografías se sirven desde nuestros propios servidores.',
      ),
      note(
        'Because everything below is strictly necessary or a choice you make yourself, the law does not require your consent (Directive 2002/58/EC art. 5(3); Spain’s LSSI art. 22.2; the Costa Rican and Latin American laws listed in the [privacy policy](/legal/privacy/)). That is why these sites show **no cookie consent banner**. If we ever add a non-essential cookie, we will add a banner where rejecting is as easy as accepting, and update this page first.',
        'Como todo lo que sigue es estrictamente necesario o una elección que usted mismo hace, la ley no exige su consentimiento (Directiva 2002/58/CE art. 5.3; LSSI de España art. 22.2; las leyes de Costa Rica y de Latinoamérica citadas en la [política de privacidad](/legal/privacy/)). Por eso estos sitios **no muestran banner de consentimiento de cookies**. Si algún día añadimos una cookie no esencial, pondremos un banner donde rechazar sea tan fácil como aceptar, y actualizaremos antes esta página.',
      ),
      p(
        'In the apps, a small notice about essential storage can be shown once and dismissed; it only records that you dismissed it.',
        'En las apps puede mostrarse una vez un aviso breve sobre almacenamiento esencial, que se puede cerrar; solo guarda que lo cerró.',
      ),
    ),
    sec('site', 'Website (mymlflow.com), learning (learning.mymlflow.com) and portal (app.mymlflow.com)', 'Sitio web (mymlflow.com), aprendizaje (learning.mymlflow.com) y portal (app.mymlflow.com)',
      p('The website sets **no cookies**; the contact form sends none. Browser storage (localStorage):', 'El sitio web **no instala cookies**; el formulario de contacto no envía ninguna. Almacenamiento del navegador (localStorage):'),
      table(
        head,
        [['`mlflow-tabs:<group>` (site and learning)', '`mlflow-tabs:<grupo>` (sitio y aprendizaje)'], ['localStorage', 'localStorage'], ['Remembers the tab you chose in documentation code examples (for example your operating system).', 'Recuerda la pestaña que eligió en los ejemplos de código de la documentación (por ejemplo su sistema operativo).'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
        [['`mlflow-learn:progress:v1` (learning)', '`mlflow-learn:progress:v1` (aprendizaje)'], ['localStorage', 'localStorage'], ['Your lesson progress, kept only in this browser.', 'Su progreso en las lecciones, guardado solo en este navegador.'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
        [['`mlflow-learn:academy:v1` (learning)', '`mlflow-learn:academy:v1` (aprendizaje)'], ['localStorage', 'localStorage'], ['Session of a learner account (an opaque token) once you sign in to the academy.', 'Sesión de una cuenta de aprendiz (un token opaco) cuando inicia sesión en la academia.'], ['Until you sign out or the session expires', 'Hasta que cierre sesión o caduque la sesión']],
        [['`mlflow-learn:academy-progress:v1` (learning)', '`mlflow-learn:academy-progress:v1` (aprendizaje)'], ['localStorage', 'localStorage'], ['Steps finished before you sign in; uploaded to your account after sign-in, then removed.', 'Pasos terminados antes de iniciar sesión; se suben a su cuenta tras iniciarla y luego se borran.'], ['Until sign-in or until you clear site data', 'Hasta iniciar sesión o hasta que borre los datos del sitio']],
        [['`mlflow-learn:academy-exam:<id>` (learning)', '`mlflow-learn:academy-exam:<id>` (aprendizaje)'], ['localStorage', 'localStorage'], ['Draft answers of an exam in progress so a reload does not lose them.', 'Borrador de respuestas de un examen en curso para que una recarga no las pierda.'], ['Until you submit the exam', 'Hasta que entregue el examen']],
        [['`mymlflow.portal.last`, `mymlflow.portal.auto` (portal)', '`mymlflow.portal.last`, `mymlflow.portal.auto` (portal)'], ['localStorage', 'localStorage'], ['The product you opened last and whether you asked the portal to send you there directly.', 'El producto que abrió por última vez y si pidió que el portal le lleve directamente.'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
      ),
    ),
    sec('labs', 'mymlflow Labs (labs.mymlflow.com)', 'mymlflow Laboratorio (labs.mymlflow.com)',
      p('Cookies (all HttpOnly, never readable by scripts):', 'Cookies (todas HttpOnly, no legibles por scripts):'),
      table(
        head,
        [['`mlflow_google_oauth`', '`mlflow_google_oauth`'], ['Cookie, SameSite=Lax, path /api/v1/auth/google', 'Cookie, SameSite=Lax, ruta /api/v1/auth/google'], ['Completes “Sign in with Google”; holds the state of the sign-in flow only.', 'Completa «Iniciar sesión con Google»; guarda solo el estado del flujo de inicio de sesión.'], ['10 minutes', '10 minutos']],
        [['`mlflow_sso_oauth`', '`mlflow_sso_oauth`'], ['Cookie, SameSite=Lax, path /api/v1/auth/sso', 'Cookie, SameSite=Lax, ruta /api/v1/auth/sso'], ['Completes company single sign-on (OIDC).', 'Completa el inicio de sesión único de empresa (OIDC).'], ['10 minutes', '10 minutos']],
        [['`mymlflow_saml_flow`', '`mymlflow_saml_flow`'], ['Cookie, SameSite=None and Secure on https, path /api/v1/auth/saml', 'Cookie, SameSite=None y Secure en https, ruta /api/v1/auth/saml'], ['Completes company single sign-on (SAML).', 'Completa el inicio de sesión único de empresa (SAML).'], ['10 minutes', '10 minutos']],
        [['`mlfes_nb_<id>`', '`mlfes_nb_<id>`'], ['Cookie, SameSite=Strict, only if you open a notebook server', 'Cookie, SameSite=Strict, solo si abre un servidor de notebooks'], ['Proves you are allowed to open that notebook server.', 'Demuestra que usted puede abrir ese servidor de notebooks.'], ['1 hour (configurable by the operator)', '1 hora (configurable por el operador)']],
      ),
      p('Browser storage (localStorage unless noted):', 'Almacenamiento del navegador (localStorage salvo que se indique):'),
      table(
        head,
        [['`pycaret.refresh_token`', '`pycaret.refresh_token`'], ['localStorage', 'localStorage'], ['Keeps you signed in across page reloads (session refresh token).', 'Mantiene su sesión al recargar la página (token de renovación).'], ['Until you sign out, it expires, or you clear site data', 'Hasta que cierre sesión, caduque o borre los datos del sitio']],
        [['`pycaret-lang`, `pycaret-ui-prefs`, `pycaret-nav-closed-groups`, `pycaret-persona:<user>`, `pycaret-sounds:<user>`', '`pycaret-lang`, `pycaret-ui-prefs`, `pycaret-nav-closed-groups`, `pycaret-persona:<usuario>`, `pycaret-sounds:<usuario>`'], ['localStorage', 'localStorage'], ['Your language, theme, sidebar state, selected profile view and sound preference.', 'Su idioma, tema, estado de la barra lateral, vista de perfil elegida y preferencia de sonido.'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
        [['`pycaret.getStarted.dismissed.<workspace>`, `pycaret.desktopHint.<id>`, `pycaret.cookieNotice.dismissed`, `pycaret.pwa.installSnoozedUntil`', '`pycaret.getStarted.dismissed.<espacio>`, `pycaret.desktopHint.<id>`, `pycaret.cookieNotice.dismissed`, `pycaret.pwa.installSnoozedUntil`'], ['localStorage', 'localStorage'], ['Remember tips, the checklist, the storage notice and the install prompt you dismissed.', 'Recuerdan los consejos, la lista de inicio, el aviso de almacenamiento y la invitación a instalar que usted descartó.'], ['Until you clear site data (the install prompt for the snooze period)', 'Hasta que borre los datos del sitio (la invitación a instalar, durante el aplazamiento)']],
        [['`pycaret.entityRecents.<workspace>`, `mlflow.nav-memory.v1:<user>`, `mlflow.flow.start.<user>.<workspace>`, `mymlflow.tracking.columns.<experiment>`, `mlflow.advanced.<id>`', '`pycaret.entityRecents.<espacio>`, `mlflow.nav-memory.v1:<usuario>`, `mlflow.flow.start.<usuario>.<espacio>`, `mymlflow.tracking.columns.<experimento>`, `mlflow.advanced.<id>`'], ['localStorage', 'localStorage'], ['Recent items, last place visited, guided-start progress, chosen table columns and expanded sections, to save you steps.', 'Elementos recientes, último lugar visitado, progreso del inicio guiado, columnas de tabla elegidas y secciones desplegadas, para ahorrarle pasos.'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
        [['`mlflow.draft.v1:*`, `mlflow.pipelines.v1:*`', '`mlflow.draft.v1:*`, `mlflow.pipelines.v1:*`'], ['localStorage', 'localStorage'], ['Unsent drafts of your pipeline and forms so a reload does not lose your work.', 'Borradores sin enviar de sus pipelines y formularios para que una recarga no pierda su trabajo.'], ['Until sent or you clear site data', 'Hasta que se envíen o borre los datos del sitio']],
        [['`mymlflow-shell-<version>`', '`mymlflow-shell-<versión>`'], ['Cache Storage (installable app)', 'Cache Storage (app instalable)'], ['The app’s own files, so it loads fast and can be installed as an app.', 'Los archivos de la propia app, para que cargue rápido y pueda instalarse como aplicación.'], ['Until a new version replaces it or you clear site data', 'Hasta que una versión nueva lo reemplace o borre los datos del sitio']],
      ),
    ),
    sec('office', 'mymlflow Office (office.mymlflow.com or your own installation)', 'mymlflow Oficinas (office.mymlflow.com o su propia instalación)',
      p('Cookie:', 'Cookie:'),
      table(
        head,
        [['`wfai_refresh`', '`wfai_refresh`'], ['Cookie, HttpOnly, SameSite=Strict, Secure, path /api/v1/auth', 'Cookie, HttpOnly, SameSite=Strict, Secure, ruta /api/v1/auth'], ['Keeps you signed in; it rotates on every refresh and is never readable by scripts. The access token lives only in memory.', 'Mantiene su sesión; rota en cada renovación y los scripts nunca pueden leerla. El token de acceso vive solo en memoria.'], ['30 days by default (the operator can change it) or until you sign out', '30 días por defecto (el operador puede cambiarlo) o hasta que cierre sesión']],
      ),
      p('Browser storage:', 'Almacenamiento del navegador:'),
      table(
        head,
        [['`wf.auth.login`', '`wf.auth.login`'], ['localStorage', 'localStorage'], ['A flag that you had a session, so the app shows the right screen on load. It holds no credential.', 'Una marca de que tenía sesión, para mostrar la pantalla correcta al cargar. No contiene ninguna credencial.'], ['Until you sign out or clear site data', 'Hasta que cierre sesión o borre los datos del sitio']],
        [['`aiwos.preferences.v1`, `wf.sidebar.more`, `wf.home.full`, `wf.office.view`, `wf.office.3dNotice`, `aiw.office.activity.collapsed`, `aiw.office-template`, `wf.audience.<org>`', '`aiwos.preferences.v1`, `wf.sidebar.more`, `wf.home.full`, `wf.office.view`, `wf.office.3dNotice`, `aiw.office.activity.collapsed`, `aiw.office-template`, `wf.audience.<org>`'], ['localStorage', 'localStorage'], ['Your interface choices: view, sidebar, office layout and panel state.', 'Sus elecciones de interfaz: vista, barra lateral, distribución de la oficina y estado de paneles.'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
        [['`wf.voice.prefs`, `wf.sounds.v1`, `wf.sound.welcome`', '`wf.voice.prefs`, `wf.sounds.v1`, `wf.sound.welcome`'], ['localStorage', 'localStorage'], ['Voice and sound preferences.', 'Preferencias de voz y sonido.'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
        [['`wf.welcome.v1.<user>`, `wf.act.<user>.<step>`, `wf.hint.<id>`, `aiw.onboarding.dismissed`, `aiw.entry.pin.<user>`, `aiw.away.minHours`, `aiw.attach.dest.<conversation>`', '`wf.welcome.v1.<usuario>`, `wf.act.<usuario>.<paso>`, `wf.hint.<id>`, `aiw.onboarding.dismissed`, `aiw.entry.pin.<usuario>`, `aiw.away.minHours`, `aiw.attach.dest.<conversación>`'], ['localStorage', 'localStorage'], ['Welcome, checklist and tips you completed or dismissed, the agent you pinned, the “while you were away” threshold and where you last attached files.', 'Bienvenida, lista de inicio y consejos que completó o descartó, el agente que fijó, el umbral de «mientras estabas fuera» y dónde adjuntó archivos por última vez.'], ['Until you clear site data', 'Hasta que borre los datos del sitio']],
        [['`wf.learn.progress.v1`, `wf.learn.exam.<id>`', '`wf.learn.progress.v1`, `wf.learn.exam.<id>`'], ['localStorage', 'localStorage'], ['Progress and exam drafts of the in-app training.', 'Progreso y borradores de examen de la capacitación dentro de la app.'], ['Until you clear site data (exam draft: until submitted)', 'Hasta que borre los datos del sitio (borrador de examen: hasta entregarlo)']],
        [['`wf.trial.account`, `wf.welcome.session`, `wf.dept.landed`, `aiw.desks.v1`', '`wf.trial.account`, `wf.welcome.session`, `wf.dept.landed`, `aiw.desks.v1`'], ['sessionStorage', 'sessionStorage'], ['Shows the same trial account after a reload instead of creating another; remembers that this tab already showed the welcome and landed on your department; open work areas.', 'Muestra la misma cuenta de prueba tras recargar en vez de crear otra; recuerda que esta pestaña ya mostró la bienvenida y entró en su departamento; áreas de trabajo abiertas.'], ['Until you close the tab', 'Hasta que cierre la pestaña']],
      ),
      p(
        'When you enable notifications, your browser creates a push subscription and a service worker; both are managed by the browser and only exist if you accept its prompt.',
        'Si activa las notificaciones, su navegador crea una suscripción push y un service worker; ambos los gestiona el navegador y solo existen si usted acepta su aviso.',
      ),
    ),
    sec('third', 'Third parties and links', 'Terceros y enlaces',
      p(
        'We set no third-party cookies. If you choose to sign in with Google or your company’s identity provider, or join a meeting link (the default points to Jitsi Meet), that service may set its own cookies under its own policy once you reach it.',
        'No instalamos cookies de terceros. Si elige iniciar sesión con Google o con el proveedor de identidad de su empresa, o entrar a un enlace de reunión (el predeterminado apunta a Jitsi Meet), ese servicio puede instalar sus propias cookies según su política cuando llegue a él.',
      ),
    ),
    sec('manage', 'How to manage or clear them', 'Cómo gestionarlas o borrarlas',
      ul(
        ['Sign out to remove the sign-in cookie or token.', 'Cierre sesión para eliminar la cookie o token de sesión.'],
        ['To remove everything, clear site data for the website in your browser settings (Privacy, Site settings or Storage). You will be signed out and your preferences reset.', 'Para eliminarlo todo, borre los datos del sitio en los ajustes de su navegador (Privacidad, Configuración del sitio o Almacenamiento). Se cerrará su sesión y se restablecerán sus preferencias.'],
        ['Blocking these items may stop sign-in from working.', 'Bloquear estos elementos puede impedir que el inicio de sesión funcione.'],
        ['Global Privacy Control and Do Not Track signals: we do not sell or share personal information and do not track you across sites, so there is nothing to opt out of.', 'Señales Global Privacy Control y No rastrear: no vendemos ni compartimos información personal ni le rastreamos entre sitios, así que no hay de qué excluirse.'],
      ),
    ),
    sec('install', 'Licensed installations', 'Instalaciones con licencia',
      p(
        'When a customer installs a product on its own infrastructure, the customer operates the site and decides on any further cookies it adds. The software itself uses only the items above and loads no external fonts, scripts or analytics.',
        'Cuando un cliente instala un producto en su propia infraestructura, el cliente opera el sitio y decide sobre cualquier cookie adicional que añada. El software en sí usa solo los elementos de arriba y no carga tipografías, scripts ni analítica externos.',
      ),
    ),
    sec('contact', 'Contact and updates', 'Contacto y actualizaciones',
      p(
        'Questions: {{privacyEmail}}. We update this page whenever the code starts using a new cookie or storage item.',
        'Preguntas: {{privacyEmail}}. Actualizamos esta página cuando el código empiece a usar una cookie o elemento de almacenamiento nuevo.',
      ),
    ),
  ],
};
