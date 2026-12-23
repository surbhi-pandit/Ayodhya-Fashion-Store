# Web Push Notifications — Future Setup Architecture for Kova Store

Basic Android PWA installation, offline fallback, and standalone mode work **without** push notification infrastructure. This guide outlines how to enable standard **W3C Web Push (VAPID)** later when you want real customer alerts.

## Supported Event Types
- Order placed
- Payment successful
- Order shipped
- Order delivered
- Order cancelled
- Special offers (opt-in only)

## Prerequisites
1. Install `pywebpush` (optional dependency — not added by default):
   ```powershell
   pip install pywebpush
   ```
2. Generate a VAPID key pair:
   ```python
   from py_vapid import Vapid
   v = Vapid()
   v.generate_keys()
   ```
3. Store keys **only** in environment variables (never commit or hardcode):
   ```env
   VAPID_PUBLIC_KEY=your_public_key_base64url
   VAPID_PRIVATE_KEY=your_private_key_base64url
   VAPID_ADMIN_EMAIL=mailto:alerts@yourstore.in
   ```
   > **Security:** Never expose `VAPID_PRIVATE_KEY` in templates, API responses, or JavaScript.

## Recommended Django Model
```python
class PushSubscription(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='push_subscriptions')
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

## Endpoints to Add When Ready
- `POST /api/push/subscribe/` (`@login_required`, CSRF-protected) — saves subscription scoped to `request.user`.
- `POST /api/push/unsubscribe/` (`@login_required`, CSRF-protected) — deactivates/deletes subscription owned by `request.user`.
- Service Worker (`sw.js`) handlers for `push` and `notificationclick` events.

## Triggering Notifications
Send notifications only for authorized customer events (e.g., from order status transition helpers in `store/notifications.py` via a background worker like Celery or Django-Q) so checkout requests never block on external push services.
