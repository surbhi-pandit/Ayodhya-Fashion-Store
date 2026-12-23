from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.models import User
from django.db.models import Count, F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .decorators import admin_required
from .forms import (
    AdminBrandForm,
    AdminCategoryForm,
    AdminCouponForm,
    AdminOfferForm,
    AdminProductForm,
)
from .models import (
    Brand,
    Category,
    Coupon,
    CustomerProfile,
    LimitedOffer,
    Order,
    OrderItem,
    Product,
    ReturnRequest,
    Review,
    Seller,
)
from .notifications import notify_seller_status_change


@admin_required
def admin_dashboard(request):
    """Dedicated admin analytics & marketplace operations dashboard."""
    valid_orders = Order.objects.exclude(status=Order.STATUS_CANCELLED)
    total_sales = valid_orders.aggregate(s=Sum('total'))['s'] or 0
    total_orders = Order.objects.count()
    total_customers = CustomerProfile.objects.filter(role=CustomerProfile.ROLE_CUSTOMER).count()
    total_sellers = Seller.objects.count()
    pending_sellers = Seller.objects.filter(approval_status=Seller.STATUS_PENDING).count()
    total_products = Product.objects.count()
    low_stock_products = Product.objects.filter(stock__lte=5, is_active=True)[:8]
    pending_returns = ReturnRequest.objects.filter(status='requested').count()

    # Category revenue breakdown for chart
    cat_breakdown = (
        Category.objects.annotate(
            product_cnt=Count('products', distinct=True),
            revenue=Sum('products__order_items__unit_price'),
        )
        .order_by('-product_cnt')
    )
    max_cnt = max((c.product_cnt for c in cat_breakdown), default=1) or 1
    chart_bars = [
        {
            'name': c.name,
            'count': c.product_cnt,
            'pct': int((c.product_cnt / max_cnt) * 100),
            'revenue': float(c.revenue or 0),
        }
        for c in cat_breakdown
    ]

    recent_orders = Order.objects.select_related('user').prefetch_related('items')[:10]
    products_list = Product.objects.select_related('category', 'brand').order_by('-created_at')[:30]
    coupons = Coupon.objects.all()
    offers = LimitedOffer.objects.all()
    returns = ReturnRequest.objects.select_related('order', 'user')[:15]
    reviews = Review.objects.select_related('product')[:15]
    customers = User.objects.filter(is_staff=False).select_related('profile').order_by('-date_joined')[:15]

    return render(
        request,
        'store/admin_dashboard.html',
        {
            'total_sales': total_sales,
            'total_orders': total_orders,
            'total_customers': total_customers,
            'total_sellers': total_sellers,
            'pending_sellers': pending_sellers,
            'total_products': total_products,
            'low_stock_products': low_stock_products,
            'pending_returns': pending_returns,
            'chart_bars': chart_bars,
            'recent_orders': recent_orders,
            'products_list': products_list,
            'coupons': coupons,
            'offers': offers,
            'returns': returns,
            'reviews': reviews,
            'customers': customers,
            'order_statuses': Order.STATUS_CHOICES,
            'coupon_form': AdminCouponForm(),
            'offer_form': AdminOfferForm(),
            'category_form': AdminCategoryForm(),
            'brand_form': AdminBrandForm(),
        },
    )


@admin_required
def admin_product_add(request):
    if request.method == 'POST':
        form = AdminProductForm(request.POST)
        if form.is_valid():
            prod = form.save(commit=False)
            prod.is_demo_data = False
            prod.save()
            messages.success(request, f'Added product: {prod.name}')
            return redirect('store:admin_dashboard')
    else:
        form = AdminProductForm()
    return render(request, 'store/admin_product_form.html', {'form': form, 'mode': 'Add Product'})


@admin_required
def admin_product_edit(request, product_id):
    prod = get_object_or_404(Product, id=product_id)
    if request.method == 'POST':
        form = AdminProductForm(request.POST, instance=prod)
        if form.is_valid():
            form.save()
            messages.success(request, f'Updated product: {prod.name}')
            return redirect('store:admin_dashboard')
    else:
        form = AdminProductForm(instance=prod)
    return render(request, 'store/admin_product_form.html', {'form': form, 'mode': f'Edit {prod.name}', 'product': prod})


@admin_required
@require_POST
def admin_product_delete(request, product_id):
    prod = get_object_or_404(Product, id=product_id)
    prod.is_active = False
    prod.save(update_fields=['is_active'])
    messages.info(request, f'Archived product: {prod.name}')
    return redirect('store:admin_dashboard')


@admin_required
@require_POST
def admin_order_update(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    new_status = request.POST.get('status', '')
    valid_codes = {c[0] for c in Order.STATUS_CHOICES}
    if new_status in valid_codes:
        order.status = new_status
        if new_status == Order.STATUS_REFUNDED:
            order.payment_status = Order.PAY_REFUNDED
            order.refund_status = Order.REFUND_COMPLETED
        order.save()
        messages.success(request, f'Order {order.order_number} updated to {order.get_status_display()}.')
    return redirect('store:admin_dashboard')


@admin_required
@require_POST
def admin_return_update(request, return_id):
    ret = get_object_or_404(ReturnRequest, id=return_id)
    new_status = request.POST.get('status', '')
    if new_status in {'approved', 'picked_up', 'refunded', 'rejected'}:
        ret.status = new_status
        ret.save(update_fields=['status'])
        if new_status == 'refunded':
            ret.order.status = Order.STATUS_REFUNDED
            ret.order.payment_status = Order.PAY_REFUNDED
            ret.order.refund_status = Order.REFUND_COMPLETED
            ret.order.save()
        messages.success(request, f'Return request for {ret.order.order_number} marked {new_status}.')
    return redirect('store:admin_dashboard')


@admin_required
@require_POST
def admin_coupon_create(request):
    form = AdminCouponForm(request.POST)
    if form.is_valid():
        c = form.save(commit=False)
        c.code = c.code.upper().strip()
        c.save()
        messages.success(request, f'Coupon {c.code} created.')
    else:
        messages.error(request, 'Invalid coupon details.')
    return redirect('store:admin_dashboard')


@admin_required
@require_POST
def admin_offer_create(request):
    form = AdminOfferForm(request.POST)
    if form.is_valid():
        o = form.save()
        messages.success(request, f'Promotional banner "{o.title}" created.')
    else:
        messages.error(request, 'Invalid limited offer details.')
    return redirect('store:admin_dashboard')


@admin_required
@require_POST
def admin_category_create(request):
    form = AdminCategoryForm(request.POST)
    if form.is_valid():
        c = form.save()
        messages.success(request, f'Category "{c.name}" created.')
    return redirect('store:admin_dashboard')


@admin_required
@require_POST
def admin_brand_create(request):
    form = AdminBrandForm(request.POST)
    if form.is_valid():
        b = form.save()
        messages.success(request, f'Brand "{b.name}" added.')
    return redirect('store:admin_dashboard')


@admin_required
@require_POST
def admin_review_toggle(request, review_id):
    rev = get_object_or_404(Review, id=review_id)
    rev.is_approved = not rev.is_approved
    rev.save(update_fields=['is_approved'])
    messages.info(request, f'Review moderation updated for {rev.product.name}.')
    return redirect('store:admin_dashboard')


@admin_required
def admin_sellers_list(request):
    """Admin seller management console with approval status filters and sales KPIs."""
    status_filter = request.GET.get('status', 'all').strip().upper()
    query = request.GET.get('q', '').strip()

    all_sellers = Seller.objects.select_related('user').annotate(product_count=Count('products', distinct=True))
    counts = {
        'all': all_sellers.count(),
        'PENDING': all_sellers.filter(approval_status=Seller.STATUS_PENDING).count(),
        'APPROVED': all_sellers.filter(approval_status=Seller.STATUS_APPROVED).count(),
        'REJECTED': all_sellers.filter(approval_status=Seller.STATUS_REJECTED).count(),
        'SUSPENDED': all_sellers.filter(approval_status=Seller.STATUS_SUSPENDED).count(),
    }

    sellers = all_sellers.order_by('-created_at')
    if status_filter in {'PENDING', 'APPROVED', 'REJECTED', 'SUSPENDED'}:
        sellers = sellers.filter(approval_status=status_filter)
    if query:
        sellers = sellers.filter(
            Q(store_name__icontains=query)
            | Q(full_name__icontains=query)
            | Q(email__icontains=query)
            | Q(gst_number__icontains=query)
        )

    seller_rows = []
    for s in sellers:
        revenue = (
            OrderItem.objects.filter(product__seller=s)
            .exclude(order__status=Order.STATUS_CANCELLED)
            .aggregate(rev=Sum(F('unit_price') * F('quantity')))['rev']
            or Decimal('0.00')
        )
        seller_rows.append({'seller': s, 'revenue': revenue})

    return render(
        request,
        'admin_dashboard/sellers.html',
        {
            'seller_rows': seller_rows,
            'counts': counts,
            'status_filter': status_filter,
            'query': query,
        },
    )


@admin_required
def admin_seller_detail(request, seller_id):
    """Inspect a seller application, store products, and revenue performance."""
    seller = get_object_or_404(Seller.objects.select_related('user'), id=seller_id)
    products = Product.objects.filter(seller=seller).select_related('category', 'brand').order_by('-created_at')
    sales_items = (
        OrderItem.objects.filter(product__seller=seller)
        .exclude(order__status=Order.STATUS_CANCELLED)
        .select_related('order', 'product')
    )
    revenue = sales_items.aggregate(rev=Sum(F('unit_price') * F('quantity')))['rev'] or Decimal('0.00')
    units_sold = sales_items.aggregate(u=Sum('quantity'))['u'] or 0
    orders_count = sales_items.values('order_id').distinct().count()
    return render(
        request,
        'admin_dashboard/seller_detail.html',
        {
            'seller': seller,
            'products': products,
            'revenue': revenue,
            'units_sold': units_sold,
            'orders_count': orders_count,
        },
    )


@admin_required
@require_POST
def admin_seller_action(request, seller_id):
    """Approve, reject, suspend, or reactivate a seller account and notify them by email."""
    seller = get_object_or_404(Seller, id=seller_id)
    action = request.POST.get('action', '').strip().lower()
    note = request.POST.get('admin_notes', '').strip()

    if action == 'approve':
        seller.approval_status = Seller.STATUS_APPROVED
        seller.is_active = True
        seller.approved_at = timezone.now()
        msg = f'Approved seller "{seller.store_name}".'
    elif action == 'reject':
        seller.approval_status = Seller.STATUS_REJECTED
        seller.is_active = False
        msg = f'Rejected seller application for "{seller.store_name}".'
    elif action == 'suspend':
        seller.approval_status = Seller.STATUS_SUSPENDED
        seller.is_active = False
        msg = f'Suspended seller "{seller.store_name}".'
    elif action == 'reactivate':
        seller.approval_status = Seller.STATUS_APPROVED
        seller.is_active = True
        if not seller.approved_at:
            seller.approved_at = timezone.now()
        msg = f'Reactivated seller "{seller.store_name}".'
    else:
        messages.error(request, 'Invalid seller management action.')
        return redirect('store:admin_sellers_list')

    if note:
        seller.admin_notes = note
    seller.save()
    notify_seller_status_change(seller, note=note)
    messages.success(request, msg)

    next_url = request.POST.get('next', '')
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect('store:admin_sellers_list')


@admin_required
def admin_customers_list(request):
    """View and inspect registered customer accounts."""
    query = request.GET.get('q', '').strip()
    customers = (
        User.objects.filter(profile__role=CustomerProfile.ROLE_CUSTOMER)
        .select_related('profile')
        .annotate(order_count=Count('orders', distinct=True))
        .order_by('-date_joined')
    )
    if query:
        customers = customers.filter(
            Q(username__icontains=query)
            | Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
        )
    return render(request, 'admin_dashboard/customers.html', {'customers': customers, 'query': query})
