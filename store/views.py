from datetime import timedelta
import hashlib
import uuid
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Case, Count, ExpressionWrapper, F, FloatField, Q, Value, When
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .api_views import _promote_default_address, check_pincode_info
from .cart import Cart
from .forms import (
    AddressForm,
    CheckoutForm,
    CustomerProfileForm,
    NewsletterForm,
    OrderLookupForm,
    ReturnRequestForm,
    ReviewForm,
    SellerRegisterForm,
    StoreRegisterForm,
)
from .invoice import generate_order_invoice_pdf
from .models import (
    Address,
    Brand,
    Category,
    Coupon,
    CustomerProfile,
    NewsletterSubscriber,
    Order,
    OrderItem,
    PaymentTransaction,
    Product,
    ReturnRequest,
    SearchHistory,
    Seller,
    WishlistItem,
    get_or_create_profile,
)
from .notifications import dispatch_order_confirmations
from .permissions import get_dashboard_url, is_admin, visible_products_queryset
from . import support_chat_rag
from .recommender import (
    ai_intent_recommend,
    get_cart_companion_recommendations,
    get_personalized_recommendations,
    get_related_ai_recommendations,
)

LEGACY_CATEGORY_MAP = {
    'mobiles-computers': 'mobiles-accessories',
    'tv-fridge-electronics': 'electronics',
    'mens-fashion': 'fashion-lifestyle',
    'womens-fashion': 'fashion-lifestyle',
    'home-kitchen-pets': 'furniture-home',
    'beauty-health-grocery': 'books-toys-grocery-auto',
    'sports-fitness-bags-luggage': 'books-toys-grocery-auto',
    'toys-baby-kids-fashion': 'books-toys-grocery-auto',
}


def _is_ajax(request) -> bool:
    return (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
    )


def home(request):
    """Amazon & Flipkart-inspired marketplace homepage with trending, deals, brands, and AI picks."""
    categories = Category.objects.annotate(
        active_count=Count(
            'products',
            filter=Q(products__is_active=True)
            & (
                Q(products__seller__isnull=True)
                | Q(products__seller__approval_status=Seller.STATUS_APPROVED, products__seller__is_active=True)
            ),
        )
    )
    visible_qs = (
        visible_products_queryset()
        .select_related('category', 'brand', 'seller')
        .annotate(avg_rating=Avg('reviews__rating'), rev_count=Count('reviews'))
    )
    trending_products = list(visible_qs.filter(is_trending=True)[:8])
    deals_products = list(visible_qs.filter(is_limited_offer=True)[:4])
    bestseller_products = list(visible_qs.filter(is_bestseller=True)[:8])
    featured_products = list(visible_qs.filter(is_featured=True)[:4])

    viewed_ids = [int(x) for x in request.session.get('viewed_products', []) if str(x).isdigit()]
    recently_viewed = []
    if viewed_ids:
        prod_map = {
            p.id: p
            for p in Product.objects.filter(id__in=viewed_ids, is_active=True)
            .select_related('category', 'brand')
            .annotate(avg_rating=Avg('reviews__rating'), rev_count=Count('reviews'))
        }
        recently_viewed = [prod_map[pid] for pid in viewed_ids if pid in prod_map][:4]

    cart = Cart(request)
    cart_ids = [item['product'].id for item in cart]
    ai_picks = get_personalized_recommendations(request, cart_product_ids=cart_ids, limit=4)

    return render(
        request,
        'store/home.html',
        {
            'categories': categories,
            'trending_products': trending_products,
            'limited_offer_products': deals_products,
            'bestseller_products': bestseller_products,
            'featured_products': featured_products,
            'recently_viewed': recently_viewed,
            'ai_picks': ai_picks,
        },
    )


def catalog(request):
    """Advanced searchable, multi-filterable marketplace catalog."""
    products = (
        visible_products_queryset()
        .select_related('category', 'brand', 'seller')
        .annotate(avg_rating=Avg('reviews__rating'), rev_count=Count('reviews'))
    )
    categories = Category.objects.annotate(
        active_count=Count('products', filter=Q(products__is_active=True))
    )
    brands = Brand.objects.annotate(
        active_count=Count('products', filter=Q(products__is_active=True))
    ).filter(active_count__gt=0)

    raw_cat_slug = request.GET.get('category', '').strip()
    active_category_slug = LEGACY_CATEGORY_MAP.get(raw_cat_slug, raw_cat_slug)
    active_brand_slug = request.GET.get('brand', '').strip()
    active_sub_type = request.GET.get('type', '').strip()
    query = request.GET.get('q', '').strip()
    min_price = request.GET.get('min_price', '').strip()
    max_price = request.GET.get('max_price', '').strip()
    min_rating = request.GET.get('min_rating', '').strip()
    min_discount = request.GET.get('min_discount', '').strip()
    sort_by = request.GET.get('sort', '').strip()
    in_stock_only = request.GET.get('in_stock') == '1'
    offers_only = request.GET.get('offers') == '1'
    deals_only = request.GET.get('deals') == '1'
    show_all = request.GET.get('all') == '1'
    if not sort_by:
        sort_by = 'discount' if deals_only else 'popularity'

    active_category = None
    available_sub_types = []
    if active_category_slug:
        active_category = Category.objects.filter(slug=active_category_slug).first()
        if active_category:
            products = products.filter(category=active_category)
            raw_types = (
                Product.objects.filter(is_active=True, category=active_category)
                .exclude(sub_category='')
                .values_list('sub_category', flat=True)
                .distinct()
            )
            available_sub_types = sorted(set(raw_types))

    active_brand = None
    if active_brand_slug:
        active_brand = Brand.objects.filter(slug=active_brand_slug).first()
        if active_brand:
            products = products.filter(brand=active_brand)

    if active_sub_type:
        products = products.filter(sub_category__iexact=active_sub_type)

    if query:
        terms = [t.strip() for t in query.split() if t.strip()]
        for term in terms:
            variants = {term}
            low = term.lower()
            if low.endswith('s') and len(low) > 3:
                variants.add(low[:-1])
            elif not low.endswith('s'):
                variants.add(low + 's')
            if low in ('tshirt', 't-shirt', 'tee'):
                variants.update({'tshirt', 't-shirt'})
            if low in ('lower', 'joggers', 'track'):
                variants.update({'lower', 'joggers', 'track'})
            if low in ('pant', 'pants', 'trouser', 'trousers', 'chino', 'chinos'):
                variants.update({'pant', 'trousers', 'chino'})

            term_q = Q()
            for v in variants:
                term_q |= (
                    Q(name__icontains=v)
                    | Q(brand__name__icontains=v)
                    | Q(sub_category__icontains=v)
                    | Q(search_keywords__icontains=v)
                    | Q(subtitle__icontains=v)
                    | Q(description__icontains=v)
                    | Q(materials__icontains=v)
                    | Q(category__name__icontains=v)
                )
            products = products.filter(term_q)

    try:
        if min_price:
            products = products.filter(price__gte=float(min_price))
        if max_price:
            products = products.filter(price__lte=float(max_price))
    except ValueError:
        messages.warning(request, 'Ignored invalid price range filter.')

    if min_rating:
        try:
            products = products.filter(avg_rating__gte=float(min_rating))
        except ValueError:
            pass

    if in_stock_only:
        products = products.filter(stock__gt=0)

    if offers_only:
        products = products.filter(is_limited_offer=True)

    if deals_only:
        products = products.filter(Q(compare_at_price__gt=F('price')) | Q(is_limited_offer=True))

    products = products.annotate(
        discount_pct=Case(
            When(
                compare_at_price__gt=F('price'),
                then=ExpressionWrapper(
                    (F('compare_at_price') - F('price')) * 100.0 / F('compare_at_price'),
                    output_field=FloatField(),
                ),
            ),
            default=Value(0.0),
            output_field=FloatField(),
        )
    )

    sort_map = {
        'popularity': ('-popularity_score', '-is_featured', '-created_at'),
        'discount': ('-discount_pct', '-is_limited_offer', '-popularity_score'),
        'featured': ('-is_featured', '-popularity_score', '-created_at'),
        'price_asc': ('price', 'name'),
        'price_desc': ('-price', 'name'),
        'newest': ('-created_at',),
    }
    products = products.order_by(*sort_map.get(sort_by, sort_map['popularity']))

    # Optional discount percentage filter applied cleanly while keeping QuerySet pagination if unused
    if min_discount:
        try:
            min_disc_val = int(min_discount)
            filtered_ids = [p.id for p in products if p.discount_percent >= min_disc_val]
            products = products.filter(id__in=filtered_ids)
        except ValueError:
            pass

    page_size = max(1, products.count()) if show_all else 12
    paginator = Paginator(products, page_size)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Save SearchHistory
    if query:
        if not request.session.session_key:
            request.session.save()
        SearchHistory.objects.create(
            user=request.user if request.user.is_authenticated else None,
            session_key=request.session.session_key or '',
            query=query[:120],
            category_slug=active_category_slug,
            results_count=paginator.count,
        )

    # Compute active filter count for the Filter button badge
    active_filter_count = sum([
        bool(active_category_slug),
        bool(active_brand_slug),
        bool(min_price or max_price),
        bool(min_rating),
        bool(min_discount),
        bool(query),
        bool(in_stock_only),
        bool(offers_only),
    ])

    # Preserve all active query parameters across pagination links
    pagination_params = request.GET.copy()
    pagination_params.pop('page', None)
    pagination_query = pagination_params.urlencode()

    # Clear All resets filter parameters while keeping sort selection if explicitly set
    raw_sort_param = request.GET.get('sort', '').strip()
    clear_filters_url = f"{reverse('store:catalog')}?sort={quote(raw_sort_param)}" if raw_sort_param else reverse('store:catalog')

    return render(
        request,
        'store/catalog.html',
        {
            'page_obj': page_obj,
            'products': page_obj.object_list,
            'categories': categories,
            'brands': brands,
            'active_category': active_category,
            'active_category_slug': active_category_slug,
            'active_brand': active_brand,
            'active_brand_slug': active_brand_slug,
            'active_sub_type': active_sub_type,
            'available_sub_types': available_sub_types,
            'query': query,
            'min_price': min_price,
            'max_price': max_price,
            'min_rating': min_rating,
            'min_discount': min_discount,
            'sort_by': sort_by,
            'in_stock_only': in_stock_only,
            'offers_only': offers_only,
            'deals_only': deals_only,
            'show_all': show_all,
            'total_count': paginator.count,
            'active_filter_count': active_filter_count,
            'pagination_query': pagination_query,
            'clear_filters_url': clear_filters_url,
        },
    )


def ai_finder(request):
    """Interactive AI Shopping Assistant powered by Gemini LLM + Product Catalog RAG.

    Reuses the embedded ChromaDB vector store and Gemini client from
    `store.support_chat_rag`, falling back seamlessly to local TF-IDF ranking
    (`ai_intent_recommend`) when the LLM or vector store is unavailable.
    """
    prompt = request.GET.get('prompt', '').strip()[:500]
    category_slug = request.GET.get('category', '').strip()
    categories = Category.objects.all()

    if prompt:
        analysis = None
        if getattr(settings, 'CHATBOT_MODE', 'embedded').strip().lower() != 'remote':
            try:
                candidate = support_chat_rag.recommend_products_with_llm_rag(
                    prompt,
                    category_slug=category_slug,
                    limit=8,
                )
                if candidate.get('results') or candidate.get('ai_summary'):
                    analysis = candidate
            except support_chat_rag.ChatbotUnavailableError:
                analysis = None
            except Exception:
                import logging
                logging.getLogger(__name__).exception('LLM AI Finder failed; falling back to local recommender')
                analysis = None

        if analysis is None:
            analysis = ai_intent_recommend(prompt, category_slug=category_slug, limit=8)
            analysis['engine'] = 'local_fallback'
            analysis['ai_summary'] = ''
    else:
        analysis = {
            'results': get_personalized_recommendations(request, limit=4),
            'max_budget': None,
            'expanded_terms': [],
            'engine': 'personalized',
            'ai_summary': '',
        }

    if _is_ajax(request):
        return JsonResponse({
            'ok': True,
            'prompt': prompt,
            'engine': analysis.get('engine', 'local_fallback'),
            'ai_summary': analysis.get('ai_summary', ''),
            'max_budget': analysis['max_budget'],
            'results': [
                {
                    'id': rec['product'].id,
                    'name': rec['product'].name,
                    'category': rec['product'].category.name,
                    'price': f"{rec['product'].price:.2f}",
                    'url': rec['product'].get_absolute_url(),
                    'image_url': rec['product'].thumbnail_url,
                    'match_pct': rec['match_pct'],
                    'reason': rec['reason'],
                }
                for rec in analysis['results']
            ],
        })

    return render(
        request,
        'store/ai_finder.html',
        {
            'prompt': prompt,
            'category_slug': category_slug,
            'categories': categories,
            'recommendations': analysis['results'],
            'max_budget': analysis['max_budget'],
            'ai_engine': analysis.get('engine', 'personalized'),
            'ai_summary': analysis.get('ai_summary', ''),
            'sample_prompts': [
                'iPhone or Samsung 5G smartphone',
                'MacBook or gaming laptop under ₹120000',
                'Men shirt pant tshirt lower',
                'Gift for fitness lover under ₹5000',
                'Smart TV and double door fridge',
                'Skincare serum and organic matcha',
            ],
        },
    )


def product_detail(request, slug):
    """Product detail page with gallery, image zoom, variants, PIN delivery, specs, reviews & AI pairings."""
    product = get_object_or_404(
        visible_products_queryset().select_related('category', 'brand', 'seller').prefetch_related('images', 'variants'),
        slug=slug,
    )

    viewed = [int(x) for x in request.session.get('viewed_products', []) if str(x).isdigit()]
    viewed = [product.id] + [pid for pid in viewed if pid != product.id]
    request.session['viewed_products'] = viewed[:10]

    reviews = product.reviews.filter(is_approved=True)

    if request.method == 'POST':
        review_form = ReviewForm(request.POST)
        if review_form.is_valid():
            review = review_form.save(commit=False)
            review.product = product
            if request.user.is_authenticated:
                review.user = request.user
            review.save()
            messages.success(request, 'Thank you — your review has been published.')
            return redirect(product.get_absolute_url())
    else:
        initial = {}
        if request.user.is_authenticated:
            initial['author_name'] = request.user.get_full_name() or request.user.username
        review_form = ReviewForm(initial=initial)

    ai_related = get_related_ai_recommendations(product, limit=4)
    gallery = list(product.images.filter(is_valid=True))
    pincode_info = check_pincode_info(request.session.get('delivery_pincode', '400001'))

    return render(
        request,
        'store/product_detail.html',
        {
            'product': product,
            'gallery': gallery,
            'variants': product.variants.all(),
            'reviews': reviews,
            'review_form': review_form,
            'ai_related': ai_related,
            'pincode_info': pincode_info,
        },
    )


def cart_detail(request):
    """Full shopping bag view with quantity editing, coupons, delivery selector & AI companions."""
    cart = Cart(request)
    cart_ids = [item['product'].id for item in cart]
    ai_companions = get_cart_companion_recommendations(
        cart_ids,
        amount_to_free_shipping=float(cart.amount_to_free_shipping),
        limit=4,
    ) if cart_ids else []
    available_coupons = Coupon.objects.filter(is_active=True)[:4]
    return render(
        request,
        'store/cart.html',
        {'ai_companions': ai_companions, 'available_coupons': available_coupons},
    )


@require_POST
def cart_add(request, product_id):
    """Add a product to the session/DB cart."""
    product = get_object_or_404(Product, id=product_id, is_active=True)
    cart = Cart(request)

    if product.stock <= 0:
        msg = f'{product.name} is currently out of stock.'
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'message': msg, 'cart': cart.to_payload()}, status=400)
        messages.error(request, msg)
        return redirect(product.get_absolute_url())

    try:
        quantity = int(request.POST.get('quantity', 1))
    except (TypeError, ValueError):
        quantity = 1
    quantity = max(1, quantity)

    override = request.POST.get('override') == '1'
    final_qty = cart.add(product, quantity=quantity, override_quantity=override)
    msg = f'Added {product.name} (qty {final_qty}) to your bag.'

    if _is_ajax(request):
        return JsonResponse({'ok': True, 'message': msg, 'cart': cart.to_payload()})

    messages.success(request, msg)
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or 'store:cart_detail'
    return redirect(next_url)


@require_POST
def cart_update(request, product_id):
    """Set exact quantity for an item in the cart (or remove if <= 0)."""
    product = get_object_or_404(Product, id=product_id, is_active=True)
    cart = Cart(request)

    try:
        quantity = int(request.POST.get('quantity', 1))
    except (TypeError, ValueError):
        quantity = 1

    if quantity <= 0:
        cart.remove(product.id)
        msg = f'Removed {product.name} from your bag.'
    else:
        cart.add(product, quantity=quantity, override_quantity=True)
        msg = f'Updated {product.name} quantity.'

    if _is_ajax(request):
        return JsonResponse({'ok': True, 'message': msg, 'cart': cart.to_payload()})

    messages.info(request, msg)
    return redirect('store:cart_detail')


@require_POST
def cart_remove(request, product_id):
    """Remove a product from the cart."""
    cart = Cart(request)
    cart.remove(product_id)
    msg = 'Item removed from your bag.'

    if _is_ajax(request):
        return JsonResponse({'ok': True, 'message': msg, 'cart': cart.to_payload()})

    messages.info(request, msg)
    return redirect('store:cart_detail')


@require_POST
def cart_apply_promo(request):
    """Apply or clear a coupon code on the cart."""
    cart = Cart(request)
    code = request.POST.get('promo_code', '').strip()
    ok = cart.apply_promo(code)

    if ok:
        msg = f'Coupon {cart.promo_code} applied!' if cart.promo_code else 'Coupon cleared.'
    else:
        msg = 'Invalid or ineligible coupon code. Try AYODHYA10, WELCOME15, or FLAT500.'

    if _is_ajax(request):
        return JsonResponse({'ok': ok, 'message': msg, 'cart': cart.to_payload()}, status=200 if ok else 400)

    if ok:
        messages.success(request, msg)
    else:
        messages.error(request, msg)
    return redirect(request.POST.get('next') or 'store:cart_detail')


@require_POST
def cart_set_delivery(request):
    """Update delivery speed preference (standard vs express)."""
    cart = Cart(request)
    option = request.POST.get('delivery_option', 'standard')
    cart.set_delivery_option(option)
    if _is_ajax(request):
        return JsonResponse({'ok': True, 'cart': cart.to_payload()})
    return redirect(request.POST.get('next') or 'store:checkout')


def wishlist_view(request):
    """Display saved wishlist products (DB for logged-in users, session for guests)."""
    if request.user.is_authenticated:
        items = WishlistItem.objects.filter(user=request.user).select_related('product__category', 'product__brand')
        products = [w.product for w in items if w.product.is_active]
    else:
        ids = [int(x) for x in request.session.get('guest_wishlist', []) if str(x).isdigit()]
        products = list(Product.objects.filter(id__in=ids, is_active=True).select_related('category', 'brand'))

    return render(request, 'store/wishlist.html', {'products': products})


@require_POST
def wishlist_toggle(request, product_id):
    """Toggle a product in the user's or guest's wishlist."""
    product = get_object_or_404(Product, id=product_id, is_active=True)

    if request.user.is_authenticated:
        obj = WishlistItem.objects.filter(user=request.user, product=product).first()
        if obj:
            obj.delete()
            saved = False
            msg = f'Removed {product.name} from your wishlist.'
        else:
            WishlistItem.objects.create(user=request.user, product=product)
            saved = True
            msg = f'Saved {product.name} to your wishlist.'
        count = WishlistItem.objects.filter(user=request.user).count()
    else:
        guest_ids = [int(x) for x in request.session.get('guest_wishlist', []) if str(x).isdigit()]
        if product.id in guest_ids:
            guest_ids = [pid for pid in guest_ids if pid != product.id]
            saved = False
            msg = f'Removed {product.name} from your wishlist.'
        else:
            guest_ids.append(product.id)
            saved = True
            msg = f'Saved {product.name} to your wishlist.'
        request.session['guest_wishlist'] = guest_ids
        request.session.modified = True
        count = len(guest_ids)

    if _is_ajax(request):
        return JsonResponse({'ok': True, 'saved': saved, 'count': count, 'message': msg})

    messages.info(request, msg)
    return redirect(request.META.get('HTTP_REFERER') or 'store:wishlist')


@require_POST
def wishlist_move_to_cart(request, product_id):
    """Move a wishlist item straight into the shopping cart."""
    product = get_object_or_404(Product, id=product_id, is_active=True)
    cart = Cart(request)
    if product.stock > 0:
        cart.add(product, quantity=1)
        if request.user.is_authenticated:
            WishlistItem.objects.filter(user=request.user, product=product).delete()
        else:
            guest_ids = [int(x) for x in request.session.get('guest_wishlist', []) if str(x).isdigit()]
            request.session['guest_wishlist'] = [pid for pid in guest_ids if pid != product.id]
            request.session.modified = True
        messages.success(request, f'Moved {product.name} to your bag.')
    else:
        messages.error(request, f'{product.name} is currently out of stock.')
    return redirect('store:wishlist')


@require_POST
def set_location_pincode(request):
    """Save customer's delivery PIN code from header location modal/bar."""
    pin = request.POST.get('pincode', '').strip()
    info = check_pincode_info(pin)
    if info['ok']:
        request.session['delivery_pincode'] = info['pincode']
        request.session['delivery_city'] = info['region']
        messages.success(request, info['message'])
    else:
        messages.error(request, info['error'])
    return redirect(request.META.get('HTTP_REFERER') or 'store:home')


def _award_order_rewards(order: Order) -> None:
    """Credit 5% reward points (min 25 pts) to signed-in customer profiles."""
    if not order.user_id:
        return
    profile = get_or_create_profile(order.user)
    if not profile:
        return
    earned = max(25, int(float(order.total) * 0.05))
    profile.reward_points += earned
    profile.total_saved += order.discount_amount
    profile.save(update_fields=['reward_points', 'total_saved', 'updated_at'])


def _remember_verified_order(request, order_number: str) -> None:
    verified = request.session.get('verified_orders', [])
    if order_number not in verified:
        verified.append(order_number)
        request.session['verified_orders'] = verified


def _restore_cart_from_order(order: Order, cart: Cart) -> None:
    """Restore cart items if a pending UPI/Razorpay payment expires or is cancelled."""
    if len(cart) > 0:
        return
    for item in order.items.select_related('product'):
        if item.product and item.product.is_active and item.product.stock > 0:
            cart.add(item.product, quantity=item.quantity, override_quantity=True)
    if order.promo_code:
        cart.apply_promo(order.promo_code)


def _expire_upi_order(order: Order, cart: Cart) -> None:
    if order.payment_status == Order.PAY_PENDING:
        order.payment_status = Order.PAY_EXPIRED
        order.status = Order.STATUS_CANCELLED
        order.save(update_fields=['payment_status', 'status'])
    _restore_cart_from_order(order, cart)


def _build_upi_qr_svg(payload: str) -> str:
    """Render a crisp 25x25 architectural SVG QR matrix seeded by the UPI payload."""
    size = 25
    digest = hashlib.sha256(payload.encode('utf-8')).digest()
    bits = []
    while len(bits) < size * size:
        digest = hashlib.sha256(digest).digest()
        for byte in digest:
            for shift in range(8):
                bits.append((byte >> shift) & 1)

    def in_finder(r: int, c: int, top: int, left: int) -> int | None:
        if top <= r < top + 7 and left <= c < left + 7:
            dr, dc = r - top, c - left
            if dr in (0, 6) or dc in (0, 6):
                return 1
            if 2 <= dr <= 4 and 2 <= dc <= 4:
                return 1
            return 0
        return None

    rects = []
    for r in range(size):
        for c in range(size):
            val = (
                in_finder(r, c, 0, 0)
                if in_finder(r, c, 0, 0) is not None
                else in_finder(r, c, 0, size - 7)
                if in_finder(r, c, 0, size - 7) is not None
                else in_finder(r, c, size - 7, 0)
                if in_finder(r, c, size - 7, 0) is not None
                else bits[r * size + c]
            )
            if val:
                rects.append(f'<rect x="{c + 2}" y="{r + 2}" width="1" height="1" rx="0.15"/>')

    vb = size + 4
    return (
        f'<svg viewBox="0 0 {vb} {vb}" xmlns="http://www.w3.org/2000/svg" '
        f'role="img" aria-label="UPI Payment QR Code" style="width:100%;height:100%;background:#ffffff;fill:#18181b;">'
        f'{"".join(rects)}</svg>'
    )


def _decrement_stock(product: Product, requested_qty: int) -> int:
    """Atomically decrement product stock (and cap variant stock in sync) inside a transaction."""
    locked_product = Product.objects.select_for_update().get(id=product.id)
    qty = min(int(requested_qty), max(locked_product.stock, 0))
    if qty <= 0:
        return 0
    new_stock = locked_product.stock - qty
    Product.objects.filter(id=locked_product.id).update(stock=F('stock') - qty)
    # Keep ProductVariant.stock from staying higher than remaining Product.stock
    locked_product.variants.filter(stock__gt=new_stock).update(stock=new_stock)
    return qty


@login_required(login_url='store:login')
def checkout(request):
    """Multi-method checkout supporting saved addresses, delivery speed, coupons & 5 payment gateways."""
    cart = Cart(request)
    if len(cart) == 0:
        messages.warning(request, 'Your bag is empty. Add a product before checking out.')
        return redirect('store:catalog')

    saved_addresses = (
        list(Address.objects.filter(user=request.user))
        if request.user.is_authenticated
        else []
    )
    session_selected_id = request.session.get('selected_address_id')
    selected_addr = next((a for a in saved_addresses if a.id == session_selected_id), None)
    default_addr = selected_addr or next((a for a in saved_addresses if a.is_default), saved_addresses[0] if saved_addresses else None)

    initial = dict(request.session.get('checkout_draft', {}))
    initial.setdefault('delivery_option', cart.delivery_option)
    if request.user.is_authenticated:
        initial.setdefault('full_name', request.user.get_full_name() or request.user.username)
        initial.setdefault('email', request.user.email)
        if default_addr and 'address_line' not in initial:
            initial['full_name'] = default_addr.full_name
            initial['phone'] = default_addr.phone
            initial['address_line'] = default_addr.display_address_line
            initial['city'] = default_addr.city
            initial['postal_code'] = default_addr.postal_code
            initial['country'] = default_addr.country
            initial['selected_address_id'] = default_addr.id
            initial['delivery_landmark'] = default_addr.landmark
            initial['delivery_area'] = default_addr.area
            initial['delivery_state'] = default_addr.state

    if request.method == 'POST':
        form = CheckoutForm(request.POST)
        if form.is_valid():
            method = form.cleaned_data['payment_method']
            delivery_opt = form.cleaned_data.get('delivery_option', 'standard')
            cart.set_delivery_option(delivery_opt)

            # Resolve selected saved address strictly scoped to authenticated user
            selected_address_obj = None
            raw_sel_id = form.cleaned_data.get('selected_address_id')
            if request.user.is_authenticated and raw_sel_id:
                selected_address_obj = Address.objects.filter(id=raw_sel_id, user=request.user).first()

            del_landmark = (form.cleaned_data.get('delivery_landmark') or (selected_address_obj.landmark if selected_address_obj else '')).strip()
            del_area = (form.cleaned_data.get('delivery_area') or (selected_address_obj.area if selected_address_obj else '')).strip()
            del_state = (form.cleaned_data.get('delivery_state') or (selected_address_obj.state if selected_address_obj else '')).strip()

            request.session['checkout_draft'] = {
                'full_name': form.cleaned_data['full_name'],
                'email': form.cleaned_data['email'],
                'phone': form.cleaned_data['phone'],
                'address_line': form.cleaned_data['address_line'],
                'city': form.cleaned_data['city'],
                'postal_code': form.cleaned_data['postal_code'],
                'country': form.cleaned_data['country'],
                'notes': form.cleaned_data['notes'],
                'delivery_option': delivery_opt,
                'payment_method': method,
                'selected_address_id': selected_address_obj.id if selected_address_obj else None,
                'delivery_landmark': del_landmark,
                'delivery_area': del_area,
                'delivery_state': del_state,
            }

            if request.user.is_authenticated and form.cleaned_data.get('save_address') and not selected_address_obj:
                existing_match = Address.objects.filter(
                    user=request.user,
                    address_line__iexact=form.cleaned_data['address_line'],
                    postal_code=form.cleaned_data['postal_code'],
                ).first()
                if existing_match:
                    selected_address_obj = existing_match
                else:
                    selected_address_obj = Address.objects.create(
                        user=request.user,
                        full_name=form.cleaned_data['full_name'],
                        phone=form.cleaned_data['phone'],
                        address_line=form.cleaned_data['address_line'],
                        landmark=del_landmark,
                        area=del_area,
                        city=form.cleaned_data['city'],
                        state=del_state or 'Maharashtra',
                        postal_code=form.cleaned_data['postal_code'],
                        country=form.cleaned_data['country'],
                        is_default=not Address.objects.filter(user=request.user).exists(),
                    )

            with transaction.atomic():
                order = form.save(commit=False)
                if request.user.is_authenticated:
                    order.user = request.user
                order.selected_address = selected_address_obj
                order.delivery_landmark = del_landmark
                order.delivery_area = del_area
                order.delivery_state = del_state
                order.promo_code = cart.promo_code
                order.delivery_option = delivery_opt
                order.subtotal = cart.subtotal
                order.discount_amount = cart.discount_amount
                order.shipping_cost = cart.shipping_cost
                order.total = cart.total
                order.payment_method = method

                # Deferred payment gateways (UPI 15-min & Razorpay Test Sandbox)
                if method in (Order.PAYMENT_UPI, Order.PAYMENT_RAZORPAY):
                    order.status = Order.STATUS_PENDING
                    order.payment_status = Order.PAY_PENDING
                    if method == Order.PAYMENT_UPI:
                        order.upi_id = (form.cleaned_data.get('upi_id') or '').strip()
                        order.upi_expires_at = timezone.now() + timedelta(minutes=15)
                    order.save()

                    for item in cart:
                        OrderItem.objects.create(
                            order=order,
                            product=item['product'],
                            product_name=item['product'].name,
                            unit_price=item['price'],
                            quantity=item['quantity'],
                        )

                    _remember_verified_order(request, order.order_number)
                    if method == Order.PAYMENT_RAZORPAY:
                        return redirect('store:razorpay_sandbox', order_number=order.order_number)
                    return redirect('store:upi_payment', order_number=order.order_number)

                # Instant confirmation methods: Card, Net Banking, COD
                order.status = Order.STATUS_CONFIRMED
                if method == Order.PAYMENT_CARD:
                    order.payment_status = Order.PAY_PAID
                    order.card_last4 = form.cleaned_data.get('card_last4', '')
                    order.card_brand = form.cleaned_data.get('card_brand', 'Card')
                    order.payment_reference = f"CARD-{uuid.uuid4().hex[:8].upper()}"
                    order.paid_at = timezone.now()
                elif method == Order.PAYMENT_NETBANKING:
                    order.payment_status = Order.PAY_PAID
                    order.netbanking_bank = form.cleaned_data.get('netbanking_bank', '')
                    order.payment_reference = f"NB-{uuid.uuid4().hex[:8].upper()}"
                    order.paid_at = timezone.now()
                else:
                    order.payment_status = Order.PAY_COD_DUE
                    order.payment_reference = f"COD-{uuid.uuid4().hex[:8].upper()}"

                order.save()

                created_items = 0
                for item in cart:
                    qty = _decrement_stock(item['product'], item['quantity'])
                    if qty <= 0:
                        continue
                    OrderItem.objects.create(
                        order=order,
                        product=item['product'],
                        product_name=item['product'].name,
                        unit_price=item['product'].price,
                        quantity=qty,
                    )
                    created_items += 1
                if created_items == 0:
                    order.delete()
                    messages.error(request, 'Selected items are currently out of stock. Please update your bag.')
                    return redirect('store:cart_detail')

                PaymentTransaction.objects.create(
                    order=order,
                    gateway=method,
                    transaction_id=order.payment_reference,
                    amount=order.total,
                    status='captured' if order.payment_status == Order.PAY_PAID else 'cod_pending',
                    metadata={
                        'card_brand': order.card_brand,
                        'card_last4': order.card_last4,
                        'bank': order.netbanking_bank,
                    },
                )

                cart.clear()
                request.session.pop('checkout_draft', None)
                _remember_verified_order(request, order.order_number)
                _award_order_rewards(order)

            dispatch_order_confirmations(order)
            return redirect('store:order_success', order_number=order.order_number)
    else:
        form = CheckoutForm(initial=initial)

    return render(
        request,
        'store/checkout.html',
        {
            'form': form,
            'saved_addresses': saved_addresses,
            'selected_address_id': (
                int(form['selected_address_id'].value())
                if str(form['selected_address_id'].value() or '').isdigit()
                else (default_addr.id if default_addr else None)
            ),
            'razorpay_key_id': getattr(settings, 'RAZORPAY_KEY_ID', ''),
        },
    )


@login_required(login_url='store:login')
def razorpay_sandbox(request, order_number):
    """Test-mode Razorpay Sandbox gateway screen (authorize or simulate failure -> checkout)."""
    order = get_object_or_404(
        Order.objects.prefetch_related('items__product'),
        order_number=order_number,
        payment_method=Order.PAYMENT_RAZORPAY,
    )
    verified = request.session.get('verified_orders', [])
    if not (
        request.user.is_staff
        or (request.user.is_authenticated and order.user_id == request.user.id)
        or order.order_number in verified
    ):
        messages.warning(request, 'Unable to access this payment session.')
        return redirect('store:checkout')

    if order.payment_status == Order.PAY_PAID:
        return redirect('store:order_success', order_number=order.order_number)

    cart = Cart(request)
    if request.method == 'POST':
        action = request.POST.get('action', 'authorize')
        if action == 'fail':
            order.payment_status = Order.PAY_EXPIRED
            order.status = Order.STATUS_CANCELLED
            order.save(update_fields=['payment_status', 'status'])
            _restore_cart_from_order(order, cart)
            messages.error(request, 'Razorpay test payment cancelled or declined. Please retry checkout.')
            return redirect('store:checkout')

        with transaction.atomic():
            locked = Order.objects.select_for_update().get(id=order.id)
            for item in locked.items.select_related('product'):
                if item.product:
                    _decrement_stock(item.product, item.quantity)

            rzp_id = f"pay_test_{uuid.uuid4().hex[:10]}"
            locked.status = Order.STATUS_CONFIRMED
            locked.payment_status = Order.PAY_PAID
            locked.razorpay_payment_id = rzp_id
            locked.payment_reference = rzp_id
            locked.paid_at = timezone.now()
            locked.save()

            PaymentTransaction.objects.create(
                order=locked,
                gateway='razorpay_test',
                transaction_id=rzp_id,
                amount=locked.total,
                status='captured',
                metadata={'mode': 'sandbox_test'},
            )
            cart.clear()
            request.session.pop('checkout_draft', None)
            order = locked
            _award_order_rewards(order)

        dispatch_order_confirmations(order)
        return redirect('store:order_success', order_number=order.order_number)

    return render(
        request,
        'store/razorpay_sandbox.html',
        {'order': order, 'razorpay_key': getattr(settings, 'RAZORPAY_KEY_ID', '') or 'rzp_test_demo'},
    )


@login_required(login_url='store:login')
def upi_payment(request, order_number):
    """15-minute active UPI payment gateway screen with countdown and checkout redirect on expiry."""
    order = get_object_or_404(
        Order.objects.prefetch_related('items__product'),
        order_number=order_number,
        payment_method=Order.PAYMENT_UPI,
    )
    verified = request.session.get('verified_orders', [])
    if not (
        request.user.is_staff
        or (request.user.is_authenticated and order.user_id == request.user.id)
        or order.order_number in verified
    ):
        messages.warning(request, 'Unable to access this payment session.')
        return redirect('store:checkout')

    if order.payment_status == Order.PAY_PAID:
        return redirect('store:order_success', order_number=order.order_number)

    cart = Cart(request)
    is_expired = (
        order.payment_status == Order.PAY_EXPIRED
        or not order.upi_expires_at
        or timezone.now() >= order.upi_expires_at
    )

    if is_expired:
        _expire_upi_order(order, cart)
        messages.warning(
            request,
            'Your 15-minute UPI payment session expired. You have been redirected back to checkout.',
        )
        return redirect('store:checkout')

    if request.method == 'POST':
        action = request.POST.get('action', 'confirm')
        if action == 'cancel':
            _expire_upi_order(order, cart)
            messages.info(request, 'UPI payment cancelled. You can choose any payment method below.')
            return redirect('store:checkout')

        vpa = request.POST.get('upi_id', '').strip()
        if vpa and '@' not in vpa:
            messages.error(request, 'Please enter a valid UPI ID (e.g. name@okaxis) or scan the QR code.')
        else:
            with transaction.atomic():
                locked_order = Order.objects.select_for_update().get(id=order.id)
                if not locked_order.upi_expires_at or timezone.now() >= locked_order.upi_expires_at:
                    _expire_upi_order(locked_order, cart)
                    messages.warning(
                        request,
                        'The 15-minute UPI payment window expired before confirmation. Please retry checkout.',
                    )
                    return redirect('store:checkout')

                for item in locked_order.items.select_related('product'):
                    if item.product:
                        _decrement_stock(item.product, item.quantity)

                if vpa:
                    locked_order.upi_id = vpa
                locked_order.status = Order.STATUS_CONFIRMED
                locked_order.payment_status = Order.PAY_PAID
                locked_order.payment_reference = f"UPI-{uuid.uuid4().hex[:8].upper()}"
                locked_order.paid_at = timezone.now()
                locked_order.save()

                PaymentTransaction.objects.create(
                    order=locked_order,
                    gateway='upi',
                    transaction_id=locked_order.payment_reference,
                    amount=locked_order.total,
                    status='captured',
                    metadata={'upi_id': locked_order.upi_id},
                )

                cart.clear()
                request.session.pop('checkout_draft', None)
                order = locked_order
                _award_order_rewards(order)

            dispatch_order_confirmations(order)
            return redirect('store:order_success', order_number=order.order_number)

    upi_link = (
        f"upi://pay?pa={quote(settings.KOVA_UPI_VPA)}"
        f"&pn={quote(settings.KOVA_UPI_MERCHANT)}"
        f"&am={order.total:.2f}&cu=INR&tn={quote(order.order_number)}"
    )
    return render(
        request,
        'store/upi_payment.html',
        {
            'order': order,
            'seconds_remaining': order.upi_seconds_remaining,
            'expires_at_iso': order.upi_expires_at.isoformat(),
            'upi_vpa': settings.KOVA_UPI_VPA,
            'upi_deep_link': upi_link,
            'qr_svg': _build_upi_qr_svg(upi_link),
        },
    )


def order_success(request, order_number):
    """Unique per-order animated confirmation receipt after payment/COD confirmation."""
    order = get_object_or_404(Order.objects.prefetch_related('items__product'), order_number=order_number)
    if order.payment_method == Order.PAYMENT_UPI and order.payment_status == Order.PAY_PENDING:
        return redirect('store:upi_payment', order_number=order.order_number)
    if order.payment_method == Order.PAYMENT_RAZORPAY and order.payment_status == Order.PAY_PENDING:
        return redirect('store:razorpay_sandbox', order_number=order.order_number)
    if order.payment_status == Order.PAY_EXPIRED:
        messages.warning(request, 'This payment session expired. Please place your order again.')
        return redirect('store:checkout')

    digest = hashlib.sha256(order.order_number.encode('utf-8')).hexdigest()
    seed_int = int(digest[:8], 16)
    palettes = [
        {'name': 'Saffron Crest', 'primary': '#c26d4a', 'secondary': '#d4a373', 'bg': '#fbf3ec'},
        {'name': 'Royal Emerald', 'primary': '#2d5a3c', 'secondary': '#84a98c', 'bg': '#eef7f1'},
        {'name': 'Midnight Brass', 'primary': '#18181b', 'secondary': '#c9975b', 'bg': '#f4f1ea'},
        {'name': 'Copper Lotus', 'primary': '#9a3412', 'secondary': '#e6a88c', 'bg': '#fdf2ed'},
    ]
    theme = palettes[seed_int % len(palettes)]
    earned_points = max(25, int(float(order.total) * 0.05))

    return render(
        request,
        'store/order_success.html',
        {
            'order': order,
            'order_seed': seed_int,
            'order_signature': f"{digest[:4].upper()}-{digest[4:8].upper()}",
            'order_theme': theme,
            'earned_points': earned_points,
        },
    )


def orders_hub(request):
    """Order history for signed-in users + guest order lookup by number and email."""
    user_orders = (
        Order.objects.filter(user=request.user).prefetch_related('items')
        if request.user.is_authenticated
        else Order.objects.none()
    )

    if request.method == 'POST':
        lookup_form = OrderLookupForm(request.POST)
        if lookup_form.is_valid():
            order_number = lookup_form.cleaned_data['order_number'].strip().upper()
            email = lookup_form.cleaned_data['email'].strip().lower()
            order = Order.objects.filter(order_number=order_number, email__iexact=email).first()
            if order:
                _remember_verified_order(request, order.order_number)
                return redirect('store:order_detail', order_number=order.order_number)
            messages.error(request, 'No matching order was found for that number and email.')
    else:
        lookup_form = OrderLookupForm()

    return render(
        request,
        'store/orders.html',
        {'user_orders': user_orders, 'lookup_form': lookup_form},
    )


def _can_access_order(request, order: Order) -> bool:
    verified = request.session.get('verified_orders', [])
    return (
        is_admin(request.user)
        or (request.user.is_authenticated and order.user_id == request.user.id)
        or order.order_number in verified
    )


def order_detail(request, order_number):
    """Detailed order tracking, status timeline, cancel/return actions, and PDF invoice link."""
    order = get_object_or_404(
        Order.objects.prefetch_related('items__product', 'return_requests'),
        order_number=order_number,
    )
    if not _can_access_order(request, order):
        messages.warning(request, 'Please enter your order number and email to view this order.')
        return redirect('store:orders')

    return render(
        request,
        'store/order_detail.html',
        {'order': order, 'return_form': ReturnRequestForm()},
    )


@require_POST
def order_cancel(request, order_number):
    """Cancel an eligible pre-shipment order, restore stock, and initiate refund if prepaid."""
    order = get_object_or_404(Order.objects.prefetch_related('items__product'), order_number=order_number)
    if not _can_access_order(request, order):
        return redirect('store:orders')

    if not order.can_cancel:
        messages.error(request, 'This order has already shipped or cannot be cancelled.')
        return redirect('store:order_detail', order_number=order.order_number)

    with transaction.atomic():
        for item in order.items.all():
            if item.product:
                Product.objects.filter(id=item.product.id).update(stock=F('stock') + item.quantity)
        order.status = Order.STATUS_CANCELLED
        if order.payment_status == Order.PAY_PAID:
            order.refund_status = Order.REFUND_INITIATED
            order.payment_status = Order.PAY_REFUNDED
        order.save(update_fields=['status', 'refund_status', 'payment_status'])

    messages.info(request, f'Order {order.order_number} has been cancelled.')
    return redirect('store:order_detail', order_number=order.order_number)


@require_POST
def order_return(request, order_number):
    """Submit a return or replacement request for a delivered order."""
    order = get_object_or_404(Order, order_number=order_number)
    if not _can_access_order(request, order):
        return redirect('store:orders')

    if not order.can_return:
        messages.error(request, 'Returns can be requested once an order is delivered.')
        return redirect('store:order_detail', order_number=order.order_number)

    form = ReturnRequestForm(request.POST)
    if form.is_valid():
        ret = form.save(commit=False)
        ret.order = order
        ret.user = request.user if request.user.is_authenticated else None
        ret.refund_amount = order.total
        ret.save()
        order.status = Order.STATUS_RETURNED
        order.refund_status = Order.REFUND_INITIATED
        order.save(update_fields=['status', 'refund_status'])
        messages.success(request, f'Return request submitted for {order.order_number}.')
    else:
        messages.error(request, 'Please provide a reason for your return request.')
    return redirect('store:order_detail', order_number=order.order_number)


def order_invoice_pdf(request, order_number):
    """Generate and stream a downloadable PDF tax invoice for an authorized order."""
    order = get_object_or_404(Order.objects.prefetch_related('items'), order_number=order_number)
    if not _can_access_order(request, order):
        return redirect('store:orders')

    pdf_bytes = generate_order_invoice_pdf(order)
    resp = HttpResponse(pdf_bytes, content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="Invoice-{order.order_number}.pdf"'
    return resp


@require_POST
def newsletter_subscribe(request):
    """Save an email subscription for store updates."""
    form = NewsletterForm(request.POST)
    email = request.POST.get('email', '').strip().lower()

    if NewsletterSubscriber.objects.filter(email__iexact=email).exists():
        msg = 'You are already subscribed to Ayodhya Fashion updates.'
        if _is_ajax(request):
            return JsonResponse({'ok': True, 'message': msg})
        messages.info(request, msg)
        return redirect(request.META.get('HTTP_REFERER') or 'store:home')

    if form.is_valid():
        form.save()
        msg = 'Welcome to Ayodhya Fashion! Use WELCOME15 for 15% off your first order.'
        if _is_ajax(request):
            return JsonResponse({'ok': True, 'message': msg})
        messages.success(request, msg)
    else:
        msg = 'Please enter a valid email address.'
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'message': msg}, status=400)
        messages.error(request, msg)

    return redirect(request.META.get('HTTP_REFERER') or 'store:home')


def register_view(request):
    """Create a new CUSTOMER account, initialize profile & welcome rewards, and sign in."""
    if request.user.is_authenticated:
        return redirect(get_dashboard_url(request.user))

    if request.method == 'POST':
        form = StoreRegisterForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                user = form.save(commit=False)
                user.is_staff = False
                user.is_superuser = False
                user.save()
                profile = get_or_create_profile(user)
                if profile.role != CustomerProfile.ROLE_CUSTOMER:
                    profile.role = CustomerProfile.ROLE_CUSTOMER
                    profile.save(update_fields=['role'])
            login(request, user)
            Cart(request).merge_into_db_on_login(user)
            messages.success(
                request,
                f'Welcome to Ayodhya Fashion, {user.first_name or user.username}! 250 Reward Points credited.',
            )
            return redirect('store:home')
    else:
        form = StoreRegisterForm()

    return render(request, 'store/auth_register.html', {'form': form})


def seller_register_view(request):
    """Public SELLER registration creating an account with PENDING admin approval."""
    if request.user.is_authenticated:
        return redirect(get_dashboard_url(request.user))

    if request.method == 'POST':
        form = SellerRegisterForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                user = form.save(commit=False)
                full_name = form.cleaned_data['full_name'].strip()
                parts = full_name.split(' ', 1)
                user.first_name = parts[0][:60]
                user.last_name = (parts[1] if len(parts) > 1 else '')[:60]
                user.email = form.cleaned_data['email'].strip().lower()
                # Strictly forbid privilege escalation via public registration.
                user.is_staff = False
                user.is_superuser = False
                user.save()

                profile = get_or_create_profile(user)
                profile.role = CustomerProfile.ROLE_SELLER
                profile.phone = form.cleaned_data['phone'].strip()
                profile.save(update_fields=['role', 'phone'])

                Seller.objects.create(
                    user=user,
                    full_name=full_name,
                    email=user.email,
                    phone=form.cleaned_data['phone'].strip(),
                    store_name=form.cleaned_data['store_name'].strip(),
                    store_description=form.cleaned_data['store_description'].strip(),
                    business_address=form.cleaned_data['business_address'].strip(),
                    gst_number=form.cleaned_data['gst_number'].strip().upper(),
                    pan_number=form.cleaned_data['pan_number'].strip().upper(),
                    approval_status=Seller.STATUS_PENDING,
                    is_active=True,
                )

            login(request, user)
            messages.info(
                request,
                'Your seller application has been submitted and is pending administrator approval.',
            )
            return redirect('store:seller_dashboard')
    else:
        form = SellerRegisterForm()

    return render(request, 'authentication/seller_register.html', {'form': form})


def login_view(request):
    """Sign in an existing user, merge cart/wishlist, and redirect by RBAC role."""
    if request.user.is_authenticated:
        return redirect(get_dashboard_url(request.user))

    if request.method == 'POST':
        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            get_or_create_profile(user)
            login(request, user)
            Cart(request).merge_into_db_on_login(user)
            for pid in request.session.pop('guest_wishlist', []):
                prod = Product.objects.filter(id=pid, is_active=True).first()
                if prod:
                    WishlistItem.objects.get_or_create(user=user, product=prod)
            messages.success(request, 'Signed in successfully.')
            next_url = request.POST.get('next') or request.GET.get('next') or ''
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)
            return redirect(get_dashboard_url(user))
    else:
        form = AuthenticationForm(request)

    return render(request, 'store/auth_login.html', {'form': form})


@require_POST
def logout_view(request):
    """Sign out the current customer."""
    logout(request)
    messages.info(request, 'You have been signed out.')
    return redirect('store:home')


@login_required
def profile_view(request):
    """Customer profile editor with avatar selection, saved addresses link & account overview."""
    profile = get_or_create_profile(request.user)
    if request.method == 'POST':
        form = CustomerProfileForm(request.POST, instance=profile)
        if form.is_valid():
            request.user.first_name = form.cleaned_data['first_name']
            request.user.last_name = form.cleaned_data['last_name']
            request.user.email = form.cleaned_data['email']
            request.user.save(update_fields=['first_name', 'last_name', 'email'])
            form.save()
            messages.success(request, 'Your Ayodhya Fashion profile has been updated.')
            return redirect('store:profile')
    else:
        form = CustomerProfileForm(
            instance=profile,
            initial={
                'first_name': request.user.first_name,
                'last_name': request.user.last_name,
                'email': request.user.email,
            },
        )
    recent_orders = Order.objects.filter(user=request.user)[:5]
    addresses = Address.objects.filter(user=request.user)
    return render(
        request,
        'store/profile.html',
        {'profile': profile, 'form': form, 'recent_orders': recent_orders, 'addresses': addresses},
    )


@login_required
def rewards_view(request):
    """Customer rewards balance, referral code, and cashback history."""
    profile = get_or_create_profile(request.user)
    orders = Order.objects.filter(user=request.user).exclude(status=Order.STATUS_CANCELLED)
    return render(
        request,
        'store/rewards.html',
        {'profile': profile, 'orders': orders},
    )


@login_required
def address_list(request):
    """Manage saved delivery addresses with manual address & PIN code entry."""
    if request.method == 'POST':
        form = AddressForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                addr = form.save(commit=False)
                addr.user = request.user
                has_existing = Address.objects.filter(user=request.user).exists()
                if addr.is_default or not has_existing:
                    Address.objects.filter(user=request.user).update(is_default=False)
                    addr.is_default = True
                addr.save()
            request.session['delivery_pincode'] = addr.postal_code
            request.session['delivery_city'] = addr.city
            messages.success(request, f'{addr.label} address saved for PIN code {addr.postal_code}.')
            return redirect('store:addresses')
    else:
        form = AddressForm(initial={
            'full_name': request.user.get_full_name() or request.user.username,
            'postal_code': request.session.get('delivery_pincode', ''),
            'city': request.session.get('delivery_city', ''),
        })

    addresses = Address.objects.filter(user=request.user)
    return render(request, 'store/addresses.html', {'addresses': addresses, 'form': form, 'editing_address': None})


@login_required
def address_edit(request, address_id):
    """Edit an existing saved delivery address belonging to the signed-in user."""
    addr = get_object_or_404(Address, id=address_id, user=request.user)
    if request.method == 'POST':
        form = AddressForm(request.POST, instance=addr)
        if form.is_valid():
            with transaction.atomic():
                updated = form.save(commit=False)
                if updated.is_default:
                    Address.objects.filter(user=request.user).exclude(id=addr.id).update(is_default=False)
                updated.save()
                _promote_default_address(request.user)
            messages.success(request, f'{updated.label} address updated.')
            return redirect('store:addresses')
    else:
        form = AddressForm(instance=addr)

    addresses = Address.objects.filter(user=request.user)
    return render(request, 'store/addresses.html', {'addresses': addresses, 'form': form, 'editing_address': addr})


@login_required
@require_POST
def address_delete(request, address_id):
    addr = get_object_or_404(Address, id=address_id, user=request.user)
    was_default = addr.is_default
    addr.delete()
    if was_default:
        _promote_default_address(request.user)
    messages.info(request, 'Address removed.')
    return redirect('store:addresses')


@login_required
@require_POST
def address_set_default(request, address_id):
    addr = get_object_or_404(Address, id=address_id, user=request.user)
    Address.objects.filter(user=request.user).update(is_default=False)
    addr.is_default = True
    addr.save(update_fields=['is_default'])
    messages.success(request, f'{addr.label} address set as default.')
    return redirect('store:addresses')
