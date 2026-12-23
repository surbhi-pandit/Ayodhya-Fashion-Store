"""Seller portal views with strict server-side ownership & approval enforcement."""

from decimal import Decimal
import uuid

from django.contrib import messages
from django.db.models import Avg, F, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .decorators import approved_seller_required, seller_required
from .forms import SellerProductForm, SellerProfileForm
from .image_automation.processor import (
    ImageProcessingError,
    get_product_media_dir,
    process_and_save_image,
    safe_cleanup_file,
    validate_and_open_image,
)
from .models import Order, OrderItem, Product, ProductImage, Review
from .permissions import (
    ALLOWED_SELLER_TRANSITIONS,
    can_manage_product,
    can_seller_view_order,
    get_seller_profile,
    render_access_denied,
)


def _seller_sales_queryset(seller):
    return (
        OrderItem.objects.filter(product__seller=seller)
        .exclude(order__status=Order.STATUS_CANCELLED)
        .select_related('order', 'product')
    )


def _process_uploaded_images(product: Product, uploaded_files, set_first_as_main: bool = False) -> tuple[int, list[str]]:
    """Validate, optimize to WebP, and save uploaded seller product images locally."""
    saved_count = 0
    errors = []
    rel_dir = get_product_media_dir(product)
    existing_count = product.images.count()

    for idx, up_file in enumerate(uploaded_files, start=1):
        try:
            raw_bytes = up_file.read()
            img, _ = validate_and_open_image(raw_bytes)
            is_main = set_first_as_main and idx == 1
            slot = 1 if is_main else existing_count + idx
            stem = 'main' if is_main else f'seller-{slot}-{uuid.uuid4().hex[:6]}'
            proc = process_and_save_image(
                img,
                rel_dir=rel_dir,
                stem=stem,
                source_url='',
                make_thumbnail=is_main,
            )
            ProductImage.objects.create(
                product=product,
                image_path=product.image_path,
                media_path=proc.media_path,
                thumbnail_path=proc.thumbnail_path,
                alt_text=f'{product.name} - Image {slot}'[:140],
                source_domain='seller-upload',
                width=proc.width,
                height=proc.height,
                file_size=proc.file_size,
                perceptual_hash=proc.perceptual_hash,
                is_primary=is_main,
                is_automated=False,
                is_valid=True,
                sort_order=slot,
            )
            if is_main:
                product.main_image_file = proc.media_path
                product.thumbnail_file = proc.thumbnail_path
                product.image_status = Product.IMAGE_STATUS_PROCESSED
                product.image_verified = True
                product.save(update_fields=['main_image_file', 'thumbnail_file', 'image_status', 'image_verified'])
            saved_count += 1
        except ImageProcessingError as exc:
            errors.append(f'{up_file.name}: {exc}')
    return saved_count, errors


@seller_required
def seller_dashboard(request):
    """Seller portal landing page: approval status screen if unapproved, else full overview."""
    seller = get_seller_profile(request.user)
    if not seller or not seller.is_approved:
        return render(request, 'seller_dashboard/approval_status.html', {'seller': seller})

    products = Product.objects.filter(seller=seller).select_related('category', 'brand')
    sales_items = _seller_sales_queryset(seller)
    total_earnings = sales_items.aggregate(
        rev=Sum(F('unit_price') * F('quantity'))
    )['rev'] or Decimal('0.00')
    total_units = sales_items.aggregate(u=Sum('quantity'))['u'] or 0
    order_ids = list(sales_items.values_list('order_id', flat=True).distinct())
    avg_rating = Review.objects.filter(product__seller=seller, is_approved=True).aggregate(
        r=Avg('rating')
    )['r']
    recent_reviews = Review.objects.filter(product__seller=seller).select_related('product')[:5]
    low_stock = products.filter(is_active=True, stock__lte=5)[:6]

    # Build seller-only order rows (never exposes another seller's items/totals).
    recent_orders = []
    for order in Order.objects.filter(id__in=order_ids).order_by('-created_at')[:8]:
        seller_items = list(order.items.filter(product__seller=seller).select_related('product'))
        seller_subtotal = sum((it.line_total for it in seller_items), Decimal('0.00'))
        recent_orders.append({
            'order': order,
            'items': seller_items,
            'seller_subtotal': seller_subtotal,
        })

    return render(
        request,
        'seller_dashboard/overview.html',
        {
            'seller': seller,
            'total_products': products.count(),
            'active_products': products.filter(is_active=True).count(),
            'total_orders': len(order_ids),
            'total_units': total_units,
            'total_earnings': total_earnings,
            'avg_rating': round(avg_rating, 1) if avg_rating else None,
            'recent_orders': recent_orders,
            'low_stock': low_stock,
            'recent_reviews': recent_reviews,
        },
    )


@approved_seller_required
def seller_products(request):
    seller = get_seller_profile(request.user)
    products = Product.objects.filter(seller=seller).select_related('category', 'brand').order_by('-created_at')
    return render(request, 'seller_dashboard/products.html', {'seller': seller, 'products': products})


@approved_seller_required
def seller_product_add(request):
    seller = get_seller_profile(request.user)
    if request.method == 'POST':
        form = SellerProductForm(request.POST)
        if form.is_valid():
            prod = form.save(commit=False)
            # Server-side ownership assignment — cannot be forged via POST data.
            prod.seller = seller
            prod.is_demo_data = False
            if not prod.slug:
                base = slugify(prod.name) or f'product-{uuid.uuid4().hex[:6]}'
                candidate = base[:150]
                i = 1
                while Product.objects.filter(slug=candidate).exists():
                    candidate = f'{base[:140]}-{i}'
                    i += 1
                prod.slug = candidate
            if not prod.image_path:
                prod.image_path = 'store/images/product-phone.jpg'
                prod.image_status = Product.IMAGE_STATUS_MISSING
            prod.save()

            uploaded = request.FILES.getlist('images')
            if uploaded:
                saved, errs = _process_uploaded_images(prod, uploaded, set_first_as_main=True)
                if errs:
                    messages.warning(request, f'Product created; some images skipped: {"; ".join(errs[:2])}')
                elif saved:
                    messages.success(request, f'Uploaded and optimized {saved} product image(s).')
            messages.success(request, f'Added product: {prod.name}')
            return redirect('store:seller_products')
    else:
        form = SellerProductForm()
    return render(
        request,
        'seller_dashboard/product_form.html',
        {'seller': seller, 'form': form, 'mode': 'Add New Product'},
    )


@approved_seller_required
def seller_product_edit(request, product_id):
    seller = get_seller_profile(request.user)
    prod = get_object_or_404(Product, id=product_id)
    if not can_manage_product(request.user, prod):
        return render_access_denied(request, 'You can only edit products belonging to your own store.')

    if request.method == 'POST':
        form = SellerProductForm(request.POST, instance=prod)
        if form.is_valid():
            updated = form.save(commit=False)
            # Explicitly lock ownership to the authenticated seller.
            updated.seller = seller
            if not updated.slug:
                updated.slug = prod.slug
            if not updated.image_path:
                updated.image_path = prod.image_path
            updated.save()
            messages.success(request, f'Updated product: {updated.name}')
            return redirect('store:seller_products')
    else:
        form = SellerProductForm(instance=prod)
    return render(
        request,
        'seller_dashboard/product_form.html',
        {'seller': seller, 'form': form, 'mode': f'Edit {prod.name}', 'product': prod},
    )


@approved_seller_required
@require_POST
def seller_product_toggle_active(request, product_id):
    prod = get_object_or_404(Product, id=product_id)
    if not can_manage_product(request.user, prod):
        return render_access_denied(request, 'You can only update products belonging to your own store.')
    prod.is_active = not prod.is_active
    prod.save(update_fields=['is_active'])
    state = 'activated' if prod.is_active else 'deactivated'
    messages.info(request, f'Product "{prod.name}" {state}.')
    return redirect('store:seller_products')


@approved_seller_required
@require_POST
def seller_product_delete(request, product_id):
    prod = get_object_or_404(Product, id=product_id)
    if not can_manage_product(request.user, prod):
        return render_access_denied(request, 'You can only delete products belonging to your own store.')
    name = prod.name
    for img in prod.images.all():
        if img.media_path:
            safe_cleanup_file(img.media_path)
        if img.thumbnail_path:
            safe_cleanup_file(img.thumbnail_path)
    prod.delete()
    messages.info(request, f'Deleted product: {name}')
    return redirect('store:seller_products')


@approved_seller_required
def seller_product_images(request, product_id):
    seller = get_seller_profile(request.user)
    prod = get_object_or_404(Product.objects.prefetch_related('images'), id=product_id)
    if not can_manage_product(request.user, prod):
        return render_access_denied(request, 'You can only manage images for your own products.')

    if request.method == 'POST':
        uploaded = request.FILES.getlist('images')
        set_main = request.POST.get('set_main') == '1' or not prod.main_image_file
        if not uploaded:
            messages.warning(request, 'Please select one or more image files to upload.')
        else:
            saved, errs = _process_uploaded_images(prod, uploaded, set_first_as_main=set_main)
            if saved:
                messages.success(request, f'Saved {saved} optimized WebP image(s).')
            if errs:
                messages.error(request, '; '.join(errs[:3]))
        return redirect('store:seller_product_images', product_id=prod.id)

    return render(
        request,
        'seller_dashboard/product_images.html',
        {'seller': seller, 'product': prod, 'gallery': prod.images.all()},
    )


@approved_seller_required
@require_POST
def seller_product_image_delete(request, product_id, image_id):
    prod = get_object_or_404(Product, id=product_id)
    if not can_manage_product(request.user, prod):
        return render_access_denied(request, 'You can only delete images for your own products.')
    img = get_object_or_404(ProductImage, id=image_id, product=prod)
    if img.media_path:
        safe_cleanup_file(img.media_path)
    if img.thumbnail_path:
        safe_cleanup_file(img.thumbnail_path)
    img.delete()
    messages.info(request, 'Gallery image removed.')
    return redirect('store:seller_product_images', product_id=prod.id)


@approved_seller_required
def seller_orders(request):
    """Show only orders containing this seller's products — exposing ONLY their own items & subtotal."""
    seller = get_seller_profile(request.user)
    order_ids = (
        OrderItem.objects.filter(product__seller=seller)
        .values_list('order_id', flat=True)
        .distinct()
    )
    rows = []
    for order in Order.objects.filter(id__in=order_ids).order_by('-created_at'):
        own_items = list(order.items.filter(product__seller=seller).select_related('product'))
        seller_subtotal = sum((it.line_total for it in own_items), Decimal('0.00'))
        allowed_next = ALLOWED_SELLER_TRANSITIONS.get(order.status, ())
        rows.append({
            'order': order,
            'items': own_items,
            'seller_subtotal': seller_subtotal,
            'allowed_next': allowed_next,
            'allowed_next_choices': [
                (code, dict(Order.STATUS_CHOICES).get(code, code))
                for code in allowed_next
            ],
        })
    return render(request, 'seller_dashboard/orders.html', {'seller': seller, 'order_rows': rows})


@approved_seller_required
@require_POST
def seller_order_update_status(request, order_number):
    """Allow sellers ONLY permitted processing transitions on orders containing their items."""
    seller = get_seller_profile(request.user)
    order = get_object_or_404(Order, order_number=order_number)
    if not can_seller_view_order(seller, order):
        return render_access_denied(request, 'You do not have permission to update this order.')

    new_status = request.POST.get('status', '').strip()
    allowed_next = ALLOWED_SELLER_TRANSITIONS.get(order.status, ())
    if new_status not in allowed_next:
        return render_access_denied(
            request,
            f'Sellers cannot transition an order from "{order.get_status_display()}" to "{new_status}".',
        )

    order.status = new_status
    order.save(update_fields=['status'])
    messages.success(request, f'Order {order.order_number} updated to {order.get_status_display()}.')
    return redirect('store:seller_orders')


@approved_seller_required
def seller_earnings(request):
    seller = get_seller_profile(request.user)
    sales_items = _seller_sales_queryset(seller).order_by('-order__created_at')
    total_revenue = sales_items.aggregate(rev=Sum(F('unit_price') * F('quantity')))['rev'] or Decimal('0.00')
    total_units = sales_items.aggregate(u=Sum('quantity'))['u'] or 0
    return render(
        request,
        'seller_dashboard/earnings.html',
        {
            'seller': seller,
            'sales_items': sales_items[:50],
            'total_revenue': total_revenue,
            'total_units': total_units,
        },
    )


@approved_seller_required
def seller_reviews(request):
    seller = get_seller_profile(request.user)
    reviews = Review.objects.filter(product__seller=seller).select_related('product').order_by('-created_at')
    avg_rating = reviews.filter(is_approved=True).aggregate(r=Avg('rating'))['r']
    return render(
        request,
        'seller_dashboard/reviews.html',
        {
            'seller': seller,
            'reviews': reviews,
            'avg_rating': round(avg_rating, 1) if avg_rating else None,
        },
    )


@seller_required
def seller_profile_view(request):
    seller = get_seller_profile(request.user)
    if request.method == 'POST':
        form = SellerProfileForm(request.POST, instance=seller)
        if form.is_valid():
            form.save()
            messages.success(request, 'Store profile updated.')
            return redirect('store:seller_profile')
    else:
        form = SellerProfileForm(instance=seller)
    return render(request, 'seller_dashboard/profile.html', {'seller': seller, 'form': form})
