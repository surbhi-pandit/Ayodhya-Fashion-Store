from django.core.cache import cache
from django.utils import timezone

from .cart import Cart
from .models import Brand, Category, LimitedOffer, WishlistItem, get_or_create_profile
from .permissions import (
    get_dashboard_url,
    get_seller_profile,
    get_user_role,
    is_admin,
    is_approved_seller,
    is_seller,
)

NAV_CACHE_TTL = 60  # seconds — balances freshness with minimal per-request queries


def _get_cached_nav_data():
    """Cache shared storefront navigation data (categories, featured brands, active offer)."""
    data = cache.get('store_nav_shared_v1')
    if data is None:
        active_offer = (
            LimitedOffer.objects.filter(is_active=True, ends_at__gt=timezone.now())
            .order_by('ends_at')
            .first()
        )
        data = {
            'nav_categories': list(Category.objects.all()),
            'featured_brands': list(Brand.objects.filter(is_featured=True)[:10]),
            'active_limited_offer': active_offer,
        }
        cache.set('store_nav_shared_v1', data, NAV_CACHE_TTL)
    return data


def cart_context(request):
    """Expose cart, categories, brands, wishlist, limited offer, PIN location, profile & RBAC role globally."""
    nav_data = _get_cached_nav_data()
    user = getattr(request, 'user', None)
    is_auth = bool(user and user.is_authenticated)

    if is_auth:
        wishlist_ids = list(
            WishlistItem.objects.filter(user=user).values_list('product_id', flat=True)
        )
    else:
        wishlist_ids = [int(x) for x in request.session.get('guest_wishlist', []) if str(x).isdigit()]

    return {
        'cart': Cart(request),
        'nav_categories': nav_data['nav_categories'],
        'featured_brands': nav_data['featured_brands'],
        'active_limited_offer': nav_data['active_limited_offer'],
        'customer_profile': get_or_create_profile(user) if is_auth else None,
        'seller_profile': get_seller_profile(user) if is_auth else None,
        'user_role': get_user_role(user) if is_auth else '',
        'is_admin_user': is_admin(user) if is_auth else False,
        'is_seller_user': is_seller(user) if is_auth else False,
        'is_approved_seller_user': is_approved_seller(user) if is_auth else False,
        'dashboard_url': get_dashboard_url(user) if is_auth else '',
        'wishlist_ids': wishlist_ids,
        'wishlist_count': len(wishlist_ids),
        'delivery_pincode': request.session.get('delivery_pincode', '400001'),
        'delivery_city': request.session.get('delivery_city', 'Mumbai'),
    }
