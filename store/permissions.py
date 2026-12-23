"""Centralized RBAC role checks, ownership guards, and visibility helpers for Kova Store."""

from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse

from .models import CustomerProfile, Order, Product, Seller, get_or_create_profile

# Order processing statuses a seller is permitted to set on orders containing their items.
# Sellers cannot arbitrarily mark orders as delivered, returned, or refunded.
ALLOWED_SELLER_TRANSITIONS = {
    Order.STATUS_PENDING: (Order.STATUS_CONFIRMED, Order.STATUS_PROCESSING),
    Order.STATUS_CONFIRMED: (Order.STATUS_PROCESSING, Order.STATUS_SHIPPED),
    Order.STATUS_PROCESSING: (Order.STATUS_SHIPPED,),
}

SELLER_ALLOWED_ORDER_STATUSES = {
    Order.STATUS_CONFIRMED,
    Order.STATUS_PROCESSING,
    Order.STATUS_SHIPPED,
}


def get_seller_profile(user) -> Seller | None:
    if not user or not user.is_authenticated:
        return None
    try:
        return user.seller_profile
    except Seller.DoesNotExist:
        return None


def get_user_role(user) -> str:
    """Resolve effective role: ADMIN > SELLER > CUSTOMER."""
    if not user or not user.is_authenticated:
        return ''
    if user.is_superuser or user.is_staff:
        return CustomerProfile.ROLE_ADMIN
    profile = get_or_create_profile(user)
    if profile and profile.role == CustomerProfile.ROLE_ADMIN:
        return CustomerProfile.ROLE_ADMIN
    if get_seller_profile(user) is not None or (profile and profile.role == CustomerProfile.ROLE_SELLER):
        return CustomerProfile.ROLE_SELLER
    return CustomerProfile.ROLE_CUSTOMER


def is_admin(user) -> bool:
    return bool(user and user.is_authenticated and get_user_role(user) == CustomerProfile.ROLE_ADMIN)


def is_seller(user) -> bool:
    return bool(user and user.is_authenticated and get_user_role(user) == CustomerProfile.ROLE_SELLER)


def is_approved_seller(user) -> bool:
    seller = get_seller_profile(user)
    return bool(is_seller(user) and seller and seller.is_approved)


def is_customer(user) -> bool:
    return bool(user and user.is_authenticated and get_user_role(user) == CustomerProfile.ROLE_CUSTOMER)


def get_dashboard_url(user) -> str:
    """Return the role-appropriate dashboard URL for post-login redirect."""
    role = get_user_role(user)
    if role == CustomerProfile.ROLE_ADMIN:
        return reverse('store:admin_dashboard_rbac')
    if role == CustomerProfile.ROLE_SELLER:
        return reverse('store:seller_dashboard')
    return reverse('store:customer_dashboard')


def visible_products_queryset():
    """Products visible to customers: active legacy/platform items + approved active sellers."""
    return Product.objects.filter(is_active=True).filter(
        Q(seller__isnull=True)
        | Q(seller__approval_status=Seller.STATUS_APPROVED, seller__is_active=True)
    )


def can_manage_product(user, product: Product) -> bool:
    """Server-side ownership validation for product CRUD operations."""
    if is_admin(user):
        return True
    if not is_approved_seller(user):
        return False
    seller = get_seller_profile(user)
    return bool(seller and product.seller_id == seller.id)


def can_seller_view_order(seller: Seller | None, order: Order) -> bool:
    """True only if the order contains at least one item owned by this seller."""
    if not seller:
        return False
    return order.items.filter(product__seller_id=seller.id).exists()


def is_ajax_or_api(request) -> bool:
    return (
        request.path.startswith('/api/')
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
    )


def render_access_denied(request, message: str = 'You do not have permission to access this resource.', status: int = 403):
    """Return HTTP 403 JSON for API/AJAX requests or the styled access-denied page for browsers."""
    if is_ajax_or_api(request):
        return JsonResponse({'ok': False, 'error': message}, status=status)
    return render(
        request,
        'store/access_denied.html',
        {'error_message': message, 'status_code': status},
        status=status,
    )
