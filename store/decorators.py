"""Reusable role-based access control decorators returning HTTP 403 on unauthorized access."""

from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from .permissions import (
    get_seller_profile,
    is_admin,
    is_ajax_or_api,
    is_approved_seller,
    is_customer,
    is_seller,
    render_access_denied,
)


def _redirect_to_login(request):
    if is_ajax_or_api(request):
        return JsonResponse({'ok': False, 'error': 'Authentication required.'}, status=401)
    login_url = reverse(settings.LOGIN_URL) if ':' in str(settings.LOGIN_URL) else str(settings.LOGIN_URL)
    return redirect(f'{login_url}?next={quote(request.get_full_path())}')


def admin_required(view_func):
    """Allow only ADMIN users (superuser, staff, or role=ADMIN); return HTTP 403 otherwise."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _redirect_to_login(request)
        if not is_admin(request.user):
            return render_access_denied(request, 'Administrator privileges are required to access this page.')
        return view_func(request, *args, **kwargs)

    return _wrapped


def seller_required(view_func):
    """Allow authenticated SELLER accounts (regardless of approval status)."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _redirect_to_login(request)
        if not is_seller(request.user):
            return render_access_denied(request, 'A Seller account is required to access the seller portal.')
        return view_func(request, *args, **kwargs)

    return _wrapped


def approved_seller_required(view_func):
    """Allow only APPROVED and active sellers to manage products, images, and orders."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _redirect_to_login(request)
        if not is_seller(request.user):
            return render_access_denied(request, 'Only approved Sellers can perform this action.')
        if not is_approved_seller(request.user):
            seller = get_seller_profile(request.user)
            msg = (
                f'Your seller account is currently {seller.get_approval_status_display() if seller else "unapproved"}. '
                'Admin approval is required before managing products or orders.'
            )
            if is_ajax_or_api(request) or request.method == 'POST':
                return render_access_denied(request, msg, status=403)
            return render(
                request,
                'seller_dashboard/approval_status.html',
                {'seller': seller, 'status_notice': msg},
                status=403,
            )
        return view_func(request, *args, **kwargs)

    return _wrapped


def customer_required(view_func):
    """Allow only CUSTOMER role users to access the customer dashboard."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _redirect_to_login(request)
        if not is_customer(request.user):
            return render_access_denied(request, 'This dashboard is reserved for Customer accounts.')
        return view_func(request, *args, **kwargs)

    return _wrapped
