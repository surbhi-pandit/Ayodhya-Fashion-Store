"""Serve root-scoped PWA files (manifest, service worker, offline page, favicon) safely in Django."""

from pathlib import Path

from django.conf import settings
from django.http import HttpResponse, HttpResponseNotFound
from django.views.decorators.http import require_GET


def _resolve_pwa_file(relative_path: str) -> Path | None:
    """Resolve a file under static/pwa/ (or STATIC_ROOT/pwa/ after collectstatic)."""
    candidates = [
        Path(settings.BASE_DIR) / 'static' / 'pwa' / relative_path,
    ]
    static_root = getattr(settings, 'STATIC_ROOT', None)
    if static_root:
        candidates.append(Path(static_root) / 'pwa' / relative_path)
    for path in candidates:
        if path.is_file():
            return path
    return None


@require_GET
def service_worker(request):
    """Serve /sw.js from root scope with no-cache headers so updates propagate cleanly."""
    sw_path = _resolve_pwa_file('sw.js')
    if not sw_path:
        return HttpResponseNotFound('Service worker not found.')
    content = sw_path.read_text(encoding='utf-8')
    response = HttpResponse(content, content_type='application/javascript; charset=utf-8')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response['Pragma'] = 'no-cache'
    return response


@require_GET
def web_manifest(request):
    """Serve /manifest.json with the standard web app manifest MIME type."""
    manifest_path = _resolve_pwa_file('manifest.json')
    if not manifest_path:
        return HttpResponseNotFound('Manifest not found.')
    content = manifest_path.read_text(encoding='utf-8')
    response = HttpResponse(content, content_type='application/manifest+json; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=3600'
    return response


@require_GET
def offline_page(request):
    """Serve the self-contained offline fallback page at /offline/."""
    offline_path = _resolve_pwa_file('offline.html')
    if not offline_path:
        return HttpResponse('You are currently offline.', status=503, content_type='text/plain; charset=utf-8')
    response = HttpResponse(offline_path.read_text(encoding='utf-8'), content_type='text/html; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=3600'
    return response


@require_GET
def favicon(request):
    """Serve the Kova Store PNG icon at /favicon.ico to prevent browser 404s."""
    icon_path = _resolve_pwa_file('icons/favicon-32.png')
    if not icon_path:
        return HttpResponseNotFound()
    response = HttpResponse(icon_path.read_bytes(), content_type='image/png')
    response['Cache-Control'] = 'public, max-age=86400'
    return response
