from django.contrib import admin, messages
from django.utils import timezone
from django.utils.html import format_html

from .image_automation import (
    ConfigurationError,
    ProductImageAutomationService,
    RateLimitError,
    generate_reports,
    get_image_search_provider,
)
from .image_automation.service import remove_invalid_gallery_images
from .models import (
    Address,
    Brand,
    Category,
    Coupon,
    CustomerProfile,
    ImageAutomationLog,
    LimitedOffer,
    NewsletterSubscriber,
    Order,
    OrderItem,
    PaymentTransaction,
    Product,
    ProductImage,
    ProductVariant,
    ReturnRequest,
    Review,
    SearchHistory,
    Seller,
    WishlistItem,
)
from .notifications import notify_seller_status_change


class ReviewInline(admin.TabularInline):
    model = Review
    extra = 0
    readonly_fields = ('created_at',)


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 0
    fields = (
        'thumb_preview',
        'image_path',
        'media_path',
        'alt_text',
        'source_domain',
        'confidence_score',
        'width',
        'height',
        'is_primary',
        'is_automated',
        'is_valid',
        'sort_order',
    )
    readonly_fields = ('thumb_preview', 'confidence_score', 'width', 'height')

    @admin.display(description='Preview')
    def thumb_preview(self, obj):
        if obj and obj.thumbnail_url:
            return format_html(
                '<img src="{}" style="width:44px;height:44px;object-fit:cover;border-radius:6px;border:1px solid #ddd;" />',
                obj.thumbnail_url,
            )
        return '—'


class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 0


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ('product_name', 'variant_label', 'unit_price', 'quantity')


def _run_admin_image_action(modeladmin, request, queryset, *, force: bool = False, missing_only: bool = False):
    try:
        provider = get_image_search_provider()
        service = ProductImageAutomationService(provider=provider)
        service.ensure_configured()
    except ConfigurationError as exc:
        modeladmin.message_user(request, str(exc), level=messages.ERROR)
        return

    if missing_only:
        queryset = queryset.filter(image_verified=False)

    results = []
    for product in queryset.select_related('category', 'brand').prefetch_related('variants', 'images'):
        try:
            results.append(service.process_product(product, force=force))
        except RateLimitError as exc:
            modeladmin.message_user(request, f'Stopped early due to rate limit: {exc}', level=messages.WARNING)
            break

    if results:
        csv_path, json_path, summary = generate_reports(results)
        modeladmin.message_user(
            request,
            (
                f"Image automation completed: {summary['successfully_processed']} processed, "
                f"{summary['partially_processed']} partial, {summary['failed']} failed, "
                f"{summary['skipped']} skipped ({summary['images_downloaded']} images downloaded). "
                f"Report saved to {csv_path.name}."
            ),
            level=messages.SUCCESS if summary['failed'] == 0 else messages.WARNING,
        )
    else:
        modeladmin.message_user(request, 'No matching products needed processing.', level=messages.INFO)


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'is_featured')
    prepopulated_fields = {'slug': ('name',)}


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'sort_order')
    prepopulated_fields = {'slug': ('name',)}
    ordering = ('sort_order', 'name')


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        'image_thumb',
        'name',
        'sku',
        'seller',
        'category',
        'price',
        'stock',
        'gallery_count',
        'image_status',
        'image_confidence_display',
        'image_last_updated',
        'is_active',
    )
    list_filter = (
        'image_status',
        'image_verified',
        'seller',
        'category',
        'brand',
        'is_trending',
        'is_bestseller',
        'is_limited_offer',
        'is_featured',
        'is_active',
    )
    list_editable = ('price', 'stock', 'is_active')
    search_fields = ('name', 'sku', 'brand__name', 'sub_category', 'search_keywords', 'subtitle', 'description')
    prepopulated_fields = {'slug': ('name',)}
    inlines = [ProductImageInline, ProductVariantInline, ReviewInline]
    actions = [
        'action_auto_search_images',
        'action_process_missing_images',
        'action_refresh_images',
        'action_remove_invalid_gallery',
    ]

    @admin.display(description='Image')
    def image_thumb(self, obj):
        return format_html(
            '<img src="{}" style="width:42px;height:42px;object-fit:cover;border-radius:6px;border:1px solid #ddd;" />',
            obj.thumbnail_url,
        )

    @admin.display(description='Gallery')
    def gallery_count(self, obj):
        return obj.valid_gallery_count

    @admin.display(description='Confidence')
    def image_confidence_display(self, obj):
        if obj.image_confidence is None:
            return '—'
        return f'{obj.image_confidence * 100:.0f}%'

    @admin.action(description='Automatically search images for selected products')
    def action_auto_search_images(self, request, queryset):
        _run_admin_image_action(self, request, queryset, force=False, missing_only=False)

    @admin.action(description='Process missing/unverified images only')
    def action_process_missing_images(self, request, queryset):
        _run_admin_image_action(self, request, queryset, force=False, missing_only=True)

    @admin.action(description='Refresh/replace selected product images (confidence-guarded)')
    def action_refresh_images(self, request, queryset):
        _run_admin_image_action(self, request, queryset, force=True, missing_only=False)

    @admin.action(description='Remove invalid gallery images from selected products')
    def action_remove_invalid_gallery(self, request, queryset):
        total = sum(remove_invalid_gallery_images(p) for p in queryset)
        self.message_user(request, f'Removed {total} invalid or missing gallery image(s).', level=messages.INFO)


@admin.register(ProductImage)
class ProductImageAdmin(admin.ModelAdmin):
    list_display = (
        'thumb_preview',
        'product',
        'source_domain',
        'confidence_score',
        'width',
        'height',
        'is_primary',
        'is_automated',
        'is_valid',
        'sort_order',
    )
    list_filter = ('is_primary', 'is_automated', 'is_valid', 'source_domain')
    search_fields = ('product__name', 'product__sku', 'source_url', 'source_domain')

    @admin.display(description='Preview')
    def thumb_preview(self, obj):
        return format_html(
            '<img src="{}" style="width:42px;height:42px;object-fit:cover;border-radius:6px;border:1px solid #ddd;" />',
            obj.thumbnail_url,
        )


@admin.register(ImageAutomationLog)
class ImageAutomationLogAdmin(admin.ModelAdmin):
    list_display = (
        'created_at',
        'product',
        'provider',
        'status',
        'candidates_found',
        'images_downloaded',
        'avg_confidence',
        'is_dry_run',
    )
    list_filter = ('status', 'provider', 'is_dry_run', 'created_at')
    search_fields = ('product__name', 'product__sku', 'search_query', 'error_message')
    readonly_fields = (
        'product',
        'search_query',
        'provider',
        'status',
        'candidates_found',
        'candidates_rejected',
        'images_downloaded',
        'avg_confidence',
        'max_confidence',
        'selected_urls',
        'local_paths',
        'error_message',
        'is_dry_run',
        'created_at',
    )


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        'order_number',
        'full_name',
        'payment_method',
        'payment_status',
        'status',
        'refund_status',
        'total',
        'email_sent',
        'sms_sent',
        'created_at',
    )
    list_filter = ('status', 'payment_method', 'payment_status', 'refund_status', 'created_at')
    list_editable = ('status', 'payment_status', 'refund_status')
    search_fields = ('order_number', 'full_name', 'email', 'phone', 'payment_reference', 'razorpay_payment_id')
    readonly_fields = ('order_number', 'subtotal', 'discount_amount', 'shipping_cost', 'total', 'paid_at', 'created_at')
    inlines = [OrderItemInline]


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ('code', 'discount_type', 'discount_value', 'min_order_amount', 'is_active', 'expires_at')
    list_filter = ('is_active', 'discount_type')


@admin.register(PaymentTransaction)
class PaymentTransactionAdmin(admin.ModelAdmin):
    list_display = ('transaction_id', 'order', 'gateway', 'amount', 'status', 'created_at')
    list_filter = ('gateway', 'status')


@admin.register(ReturnRequest)
class ReturnRequestAdmin(admin.ModelAdmin):
    list_display = ('order', 'request_type', 'status', 'refund_amount', 'created_at')
    list_filter = ('request_type', 'status')
    list_editable = ('status',)


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ('user', 'label', 'full_name', 'area', 'city', 'state', 'postal_code', 'is_default')
    list_filter = ('label', 'is_default', 'state')
    search_fields = ('user__username', 'full_name', 'phone', 'address_line', 'area', 'city', 'postal_code')


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ('user', 'product', 'created_at')


@admin.register(SearchHistory)
class SearchHistoryAdmin(admin.ModelAdmin):
    list_display = ('query', 'category_slug', 'results_count', 'created_at')


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ('email', 'created_at')
    search_fields = ('email',)


@admin.register(LimitedOffer)
class LimitedOfferAdmin(admin.ModelAdmin):
    list_display = ('title', 'badge_text', 'promo_code', 'discount_percent', 'ends_at', 'is_active')
    list_filter = ('is_active',)
    list_editable = ('is_active', 'discount_percent')


@admin.register(Seller)
class SellerAdmin(admin.ModelAdmin):
    list_display = ('store_name', 'full_name', 'email', 'phone', 'approval_status', 'is_active', 'created_at')
    list_filter = ('approval_status', 'is_active', 'created_at')
    search_fields = ('store_name', 'full_name', 'email', 'phone', 'gst_number', 'pan_number', 'user__username')
    readonly_fields = ('user', 'store_slug', 'approved_at', 'created_at', 'updated_at')
    actions = ['action_approve_sellers', 'action_reject_sellers', 'action_suspend_sellers', 'action_reactivate_sellers']

    @admin.action(description='Approve selected sellers')
    def action_approve_sellers(self, request, queryset):
        for seller in queryset:
            seller.approval_status = Seller.STATUS_APPROVED
            seller.is_active = True
            seller.approved_at = timezone.now()
            seller.save(update_fields=['approval_status', 'is_active', 'approved_at', 'updated_at'])
            notify_seller_status_change(seller)
        self.message_user(request, f'Approved {queryset.count()} seller(s).', level=messages.SUCCESS)

    @admin.action(description='Reject selected sellers')
    def action_reject_sellers(self, request, queryset):
        for seller in queryset:
            seller.approval_status = Seller.STATUS_REJECTED
            seller.is_active = False
            seller.save(update_fields=['approval_status', 'is_active', 'updated_at'])
            notify_seller_status_change(seller)
        self.message_user(request, f'Rejected {queryset.count()} seller(s).', level=messages.WARNING)

    @admin.action(description='Suspend selected sellers')
    def action_suspend_sellers(self, request, queryset):
        for seller in queryset:
            seller.approval_status = Seller.STATUS_SUSPENDED
            seller.is_active = False
            seller.save(update_fields=['approval_status', 'is_active', 'updated_at'])
            notify_seller_status_change(seller)
        self.message_user(request, f'Suspended {queryset.count()} seller(s).', level=messages.WARNING)

    @admin.action(description='Reactivate selected sellers')
    def action_reactivate_sellers(self, request, queryset):
        for seller in queryset:
            seller.approval_status = Seller.STATUS_APPROVED
            seller.is_active = True
            if not seller.approved_at:
                seller.approved_at = timezone.now()
            seller.save(update_fields=['approval_status', 'is_active', 'approved_at', 'updated_at'])
            notify_seller_status_change(seller)
        self.message_user(request, f'Reactivated {queryset.count()} seller(s).', level=messages.SUCCESS)


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'role', 'avatar_choice', 'reward_points', 'referral_code', 'city')
    list_filter = ('role',)
    search_fields = ('user__username', 'user__email', 'referral_code')
