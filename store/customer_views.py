"""Customer dashboard view scoped strictly to the CUSTOMER role."""

from django.shortcuts import render

from .decorators import customer_required
from .models import Address, Order, ReturnRequest, WishlistItem, get_or_create_profile


@customer_required
def customer_dashboard(request):
    """Unified customer dashboard showing orders, wishlist, addresses, returns, and rewards."""
    profile = get_or_create_profile(request.user)
    orders = Order.objects.filter(user=request.user).prefetch_related('items')
    wishlist_items = WishlistItem.objects.filter(user=request.user).select_related('product')[:8]
    addresses = Address.objects.filter(user=request.user)
    returns = ReturnRequest.objects.filter(user=request.user).select_related('order')[:5]

    return render(
        request,
        'customer_dashboard/overview.html',
        {
            'profile': profile,
            'orders': orders[:8],
            'total_orders': orders.count(),
            'active_orders': orders.exclude(
                status__in=[Order.STATUS_DELIVERED, Order.STATUS_CANCELLED, Order.STATUS_REFUNDED]
            ).count(),
            'wishlist_items': wishlist_items,
            'wishlist_total': WishlistItem.objects.filter(user=request.user).count(),
            'addresses': addresses,
            'returns': returns,
        },
    )
