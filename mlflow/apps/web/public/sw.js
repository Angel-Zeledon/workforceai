/*
 * mymlflow service worker (PWA).
 *
 * What it caches: the app shell and static files only (offline page, icons,
 * manifest, theme script, hashed /assets/* bundles).
 * What it NEVER caches: anything that can carry user data. /api, /ws, /llm,
 * /mcp, /s, /f, /p, /a, /healthz, /.well-known, non-GET requests, requests
 * with credentials in headers and responses marked no-store are left to the
 * network untouched (the worker does not even call respondWith for them).
 *
 * Caches are versioned by the build id (replaced at build time); activating a
 * new version deletes every older mymlflow cache. A new worker waits until the
 * page asks it to take over (message SKIP_WAITING), so the person sees the
 * "new version available - reload" prompt instead of a surprise reload.
 */
'use strict';

const VERSION = '__SW_VERSION__';
const PREFIX = 'mymlflow-';
const SHELL_CACHE = PREFIX + 'shell-' + VERSION;
const ASSET_CACHE = PREFIX + 'assets-' + VERSION;
const MAX_ASSET_ENTRIES = 120;

const SHELL_FILES = [
  '/offline.html',
  '/offline.js',
  '/site.webmanifest',
  '/theme-init.js',
  '/brand/favicon-192.png',
  '/brand/favicon-512.png',
  '/brand/maskable-192.png',
  '/brand/maskable-512.png',
  '/brand/mymlflow-icon-180.png',
];

// Paths served by the API (or rendered by it): never intercepted.
const NETWORK_ONLY = /^\/(api|ws|llm|mcp|s|f|c|embed|p|a|healthz|\.well-known)(\/|$)/;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) =>
      // A missing optional file must not block the install.
      Promise.all(SHELL_FILES.map((f) => cache.add(new Request(f, { cache: 'reload' })).catch(() => undefined))),
    ),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith(PREFIX) && k !== SHELL_CACHE && k !== ASSET_CACHE)
            .map((k) => caches.delete(k)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') self.skipWaiting();
  if (event.data && event.data.type === 'GET_VERSION' && event.source) event.source.postMessage({ type: 'VERSION', version: VERSION });
});

function cacheable(response) {
  if (!response || response.status !== 200 || response.type !== 'basic') return false;
  const cc = (response.headers.get('Cache-Control') || '').toLowerCase();
  return !cc.includes('no-store') && !cc.includes('private');
}

async function trim(cache) {
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - MAX_ASSET_ENTRIES; i++) await cache.delete(keys[i]);
}

async function cacheFirst(request, cacheName) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(request);
  if (hit) return hit;
  const response = await fetch(request);
  if (cacheable(response)) {
    await cache.put(request, response.clone());
    if (cacheName === ASSET_CACHE) void trim(cache);
  }
  return response;
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(request);
  const refresh = fetch(request)
    .then((response) => {
      if (cacheable(response)) void cache.put(request, response.clone());
      return response;
    })
    .catch(() => undefined);
  return hit || (await refresh) || Response.error();
}

async function navigate(request) {
  try {
    return await fetch(request);
  } catch {
    const cache = await caches.open(SHELL_CACHE);
    return (await cache.match('/offline.html')) || Response.error();
  }
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET' || request.headers.has('range') || request.headers.has('authorization')) return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (NETWORK_ONLY.test(url.pathname)) return;

  if (request.mode === 'navigate') {
    event.respondWith(navigate(request));
    return;
  }
  if (url.pathname.startsWith('/assets/')) {
    event.respondWith(cacheFirst(request, ASSET_CACHE));
    return;
  }
  if (SHELL_FILES.includes(url.pathname) || url.pathname.startsWith('/brand/')) {
    event.respondWith(staleWhileRevalidate(request, SHELL_CACHE));
  }
});
