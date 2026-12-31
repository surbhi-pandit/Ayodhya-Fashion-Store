/* Kova Store Service Worker — Versioned, Security-First Caching */
'use strict';

const CACHE_VERSION = 'ayodhya-v8';
const STATIC_CACHE = `${CACHE_VERSION}-static`;
const IMAGE_CACHE = `${CACHE_VERSION}-images`;
const MAX_IMAGE_CACHE_ENTRIES = 60;
const OFFLINE_URL = '/static/pwa/offline.html';

const PRECACHE_ASSETS = [
  OFFLINE_URL,
  '/static/pwa/manifest.json',
  '/static/pwa/pwa.min.css',
  '/static/pwa/pwa.js',
  '/static/store/css/styles.min.css',
  '/static/store/css/support-chat.min.css',
  '/static/store/js/app.js',
  '/static/store/js/support-chat.js',
  '/static/pwa/icons/icon-192.png',
  '/static/pwa/icons/icon-512.png',
  '/static/pwa/icons/icon-maskable-512.png',
  '/static/pwa/icons/apple-touch-icon.png',
  '/static/pwa/icons/favicon-32.png',
];

// Routes that MUST ALWAYS hit the network and NEVER be stored in Cache Storage.
const NETWORK_ONLY_PREFIXES = [
  '/admin',
  '/dashboard',
  '/admin-dashboard',
  '/seller-dashboard',
  '/customer-dashboard',
  '/account/',
  '/checkout',
  '/payment/',
  '/cart',
  '/wishlist',
  '/orders',
  '/order/',
  '/newsletter/',
  '/location/',
  '/api/',
  '/sw.js',
];

function isNetworkOnlyPath(pathname) {
  return NETWORK_ONLY_PREFIXES.some((prefix) => pathname.startsWith(prefix));
}

function isFontRequest(url) {
  return (
    url.hostname === 'fonts.googleapis.com' ||
    url.hostname === 'fonts.gstatic.com'
  );
}

function isStaticAsset(url) {
  return (
    url.origin === self.location.origin &&
    url.pathname.startsWith('/static/') &&
    !isImageAsset(url)
  );
}

function isImageAsset(url) {
  if (url.origin !== self.location.origin) return false;
  if (url.pathname.startsWith('/media/')) return true;
  if (url.pathname.startsWith('/static/pwa/icons/')) return false; // Kept in STATIC_CACHE
  return /\.(png|jpe?g|webp|gif|svg|ico|avif)$/i.test(url.pathname);
}

function isSafeToCache(response) {
  if (!response || !response.ok) return false;
  // Allow opaque responses only for cross-origin fonts if needed; reject redirects/errors
  if (response.type !== 'basic' && response.type !== 'cors') return false;
  const cacheControl = (response.headers.get('Cache-Control') || '').toLowerCase();
  if (cacheControl.includes('no-store') || cacheControl.includes('private')) return false;
  return true;
}

async function trimCache(cacheName, maxEntries) {
  const cache = await caches.open(cacheName);
  const keys = await cache.keys();
  if (keys.length <= maxEntries) return;
  const toDelete = keys.length - maxEntries;
  for (let i = 0; i < toDelete; i += 1) {
    await cache.delete(keys[i]);
  }
}

async function cacheFirst(request, cacheName, { trimTo } = {}) {
  const cached = await caches.match(request);
  if (cached) {
    return cached;
  }
  const response = await fetch(request);
  if (isSafeToCache(response)) {
    const cache = await caches.open(cacheName);
    await cache.put(request, response.clone());
    if (trimTo) {
      trimCache(cacheName, trimTo).catch(() => {});
    }
  }
  return response;
}

// Install: pre-cache essential app shell assets safely without failing if one optional file errors
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then(async (cache) => {
      await Promise.allSettled(
        PRECACHE_ASSETS.map(async (assetUrl) => {
          try {
            const req = new Request(assetUrl, { cache: 'reload' });
            const res = await fetch(req);
            if (res && res.ok) {
              await cache.put(assetUrl, res);
            }
          } catch {
            // Skip individual transient errors so install remains resilient
          }
        })
      );
    })
  );
});

// Activate: remove outdated caches and claim active clients
self.addEventListener('activate', (event) => {
  const validCaches = new Set([STATIC_CACHE, IMAGE_CACHE]);
  event.waitUntil(
    caches.keys().then(async (keys) => {
      await Promise.all(
        keys
          .filter((key) => !validCaches.has(key))
          .map((oldKey) => caches.delete(oldKey))
      );
      await self.clients.claim();
    })
  );
});

// Allow clients to opt-in to activating a waiting SW safely (never forced mid-checkout)
self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

// Fetch: apply strict security-aware caching strategies
self.addEventListener('fetch', (event) => {
  const { request } = event;

  // Never intercept non-GET requests (CSRF forms, checkout, payments, login/logout, API mutations)
  if (request.method !== 'GET') return;

  let url;
  try {
    url = new URL(request.url);
  } catch {
    return;
  }

  // Only handle http/https requests
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return;

  // Never intercept explicit no-store or authenticated API requests
  if (request.cache === 'no-store' || request.headers.has('Authorization')) return;

  // Bypass all private, auth, checkout, payment, cart, order, and API routes completely
  if (url.origin === self.location.origin && isNetworkOnlyPath(url.pathname)) {
    if (request.mode === 'navigate') {
      event.respondWith(
        fetch(request).catch(async () => {
          const fallback = await caches.match(OFFLINE_URL);
          return fallback || new Response('You are currently offline.', {
            status: 503,
            headers: { 'Content-Type': 'text/plain; charset=utf-8' },
          });
        })
      );
    }
    return;
  }

  // Fonts: Cache First
  if (isFontRequest(url)) {
    event.respondWith(
      cacheFirst(request, STATIC_CACHE).catch(() => fetch(request))
    );
    return;
  }

  // Essential static assets (CSS, JS, manifest, icons, offline page): Cache First
  if (isStaticAsset(url)) {
    event.respondWith(
      cacheFirst(request, STATIC_CACHE).catch(async () => {
        const cached = await caches.match(request.url, { ignoreSearch: true });
        return cached || Response.error();
      })
    );
    return;
  }

  // Product / media images: Cache First with max-entry limit
  if (isImageAsset(url)) {
    event.respondWith(
      cacheFirst(request, IMAGE_CACHE, { trimTo: MAX_IMAGE_CACHE_ENTRIES }).catch(async () => {
        const cached = await caches.match(request);
        return cached || Response.error();
      })
    );
    return;
  }

  // HTML page navigations: Network First — NEVER store dynamic user-aware HTML in shared caches
  if (request.mode === 'navigate' && url.origin === self.location.origin) {
    event.respondWith(
      fetch(request).catch(async () => {
        const fallback = await caches.match(OFFLINE_URL);
        return fallback || new Response('You are currently offline.', {
          status: 503,
          headers: { 'Content-Type': 'text/plain; charset=utf-8' },
        });
      })
    );
  }
});
