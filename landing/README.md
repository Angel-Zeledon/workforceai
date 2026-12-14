# Landing de AI Workforce OS — CARPETA RETIRADA

> **Retirada (decisión del dueño, 2026-12-14).** La marca pasó a **mymlflow Office** y la landing y la documentación viven ahora en
> mymlflow.com: https://mymlflow.com/office (es: /es/office) y https://mymlflow.com/docs/office (es: /es/docs/office). Su contenido se porta
> allí en otra rama; esta carpeta se conserva solo como fuente de ese traslado y se borrará después.
> Ya no se despliega en el VPS (`deploy/vps` no tiene el servicio `wf-landing`) y workforceai.es redirige a mymlflow.com/es/office.
> No edites estos archivos: los cambios van al repositorio del sitio mymlflow.com. El texto que sigue es el original, con la marca antigua.

## (Original) Landing de AI Workforce OS

Sitio estático autocontenido: HTML + CSS + JS mínimo. Sin build, sin frameworks, sin CDNs (la fuente IBM Plex Sans va en `fonts/`, con su licencia OFL), sin formularios y sin analítica.

## Verla

```bash
npx serve landing          # o: npx --yes serve landing -l 4000
```

También funciona abriendo `landing/index.html` directamente en el navegador. El inglés vive en `/en/` (el español en `/`): son dos URLs reales enlazadas con `hreflang`; el idioma nunca se adivina por el navegador.

## Desplegar

Sube el contenido de `landing/` a cualquier hosting estático (Netlify, Vercel, Cloudflare Pages, GitHub Pages, S3, Caddy/Nginx). No hay paso de build; el directorio de publicación es `landing`.

## Dónde cambiar qué

| Qué | Dónde |
|---|---|
| URL de la demo y correo de contacto (CTA) | `config.js` (único lugar; valores `TODO` por reemplazar) |
| Todos los textos, ES y EN | `i18n.js` (diccionario por clave) |
| Estructura y orden de secciones | `index.html` (cada texto es `data-i18n="clave"`) |
| Colores, tipografía, espaciado | `styles.css` (tokens en `:root`, mismos neutros e índigo que la app) |
| Oficina animada del hero (guion, estados, arcos, globos) | `stage.js` (guion fijo; con movimiento reducido muestra un cuadro estático) |
| Sonido y música (apagados por defecto, Web Audio sin archivos) | `sound.js` |
| Capturas | `img/`, regenerables con `scripts/capture.mjs` |

### Idioma
Dos páginas: `index.html` (es) y `en/index.html` (en), el selector ES/EN son enlaces entre ellas. Ambas traen el texto horneado para SEO y cargan sin JS: tras editar textos (`i18n.js`) o `index.html` corre `node landing/scripts/prerender.mjs`, que regenera las dos páginas, el JSON-LD y `sitemap.xml`. `robots.txt` apunta al sitemap.

### Capturas
Con la app corriendo (Docker en :3000, o la build mock local):

```bash
node landing/scripts/capture.mjs                                   # http://localhost:3000
CAPTURE_URL=http://localhost:3100 node landing/scripts/capture.mjs # otra URL
```

Requiere Playwright en `e2e/` y `sharp` en `frontend/` (`npm install` en ambos). Genera `office`, `approvals`, `dashboard` y `projects` en webp (1600x1000) y `og.png` (1200x630). Para mock local: `cd frontend && NEXT_PUBLIC_MOCK=true NEXT_DIST_DIR=.next-landing npm run build && NEXT_DIST_DIR=.next-landing npx next start -p 3100`.

## Pendientes antes de publicar
- Reemplazar los `TODO` de `config.js`.
- Poner URLs absolutas en `og:image`/`og:url` cuando se conozca el dominio.
- Mantener la honestidad: la sección "Estado actual" debe reflejar lo que de verdad funciona. No añadir logos, testimonios, métricas, certificaciones ni precios sin evidencia.
