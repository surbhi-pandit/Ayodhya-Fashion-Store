import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .cart import Cart
from .models import Address, Brand, Category, Order, Product, SearchHistory, WishlistItem
from .permissions import is_admin, visible_products_queryset
from .validators import (
    clean_address_type,
    compose_address_line,
    normalize_indian_phone,
    normalize_indian_pincode,
)

PINCODE_SERVICEABILITY = {
    '1': ('New Delhi / NCR', '1–2 Days', True),
    '2': ('Lucknow / Ayodhya', '1–2 Days', True),
    '3': ('Ahmedabad / Jaipur', '2–3 Days', True),
    '4': ('Mumbai / Pune', '1–2 Days', True),
    '5': ('Bengaluru / Hyderabad', '1–2 Days', True),
    '6': ('Chennai / Kochi', '2–3 Days', True),
    '7': ('Kolkata / Bhubaneswar', '2–3 Days', True),
    '8': ('Patna / Ranchi', '3–4 Days', True),
}


def check_pincode_info(pincode: str) -> dict:
    pin = ''.join(ch for ch in (pincode or '') if ch.isdigit())
    if len(pin) != 6 or pin.startswith('0'):
        return {
            'ok': False,
            'error': 'Please enter a valid 6-digit Indian PIN code (e.g. 400001).',
        }
    region, eta, cod_ok = PINCODE_SERVICEABILITY.get(pin[0], ('Rest of India', '3–5 Days', True))
    return {
        'ok': True,
        'pincode': pin,
        'region': region,
        'estimated_delivery': eta,
        'express_available': pin[0] in {'1', '2', '4', '5'},
        'cod_available': cod_ok,
        'message': f'Delivery to {pin} ({region}) in {eta} · COD & Express available',
    }


@require_GET
def api_products(request):
    """Paginated REST API for marketplace products with search, brand, price, rating, and discount filters."""
    qs = (
        visible_products_queryset()
        .select_related('category', 'brand')
        .annotate(avg_rating=Avg('reviews__rating'), rev_count=Count('reviews'))
    )

    q = request.GET.get('q', '').strip()
    cat = request.GET.get('category', '').strip()
    brand = request.GET.get('brand', '').strip()
    min_price = request.GET.get('min_price', '').strip()
    max_price = request.GET.get('max_price', '').strip()
    min_rating = request.GET.get('min_rating', '').strip()
    sort = request.GET.get('sort', 'popularity').strip()

    if cat:
        qs = qs.filter(category__slug=cat)
    if brand:
        qs = qs.filter(brand__slug=brand)
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(brand__name__icontains=q)
            | Q(sub_category__icontains=q)
            | Q(search_keywords__icontains=q)
        )
    try:
        if min_price:
            qs = qs.filter(price__gte=float(min_price))
        if max_price:
            qs = qs.filter(price__lte=float(max_price))
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'Invalid price filter.'}, status=400)

    if min_rating:
        try:
            qs = qs.filter(avg_rating__gte=float(min_rating))
        except ValueError:
            pass

    sort_map = {
        'popularity': ('-popularity_score', '-created_at'),
        'price_asc': ('price', 'name'),
        'price_desc': ('-price', 'name'),
        'newest': ('-created_at',),
    }
    qs = qs.order_by(*sort_map.get(sort, sort_map['popularity']))

    try:
        page_size = max(1, min(40, int(request.GET.get('page_size', 16) or 16)))
    except ValueError:
        page_size = 16
    paginator = Paginator(qs, page_size)
    page_obj = paginator.get_page(request.GET.get('page'))

    return JsonResponse({
        'ok': True,
        'count': paginator.count,
        'page': page_obj.number,
        'num_pages': paginator.num_pages,
        'results': [
            {
                'id': p.id,
                'name': p.name,
                'slug': p.slug,
                'sku': p.sku,
                'brand': p.brand.name if p.brand else '',
                'category': p.category.name,
                'sub_category': p.sub_category,
                'price': float(p.price),
                'compare_at_price': float(p.compare_at_price) if p.compare_at_price else None,
                'discount_percent': p.discount_percent,
                'rating': round(p.avg_rating or 4.5, 1),
                'review_count': p.rev_count,
                'stock': p.stock,
                'is_demo_data': p.is_demo_data,
                'image_url': p.thumbnail_url,
                'url': p.get_absolute_url(),
            }
            for p in page_obj.object_list
        ],
    })


@require_GET
def api_product_detail(request, slug):
    """REST API returning full product specifications, variants, gallery, and reviews."""
    p = get_object_or_404(
        visible_products_queryset().select_related('category', 'brand', 'seller').prefetch_related('images', 'variants', 'reviews'),
        slug=slug,
    )
    return JsonResponse({
        'ok': True,
        'product': {
            'id': p.id,
            'name': p.name,
            'slug': p.slug,
            'sku': p.sku,
            'brand': p.brand.name if p.brand else '',
            'category': p.category.name,
            'price': float(p.price),
            'compare_at_price': float(p.compare_at_price) if p.compare_at_price else None,
            'discount_percent': p.discount_percent,
            'stock': p.stock,
            'warranty_info': p.warranty_info,
            'return_policy': p.return_policy,
            'specifications': p.specifications,
            'is_demo_data': p.is_demo_data,
            'images': [img.image_url for img in p.images.filter(is_valid=True)] or [p.main_image_url],
            'variants': [
                {
                    'id': v.id,
                    'color_name': v.color_name,
                    'color_hex': v.color_hex,
                    'size_or_storage': v.size_or_storage,
                    'stock': v.stock,
                }
                for v in p.variants.all()
            ],
            'reviews': [
                {'author': r.author_name, 'rating': r.rating, 'comment': r.comment}
                for r in p.reviews.filter(is_approved=True)[:10]
            ],
        },
    })


@require_GET
def api_search_suggest(request):
    """Autocomplete suggestions + user/session search history."""
    q = request.GET.get('q', '').strip()
    products = []
    brands = []
    categories = []

    if q:
        products_qs = (
            visible_products_queryset()
            .filter(
                Q(name__icontains=q)
                | Q(brand__name__icontains=q)
                | Q(sub_category__icontains=q)
                | Q(search_keywords__icontains=q)
            )
            .select_related('category', 'brand')[:6]
        )
        products = [
            {
                'name': p.name,
                'brand': p.brand.name if p.brand else '',
                'category': p.category.name,
                'price': f"{p.price:.0f}",
                'image_url': p.thumbnail_url,
                'url': p.get_absolute_url(),
            }
            for p in products_qs
        ]
        brands = [
            {'name': b.name, 'url': b.get_absolute_url()}
            for b in Brand.objects.filter(name__icontains=q)[:4]
        ]
        categories = [
            {'name': c.name, 'url': c.get_absolute_url()}
            for c in Category.objects.filter(name__icontains=q)[:4]
        ]

    # Recent searches
    if request.user.is_authenticated:
        hist_qs = SearchHistory.objects.filter(user=request.user)
    else:
        skey = request.session.session_key or ''
        hist_qs = SearchHistory.objects.filter(session_key=skey) if skey else SearchHistory.objects.none()

    history = list(dict.fromkeys(hist_qs.values_list('query', flat=True)[:10]))[:5]

    return JsonResponse({
        'ok': True,
        'query': q,
        'products': products,
        'brands': brands,
        'categories': categories,
        'history': history,
    })


@require_GET
def api_check_pincode(request):
    """Validate Indian PIN code delivery availability & optionally save to session."""
    pin = request.GET.get('pin', '').strip()
    info = check_pincode_info(pin)
    if not info['ok']:
        return JsonResponse(info, status=400)
    if request.GET.get('save') == '1':
        request.session['delivery_pincode'] = info['pincode']
        request.session['delivery_city'] = info['region']
        request.session.modified = True
    return JsonResponse(info)


@require_GET
def api_cart_summary(request):
    """JSON representation of the active cart."""
    return JsonResponse({'ok': True, 'cart': Cart(request).to_payload()})


@require_GET
def api_wishlist_summary(request):
    """JSON list of wishlisted product IDs."""
    if request.user.is_authenticated:
        ids = list(WishlistItem.objects.filter(user=request.user).values_list('product_id', flat=True))
    else:
        ids = [int(x) for x in request.session.get('guest_wishlist', []) if str(x).isdigit()]
    return JsonResponse({'ok': True, 'count': len(ids), 'product_ids': ids})


@require_GET
def api_order_status(request, order_number):
    """Authorized JSON endpoint for order tracking status."""
    order = get_object_or_404(Order, order_number=order_number)
    verified = request.session.get('verified_orders', [])
    can_view = (
        is_admin(request.user)
        or (request.user.is_authenticated and order.user_id == request.user.id)
        or order.order_number in verified
    )
    if not can_view:
        return JsonResponse({'ok': False, 'error': 'Authentication required.'}, status=403)
    return JsonResponse({
        'ok': True,
        'order': {
            'order_number': order.order_number,
            'status': order.status,
            'status_display': order.get_status_display(),
            'payment_method': order.get_payment_method_display(),
            'payment_status': order.get_payment_status_display(),
            'refund_status': order.get_refund_status_display(),
            'total': float(order.total),
            'created_at': order.created_at.isoformat(),
        },
    })


def _parse_request_data(request) -> dict:
    """Parse JSON body or POST form payload safely."""
    content_type = (request.content_type or '').lower()
    if 'application/json' in content_type:
        try:
            body = request.body.decode('utf-8') if request.body else '{}'
            parsed = json.loads(body)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}
    return request.POST.dict()


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or '').strip().lower() in {'1', 'true', 'yes', 'on'}


def _promote_default_address(user) -> Address | None:
    """Ensure a user with remaining addresses always has one default address."""
    qs = Address.objects.filter(user=user)
    if qs.filter(is_default=True).exists():
        return qs.filter(is_default=True).first()
    replacement = qs.order_by('-updated_at', '-created_at').first()
    if replacement:
        replacement.is_default = True
        replacement.save(update_fields=['is_default', 'updated_at'])
    return replacement


def _validate_address_payload(data: dict) -> tuple[dict, dict]:
    """Validate incoming address API payload server-side with clear per-field errors."""
    errors: dict[str, str] = {}

    full_name = str(data.get('full_name') or '').strip()
    if not full_name:
        errors['full_name'] = 'Full name is required.'
    elif len(full_name) > 120:
        errors['full_name'] = 'Full name must be 120 characters or fewer.'

    phone_raw = str(data.get('phone_number') or data.get('phone') or '').strip()
    phone = ''
    try:
        phone = normalize_indian_phone(phone_raw)
    except ValidationError as exc:
        errors['phone'] = exc.message

    house_number = str(data.get('house_number') or '').strip()
    if len(house_number) > 120:
        errors['house_number'] = 'House / flat number must be 120 characters or fewer.'

    street_address = str(data.get('street_address') or '').strip()
    if len(street_address) > 220:
        errors['street_address'] = 'Street / road name must be 220 characters or fewer.'

    area = str(data.get('area') or '').strip()
    if len(area) > 140:
        errors['area'] = 'Area / locality must be 140 characters or fewer.'

    landmark = str(data.get('landmark') or '').strip()
    if len(landmark) > 120:
        errors['landmark'] = 'Landmark must be 120 characters or fewer.'

    fallback_line = str(data.get('address_line') or '').strip()
    address_line = compose_address_line(house_number, street_address, area, fallback=fallback_line)
    if not address_line:
        errors['house_number'] = 'House / flat number or street address is required.'

    city = str(data.get('city') or '').strip()
    if not city:
        errors['city'] = 'City is required.'
    elif len(city) > 80:
        errors['city'] = 'City must be 80 characters or fewer.'

    state = str(data.get('state') or '').strip()
    if not state:
        errors['state'] = 'State is required.'
    elif len(state) > 80:
        errors['state'] = 'State must be 80 characters or fewer.'

    pincode_raw = str(data.get('pincode') or data.get('postal_code') or '').strip()
    postal_code = ''
    try:
        postal_code = normalize_indian_pincode(pincode_raw)
    except ValidationError as exc:
        errors['postal_code'] = exc.message

    country = str(data.get('country') or 'India').strip() or 'India'
    if len(country) > 80:
        errors['country'] = 'Country must be 80 characters or fewer.'

    label_raw = str(data.get('address_type') or data.get('label') or 'Home').strip()
    label = 'Home'
    try:
        label = clean_address_type(label_raw)
    except ValidationError as exc:
        errors['label'] = exc.message

    cleaned = {
        'label': label,
        'full_name': full_name,
        'phone': phone,
        'house_number': house_number,
        'street_address': street_address,
        'address_line': address_line,
        'landmark': landmark,
        'area': area,
        'city': city,
        'state': state,
        'postal_code': postal_code,
        'country': country,
        'is_default': _truthy(data.get('is_default')),
    }
    return cleaned, errors


def _sync_address_to_session(request, addr: Address) -> None:
    """Persist selected delivery address & PIN code into checkout/header session."""
    request.session['selected_address_id'] = addr.id
    if addr.postal_code:
        request.session['delivery_pincode'] = addr.postal_code
    if addr.city:
        request.session['delivery_city'] = addr.city
    draft = dict(request.session.get('checkout_draft', {}))
    draft.update({
        'full_name': addr.full_name,
        'phone': addr.phone,
        'address_line': addr.display_address_line,
        'city': addr.city,
        'postal_code': addr.postal_code,
        'country': addr.country,
        'delivery_landmark': addr.landmark,
        'delivery_area': addr.area,
        'delivery_state': addr.state,
        'selected_address_id': addr.id,
    })
    request.session['checkout_draft'] = draft
    request.session.modified = True


@require_http_methods(['GET', 'POST'])
def api_addresses(request):
    """List or create delivery addresses belonging strictly to the authenticated user."""
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'Please sign in to manage saved addresses.'}, status=401)

    if request.method == 'GET':
        addresses = [addr.to_dict() for addr in Address.objects.filter(user=request.user)]
        return JsonResponse({
            'ok': True,
            'addresses': addresses,
            'selected_address_id': request.session.get('selected_address_id'),
        })

    data = _parse_request_data(request)
    cleaned, errors = _validate_address_payload(data)
    if errors:
        return JsonResponse(
            {'ok': False, 'error': 'Please fix the highlighted fields.', 'errors': errors},
            status=400,
        )

    with transaction.atomic():
        has_existing = Address.objects.filter(user=request.user).exists()
        make_default = cleaned['is_default'] or not has_existing
        if make_default:
            Address.objects.filter(user=request.user).update(is_default=False)
        cleaned['is_default'] = make_default
        addr = Address.objects.create(user=request.user, **cleaned)

    if _truthy(data.get('select_for_checkout')):
        _sync_address_to_session(request, addr)

    return JsonResponse({
        'ok': True,
        'message': 'Address saved successfully.',
        'address': addr.to_dict(),
        'addresses': [a.to_dict() for a in Address.objects.filter(user=request.user)],
    }, status=201)


@require_http_methods(['GET', 'PUT', 'PATCH', 'DELETE'])
def api_address_detail(request, address_id: int):
    """Fetch, update, or delete a single address owned by the authenticated user."""
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'Authentication required.'}, status=401)

    addr = Address.objects.filter(id=address_id, user=request.user).first()
    if not addr:
        return JsonResponse({'ok': False, 'error': 'Address not found.'}, status=404)

    if request.method == 'GET':
        return JsonResponse({'ok': True, 'address': addr.to_dict()})

    if request.method == 'DELETE':
        return _delete_owned_address(request, addr)

    return _update_owned_address(request, addr, _parse_request_data(request))


def _update_owned_address(request, addr: Address, data: dict) -> JsonResponse:
    cleaned, errors = _validate_address_payload(data)
    if errors:
        return JsonResponse(
            {'ok': False, 'error': 'Please fix the highlighted fields.', 'errors': errors},
            status=400,
        )

    with transaction.atomic():
        if cleaned['is_default']:
            Address.objects.filter(user=request.user).exclude(id=addr.id).update(is_default=False)
            addr.is_default = True
        elif 'is_default' in data and not cleaned['is_default'] and addr.is_default:
            # Keep at least one default if this is the only address
            if Address.objects.filter(user=request.user).count() > 1:
                addr.is_default = False
        for field in (
            'label', 'full_name', 'phone', 'house_number', 'street_address',
            'address_line', 'landmark', 'area', 'city', 'state', 'postal_code',
            'country',
        ):
            setattr(addr, field, cleaned[field])
        addr.save()
        _promote_default_address(request.user)

    addr.refresh_from_db()
    if request.session.get('selected_address_id') == addr.id or _truthy(data.get('select_for_checkout')):
        _sync_address_to_session(request, addr)

    return JsonResponse({
        'ok': True,
        'message': 'Address updated successfully.',
        'address': addr.to_dict(),
        'addresses': [a.to_dict() for a in Address.objects.filter(user=request.user)],
    })


def _delete_owned_address(request, addr: Address) -> JsonResponse:
    was_default = addr.is_default
    deleted_id = addr.id
    with transaction.atomic():
        addr.delete()
        if was_default:
            _promote_default_address(request.user)

    if request.session.get('selected_address_id') == deleted_id:
        request.session.pop('selected_address_id', None)
        draft = dict(request.session.get('checkout_draft', {}))
        draft.pop('selected_address_id', None)
        request.session['checkout_draft'] = draft
        request.session.modified = True

    return JsonResponse({
        'ok': True,
        'message': 'Address deleted.',
        'addresses': [a.to_dict() for a in Address.objects.filter(user=request.user)],
    })


@require_http_methods(['POST', 'PUT', 'PATCH'])
def api_address_update(request, address_id: int):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'Authentication required.'}, status=401)
    addr = Address.objects.filter(id=address_id, user=request.user).first()
    if not addr:
        return JsonResponse({'ok': False, 'error': 'Address not found.'}, status=404)
    return _update_owned_address(request, addr, _parse_request_data(request))


@require_http_methods(['POST', 'DELETE'])
def api_address_delete(request, address_id: int):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'Authentication required.'}, status=401)
    addr = Address.objects.filter(id=address_id, user=request.user).first()
    if not addr:
        return JsonResponse({'ok': False, 'error': 'Address not found.'}, status=404)
    return _delete_owned_address(request, addr)


@require_POST
def api_address_set_default(request, address_id: int):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'Authentication required.'}, status=401)
    addr = Address.objects.filter(id=address_id, user=request.user).first()
    if not addr:
        return JsonResponse({'ok': False, 'error': 'Address not found.'}, status=404)

    with transaction.atomic():
        Address.objects.filter(user=request.user).update(is_default=False)
        addr.is_default = True
        addr.save(update_fields=['is_default', 'updated_at'])

    return JsonResponse({
        'ok': True,
        'message': f'{addr.label} address set as default.',
        'address': addr.to_dict(),
        'addresses': [a.to_dict() for a in Address.objects.filter(user=request.user)],
    })


@require_POST
def api_address_select(request, address_id: int):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'Authentication required.'}, status=401)
    addr = Address.objects.filter(id=address_id, user=request.user).first()
    if not addr:
        return JsonResponse({'ok': False, 'error': 'Address not found.'}, status=404)

    _sync_address_to_session(request, addr)
    return JsonResponse({
        'ok': True,
        'message': f'Selected {addr.label} address for delivery.',
        'address': addr.to_dict(),
    })
