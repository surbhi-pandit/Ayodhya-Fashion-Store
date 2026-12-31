import base64
import json
import logging
import os
from pathlib import Path
import threading
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

logger = logging.getLogger(__name__)


def build_order_sms_text(order) -> str:
    """Format concise, informative SMS confirmation message."""
    method_label = order.get_payment_method_display()
    pay_note = 'COD due on delivery' if order.payment_method == order.PAYMENT_COD else f'Paid ({method_label})'
    return (
        f"Ayodhya Fashion: Order {order.order_number} confirmed! "
        f"Amount: Rs.{order.total:.2f} | {pay_note}. "
        f"Dispatches in 48h to {order.city}. Thank you, {order.full_name}!"
    )


def send_order_confirmation_email(order) -> bool:
    """Send HTML + plain text order confirmation email to the customer's address."""
    if order.email_sent:
        return True

    if getattr(settings, 'EMAIL_FILE_PATH', None):
        Path(settings.EMAIL_FILE_PATH).mkdir(parents=True, exist_ok=True)

    subject = f"Ayodhya Fashion — Order Confirmed ({order.order_number})"
    items_lines = "\n".join(
        f"  - {item.quantity} x {item.product_name} — Rs.{item.line_total:.2f}"
        for item in order.items.all()
    )
    text_body = (
        f"Hello {order.full_name},\n\n"
        f"Thank you for your order with Ayodhya Fashion!\n"
        f"Order Number: {order.order_number}\n"
        f"Payment Method: {order.get_payment_method_display()}\n"
        f"Payment Status: {order.get_payment_status_display()}\n"
        f"Reference: {order.payment_reference or 'N/A'}\n\n"
        f"Items:\n{items_lines}\n\n"
        f"Subtotal: Rs.{order.subtotal:.2f}\n"
        f"Discount: -Rs.{order.discount_amount:.2f}\n"
        f"Shipping: Rs.{order.shipping_cost:.2f}\n"
        f"Total: Rs.{order.total:.2f}\n\n"
        f"Delivery Address:\n{order.address_line}, {order.city} - {order.postal_code}, {order.country}\n\n"
        f"Warm regards,\nAyodhya Fashion"
    )

    items_html = "".join(
        f"<tr><td style='padding:8px 0;border-bottom:1px solid #e5e0d8;'>{item.quantity} &times; {item.product_name}</td>"
        f"<td style='padding:8px 0;border-bottom:1px solid #e5e0d8;text-align:right;'>&#8377;{item.line_total:.2f}</td></tr>"
        for item in order.items.all()
    )
    html_body = f"""
    <div style="font-family:Segoe UI,Arial,sans-serif;max-width:600px;margin:0 auto;background:#fbf9f6;color:#18181b;padding:28px;border:1px solid #e5e0d8;border-radius:12px;">
      <p style="font-size:11px;letter-spacing:0.15em;text-transform:uppercase;color:#c26d4a;margin:0;">Ayodhya Fashion</p>
      <h1 style="font-family:Georgia,serif;margin:8px 0 12px;font-size:28px;">Order Confirmed</h1>
      <p style="color:#52525b;">Hello {order.full_name}, thank you for shopping with Ayodhya Fashion. Your order <strong>{order.order_number}</strong> has been confirmed.</p>
      <div style="background:#f3efea;padding:14px 16px;border-radius:8px;margin:16px 0;font-size:14px;">
        <strong>Payment:</strong> {order.get_payment_method_display()} ({order.get_payment_status_display()})<br>
        <strong>Reference:</strong> {order.payment_reference or 'N/A'}
      </div>
      <table style="width:100%;border-collapse:collapse;font-size:14px;margin:16px 0;">
        {items_html}
        <tr><td style="padding:12px 0 4px;font-weight:700;">Total</td><td style="padding:12px 0 4px;text-align:right;font-weight:700;">&#8377;{order.total:.2f}</td></tr>
      </table>
      <p style="font-size:13px;color:#52525b;">Shipping to: {order.address_line}, {order.city}, {order.postal_code}, {order.country}</p>
    </div>
    """

    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[order.email],
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send(fail_silently=False)
        order.email_sent = True
        order.email_sent_at = timezone.now()
        order.save(update_fields=['email_sent', 'email_sent_at'])
        return True
    except Exception:
        logger.exception('Order confirmation email failed for %s', order.order_number)
        return False


def _send_twilio_sms(to_phone: str, body: str) -> bool:
    sid = os.environ.get('TWILIO_ACCOUNT_SID', '')
    token = os.environ.get('TWILIO_AUTH_TOKEN', '')
    from_num = os.environ.get('TWILIO_FROM_NUMBER', '')
    if not (sid and token and from_num):
        return False

    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    data = urllib.parse.urlencode({'From': from_num, 'To': to_phone, 'Body': body}).encode('utf-8')
    auth = base64.b64encode(f"{sid}:{token}".encode('utf-8')).decode('ascii')
    req = urllib.request.Request(url, data=data, headers={'Authorization': f'Basic {auth}'})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return 200 <= resp.status < 300


def _send_fast2sms(to_phone: str, body: str) -> bool:
    api_key = os.environ.get('FAST2SMS_API_KEY', '')
    if not api_key:
        return False
    digits = ''.join(ch for ch in to_phone if ch.isdigit())[-10:]
    if len(digits) < 10:
        return False
    payload = json.dumps({'route': 'q', 'message': body, 'numbers': digits}).encode('utf-8')
    req = urllib.request.Request(
        'https://www.fast2sms.com/dev/bulkV2',
        data=payload,
        headers={'authorization': api_key, 'Content-Type': 'application/json'},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return 200 <= resp.status < 300


def send_order_confirmation_sms(order) -> bool:
    """Send SMS confirmation via Twilio/Fast2SMS when configured, else log to local SMS outbox."""
    if order.sms_sent:
        return True

    sms_text = build_order_sms_text(order)
    dispatched_externally = False

    try:
        dispatched_externally = _send_twilio_sms(order.phone, sms_text) or _send_fast2sms(order.phone, sms_text)
    except Exception:
        dispatched_externally = False

    log_path = Path(getattr(settings, 'SMS_LOG_PATH', settings.BASE_DIR / 'sent_notifications' / 'sms_log.txt'))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    mode = 'LIVE_GATEWAY' if dispatched_externally else 'LOCAL_OUTBOX'
    timestamp = timezone.now().isoformat()
    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(f"[{timestamp}] [{mode}] TO: {order.phone} | ORDER: {order.order_number} | MSG: {sms_text}\n")

    order.sms_sent = True
    order.sms_sent_at = timezone.now()
    order.sms_message = sms_text
    order.save(update_fields=['sms_sent', 'sms_sent_at', 'sms_message'])
    return True


def _dispatch_sync(order_id: int) -> None:
    """Run email & SMS dispatch with a fresh DB fetch (safe for background threads)."""
    from django.db import close_old_connections
    from .models import Order

    close_old_connections()
    try:
        order = Order.objects.prefetch_related('items').filter(id=order_id).first()
        if not order:
            return
        send_order_confirmation_email(order)
        send_order_confirmation_sms(order)
    except Exception:
        logger.exception('Background order confirmation dispatch failed for order_id=%s', order_id)
    finally:
        close_old_connections()


def dispatch_order_confirmations(order) -> None:
    """Send confirmation email and SMS without ever blocking checkout on slow/blocked SMTP.

    Uses a daemon thread when live SMTP is configured so hosts that block or throttle
    outbound SMTP (such as Render Free) can never cause a 502 Bad Gateway timeout.
    """
    uses_smtp = getattr(settings, 'EMAIL_BACKEND', '') == 'django.core.mail.backends.smtp.EmailBackend'
    async_enabled = os.environ.get('EMAIL_ASYNC', 'true').lower() == 'true'

    if uses_smtp and async_enabled:
        thread = threading.Thread(
            target=_dispatch_sync,
            args=(order.id,),
            daemon=True,
            name=f'order-notify-{order.order_number}',
        )
        thread.start()
        return

    send_order_confirmation_email(order)
    send_order_confirmation_sms(order)


def notify_seller_status_change(seller, note: str = '') -> bool:
    """Send email notification when admin approves, rejects, suspends, or reactivates a seller."""
    if getattr(settings, 'EMAIL_FILE_PATH', None):
        Path(settings.EMAIL_FILE_PATH).mkdir(parents=True, exist_ok=True)

    status_label = seller.get_approval_status_display()
    subject = f'Kova Store Seller Application — {status_label}'
    note_block = f'\nAdmin Notes: {note}\n' if note else ''
    text_body = (
        f'Hello {seller.full_name},\n\n'
        f'Your Kova Store seller account for "{seller.store_name}" has been updated to: {status_label}.\n'
        f'{note_block}\n'
        f'Sign in to your Seller Dashboard to view the latest status and next steps.\n\n'
        f'Regards,\nKova Store Team'
    )
    html_body = f"""
    <div style="font-family:Segoe UI,Arial,sans-serif;max-width:600px;margin:0 auto;background:#fbf9f6;color:#18181b;padding:24px;border:1px solid #e5e0d8;border-radius:12px;">
      <p style="font-size:11px;letter-spacing:0.14em;text-transform:uppercase;color:#c26d4a;margin:0;">Kova Store Seller Portal</p>
      <h2 style="font-family:Georgia,serif;margin:8px 0 12px;">Account Status: {status_label}</h2>
      <p style="color:#52525b;">Hello {seller.full_name}, your seller store <strong>{seller.store_name}</strong> is now marked <strong>{status_label}</strong>.</p>
      {f'<p style="background:#f3efea;padding:12px;border-radius:8px;font-size:13px;"><strong>Admin Notes:</strong> {note}</p>' if note else ''}
    </div>
    """
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[seller.email],
        )
        msg.attach_alternative(html_body, 'text/html')
        msg.send(fail_silently=False)
        return True
    except Exception:
        logger.exception('Seller status email failed for seller=%s', seller.id)
        return False
