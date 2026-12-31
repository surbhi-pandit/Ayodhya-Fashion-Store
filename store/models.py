from decimal import Decimal
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify


class Brand(models.Model):
    """Manufacturer or marketplace brand."""

    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)
    tagline = models.CharField(max_length=140, blank=True)
    is_featured = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        return f"{reverse('store:catalog')}?brand={self.slug}"


class Category(models.Model):
    """Product category grouping items in the storefront."""

    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)
    tagline = models.CharField(max_length=140, blank=True)
    description = models.TextField(blank=True)
    icon_name = models.CharField(max_length=32, blank=True, default='grid')
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'name']
        verbose_name_plural = 'Categories'

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        return f"{reverse('store:catalog')}?category={self.slug}"


class Product(models.Model):
    """Marketplace product with brand, specifications, variants, and offer metadata."""

    BADGE_CHOICES = [
        ('', 'None'),
        ('New Arrival', 'New Arrival'),
        ('Bestseller', 'Bestseller'),
        ('Limited Period Offer', 'Limited Period Offer'),
        ('Trending', 'Trending'),
        ('Limited Run', 'Limited Run'),
        ('Studio Pick', 'Studio Pick'),
    ]

    IMAGE_STATUS_GENERIC = 'generic'
    IMAGE_STATUS_MISSING = 'missing'
    IMAGE_STATUS_PROCESSED = 'processed'
    IMAGE_STATUS_PARTIAL = 'partial'
    IMAGE_STATUS_LOW_CONFIDENCE = 'low_confidence'
    IMAGE_STATUS_FAILED = 'failed'
    IMAGE_STATUS_MANUAL_REVIEW = 'manual_review'

    IMAGE_STATUS_CHOICES = [
        (IMAGE_STATUS_GENERIC, 'Generic Placeholder'),
        (IMAGE_STATUS_MISSING, 'Missing Images'),
        (IMAGE_STATUS_PROCESSED, 'Successfully Processed'),
        (IMAGE_STATUS_PARTIAL, 'Partially Processed'),
        (IMAGE_STATUS_LOW_CONFIDENCE, 'Low Confidence Match'),
        (IMAGE_STATUS_FAILED, 'Failed'),
        (IMAGE_STATUS_MANUAL_REVIEW, 'Manual Review Required'),
    ]

    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='products',
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='products',
    )
    seller = models.ForeignKey(
        'Seller',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='products',
        help_text='Owning marketplace seller. Null means Kova Store / Admin platform listing.',
    )
    sub_category = models.CharField(
        max_length=60,
        blank=True,
        help_text='Sub-type tag such as Phones, Laptops, Smart TVs, Smartwatches, Refrigerators, Shirt, Pant.',
    )
    search_keywords = models.CharField(
        max_length=255,
        blank=True,
        help_text='Additional search terms and synonyms for catalog search.',
    )
    name = models.CharField(max_length=140)
    slug = models.SlugField(max_length=160, unique=True)
    sku = models.CharField(max_length=32, unique=True)
    subtitle = models.CharField(max_length=180)
    description = models.TextField()
    materials = models.CharField(max_length=220, blank=True)
    dimensions = models.CharField(max_length=140, blank=True)
    specifications = models.JSONField(default=dict, blank=True)
    warranty_info = models.CharField(max_length=140, default='1 Year Manufacturer Warranty')
    return_policy = models.CharField(max_length=140, default='7-Day Replacement & Easy Return')
    price = models.DecimalField(max_digits=10, decimal_places=2)
    compare_at_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    image_path = models.CharField(
        max_length=255,
        help_text='Static path under static/ (e.g. store/images/product-lamp.jpg) or full URL.',
    )
    main_image_file = models.CharField(
        max_length=320,
        blank=True,
        help_text='Relative path under MEDIA_ROOT for automated main image.',
    )
    thumbnail_file = models.CharField(
        max_length=320,
        blank=True,
        help_text='Relative path under MEDIA_ROOT for optimized thumbnail.',
    )
    image_status = models.CharField(
        max_length=24,
        choices=IMAGE_STATUS_CHOICES,
        default=IMAGE_STATUS_GENERIC,
        db_index=True,
    )
    image_confidence = models.FloatField(null=True, blank=True)
    image_search_query = models.CharField(max_length=320, blank=True)
    image_last_updated = models.DateTimeField(null=True, blank=True)
    image_last_error = models.TextField(blank=True)
    image_verified = models.BooleanField(default=False)
    badge = models.CharField(max_length=24, choices=BADGE_CHOICES, blank=True)
    stock = models.PositiveIntegerField(default=10)
    popularity_score = models.PositiveIntegerField(default=60)
    is_featured = models.BooleanField(default=False)
    is_trending = models.BooleanField(default=False)
    is_bestseller = models.BooleanField(default=False)
    is_limited_offer = models.BooleanField(default=False)
    is_demo_data = models.BooleanField(default=True)
    offer_ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_featured', '-popularity_score', '-created_at']
        indexes = [
            models.Index(fields=['slug']),
            models.Index(fields=['is_active', 'price']),
            models.Index(fields=['is_active', 'category']),
            models.Index(fields=['is_active', 'brand']),
            models.Index(fields=['is_active', 'is_featured']),
            models.Index(fields=['is_active', 'is_trending']),
            models.Index(fields=['is_active', 'is_bestseller']),
            models.Index(fields=['is_active', 'is_limited_offer']),
        ]

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        return reverse('store:product_detail', kwargs={'slug': self.slug})

    @property
    def is_in_stock(self) -> bool:
        return self.stock > 0

    @property
    def discount_percent(self) -> int:
        if self.compare_at_price and self.compare_at_price > self.price:
            diff = self.compare_at_price - self.price
            return int((diff / self.compare_at_price) * 100)
        return 0

    @property
    def is_offer_live(self) -> bool:
        if not self.is_limited_offer:
            return False
        if self.offer_ends_at and timezone.now() >= self.offer_ends_at:
            return False
        return True

    @property
    def average_rating(self) -> float:
        # Reuse pre-annotated avg_rating when available to prevent N+1 queries
        if hasattr(self, 'avg_rating'):
            return round(float(self.avg_rating), 1) if self.avg_rating is not None else 4.5
        prefetched = getattr(self, '_prefetched_objects_cache', {})
        if 'reviews' in prefetched:
            reviews = list(prefetched['reviews'])
            if not reviews:
                return 4.5
            return round(sum(r.rating for r in reviews) / len(reviews), 1)
        reviews = list(self.reviews.all())
        if not reviews:
            return 4.5
        return round(sum(r.rating for r in reviews) / len(reviews), 1)

    @property
    def review_count(self) -> int:
        # Reuse pre-annotated rev_count/review_cnt when available to prevent N+1 queries
        if hasattr(self, 'rev_count'):
            return int(self.rev_count or 0)
        if hasattr(self, 'review_cnt'):
            return int(self.review_cnt or 0)
        prefetched = getattr(self, '_prefetched_objects_cache', {})
        if 'reviews' in prefetched:
            return len(prefetched['reviews'])
        return self.reviews.count()

    @property
    def main_image_url(self) -> str:
        if self.main_image_file:
            rel = self.main_image_file.replace('\\', '/').lstrip('/')
            return f"{settings.MEDIA_URL}{rel}"
        path = (self.image_path or '').strip()
        if path.startswith(('http://', 'https://', '/')):
            return path
        if path:
            return f"{settings.STATIC_URL}{path.lstrip('/')}"
        return ''

    @property
    def thumbnail_url(self) -> str:
        if self.thumbnail_file:
            rel = self.thumbnail_file.replace('\\', '/').lstrip('/')
            return f"{settings.MEDIA_URL}{rel}"
        return self.main_image_url

    @property
    def is_generic_image(self) -> bool:
        if self.main_image_file:
            return False
        path = (self.image_path or '').lower()
        return (not path) or path.endswith('.svg') or path.startswith('store/images/')

    @property
    def valid_gallery_count(self) -> int:
        return self.images.filter(is_valid=True).count()


class ProductImage(models.Model):
    """Additional gallery image for a product."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='images')
    image_path = models.CharField(max_length=255)
    media_path = models.CharField(max_length=320, blank=True, help_text='Relative path under MEDIA_ROOT.')
    thumbnail_path = models.CharField(max_length=320, blank=True)
    alt_text = models.CharField(max_length=140, blank=True)
    source_url = models.URLField(max_length=700, blank=True)
    source_domain = models.CharField(max_length=160, blank=True)
    confidence_score = models.FloatField(null=True, blank=True)
    perceptual_hash = models.CharField(max_length=64, blank=True, db_index=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    file_size = models.PositiveIntegerField(null=True, blank=True)
    is_primary = models.BooleanField(default=False)
    is_automated = models.BooleanField(default=False)
    is_valid = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)

    class Meta:
        ordering = ['sort_order', 'id']

    def __str__(self) -> str:
        return f"{self.product.name} image #{self.sort_order}"

    @property
    def image_url(self) -> str:
        if self.media_path:
            rel = self.media_path.replace('\\', '/').lstrip('/')
            return f"{settings.MEDIA_URL}{rel}"
        path = (self.image_path or '').strip()
        if path.startswith(('http://', 'https://', '/')):
            return path
        if path:
            return f"{settings.STATIC_URL}{path.lstrip('/')}"
        return ''

    @property
    def thumbnail_url(self) -> str:
        if self.thumbnail_path:
            rel = self.thumbnail_path.replace('\\', '/').lstrip('/')
            return f"{settings.MEDIA_URL}{rel}"
        return self.image_url


class ImageAutomationLog(models.Model):
    """Audit log recording each automated image discovery and processing attempt."""

    STATUS_CHOICES = [
        ('processed', 'Processed'),
        ('partial', 'Partial'),
        ('low_confidence', 'Low Confidence'),
        ('failed', 'Failed'),
        ('dry_run', 'Dry Run'),
        ('skipped', 'Skipped'),
    ]

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='image_logs')
    search_query = models.CharField(max_length=320, blank=True)
    provider = models.CharField(max_length=40, default='serpapi')
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, db_index=True)
    candidates_found = models.PositiveIntegerField(default=0)
    candidates_rejected = models.PositiveIntegerField(default=0)
    images_downloaded = models.PositiveIntegerField(default=0)
    avg_confidence = models.FloatField(null=True, blank=True)
    max_confidence = models.FloatField(null=True, blank=True)
    selected_urls = models.JSONField(default=list, blank=True)
    local_paths = models.JSONField(default=list, blank=True)
    error_message = models.TextField(blank=True)
    is_dry_run = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"{self.product.sku} [{self.status}] ({self.created_at:%Y-%m-%d %H:%M})"


class ProductVariant(models.Model):
    """Color, size, or storage variant for a product."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='variants')
    color_name = models.CharField(max_length=40, blank=True)
    color_hex = models.CharField(max_length=16, default='#18181b')
    size_or_storage = models.CharField(max_length=40, blank=True)
    sku = models.CharField(max_length=40, blank=True)
    price_delta = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal('0.00'))
    stock = models.PositiveIntegerField(default=10)

    class Meta:
        ordering = ['id']

    def __str__(self) -> str:
        parts = [p for p in [self.color_name, self.size_or_storage] if p]
        return f"{self.product.name} ({' / '.join(parts)})"


class Review(models.Model):
    """Customer review for a product."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviews',
    )
    author_name = models.CharField(max_length=80)
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    comment = models.TextField()
    is_approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['product', 'is_approved']),
        ]

    def __str__(self) -> str:
        return f"{self.author_name} — {self.product.name} ({self.rating}/5)"


class WishlistItem(models.Model):
    """Persisted wishlist item for signed-in users."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='wishlist_items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='wishlisted_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'product')
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"{self.user.username} -> {self.product.name}"


class CartRecord(models.Model):
    """Database-backed persistent cart for signed-in customers."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cart_record')
    promo_code = models.CharField(max_length=32, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Cart({self.user.username})"


class CartRecordItem(models.Model):
    """Line item inside a persistent CartRecord."""

    cart = models.ForeignKey(CartRecord, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)

    class Meta:
        unique_together = ('cart', 'product')


class Address(models.Model):
    """Saved Indian delivery address for a customer."""

    LABEL_CHOICES = [('Home', 'Home'), ('Work', 'Work'), ('Other', 'Other')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='addresses')
    label = models.CharField(max_length=20, choices=LABEL_CHOICES, default='Home')
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=32)
    house_number = models.CharField(max_length=120, blank=True, default='')
    street_address = models.CharField(max_length=220, blank=True, default='')
    address_line = models.CharField(max_length=220)
    landmark = models.CharField(max_length=120, blank=True)
    area = models.CharField(max_length=140, blank=True, default='')
    city = models.CharField(max_length=80)
    state = models.CharField(max_length=80, default='Maharashtra')
    postal_code = models.CharField(max_length=12)
    country = models.CharField(max_length=80, default='India')
    formatted_address = models.CharField(max_length=320, blank=True, default='')
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_default', '-created_at']

    def __str__(self) -> str:
        return f"{self.label}: {self.full_name}, {self.city} ({self.postal_code})"

    @property
    def has_coordinates(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def display_address_line(self) -> str:
        if self.address_line:
            return self.address_line
        parts = [p.strip() for p in (self.house_number, self.street_address, self.area) if p and p.strip()]
        return ', '.join(parts)

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'label': self.label,
            'address_type': self.label,
            'full_name': self.full_name,
            'phone': self.phone,
            'phone_number': self.phone,
            'house_number': self.house_number,
            'street_address': self.street_address,
            'address_line': self.display_address_line,
            'landmark': self.landmark,
            'area': self.area,
            'city': self.city,
            'state': self.state,
            'postal_code': self.postal_code,
            'pincode': self.postal_code,
            'country': self.country,
            'formatted_address': self.formatted_address,
            'latitude': float(self.latitude) if self.latitude is not None else None,
            'longitude': float(self.longitude) if self.longitude is not None else None,
            'has_coordinates': self.has_coordinates,
            'is_default': self.is_default,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class Coupon(models.Model):
    """Database-managed discount coupon."""

    TYPE_PERCENT = 'percent'
    TYPE_FLAT = 'flat'
    TYPE_CHOICES = [(TYPE_PERCENT, 'Percentage (%)'), (TYPE_FLAT, 'Flat Amount (₹)')]

    code = models.CharField(max_length=32, unique=True)
    description = models.CharField(max_length=160, blank=True)
    discount_type = models.CharField(max_length=12, choices=TYPE_CHOICES, default=TYPE_PERCENT)
    discount_value = models.DecimalField(max_digits=9, decimal_places=2)
    min_order_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    max_discount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return self.code

    def is_valid_for(self, subtotal: Decimal) -> bool:
        if not self.is_active:
            return False
        if self.expires_at and timezone.now() >= self.expires_at:
            return False
        return subtotal >= self.min_order_amount

    def calculate_discount(self, subtotal: Decimal) -> Decimal:
        if not self.is_valid_for(subtotal):
            return Decimal('0.00')
        if self.discount_type == self.TYPE_FLAT:
            disc = min(subtotal, self.discount_value)
        else:
            disc = (subtotal * self.discount_value / Decimal('100')).quantize(Decimal('0.01'))
            if self.max_discount:
                disc = min(disc, self.max_discount)
        return disc


class Order(models.Model):
    """Customer order placed through the storefront checkout."""

    STATUS_PENDING = 'pending'
    STATUS_CONFIRMED = 'confirmed'
    STATUS_PROCESSING = 'processing'
    STATUS_SHIPPED = 'shipped'
    STATUS_OUT_FOR_DELIVERY = 'out_for_delivery'
    STATUS_DELIVERED = 'delivered'
    STATUS_CANCELLED = 'cancelled'
    STATUS_RETURNED = 'returned'
    STATUS_REFUNDED = 'refunded'

    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_CONFIRMED, 'Confirmed'),
        (STATUS_PROCESSING, 'Processing'),
        (STATUS_SHIPPED, 'Shipped'),
        (STATUS_OUT_FOR_DELIVERY, 'Out for Delivery'),
        (STATUS_DELIVERED, 'Delivered'),
        (STATUS_CANCELLED, 'Cancelled'),
        (STATUS_RETURNED, 'Returned'),
        (STATUS_REFUNDED, 'Refunded'),
    ]

    PAYMENT_COD = 'cod'
    PAYMENT_CARD = 'card'
    PAYMENT_UPI = 'upi'
    PAYMENT_NETBANKING = 'netbanking'
    PAYMENT_RAZORPAY = 'razorpay'

    PAYMENT_METHOD_CHOICES = [
        (PAYMENT_UPI, 'UPI (GPay / PhonePe / Paytm)'),
        (PAYMENT_CARD, 'Credit / Debit Card'),
        (PAYMENT_NETBANKING, 'Net Banking'),
        (PAYMENT_RAZORPAY, 'Razorpay Test Sandbox'),
        (PAYMENT_COD, 'Cash on Delivery (COD)'),
    ]

    PAY_PENDING = 'pending'
    PAY_PAID = 'paid'
    PAY_COD_DUE = 'cod_due'
    PAY_EXPIRED = 'expired'
    PAY_REFUNDED = 'refunded'

    PAYMENT_STATUS_CHOICES = [
        (PAY_PENDING, 'Awaiting Payment'),
        (PAY_PAID, 'Paid'),
        (PAY_COD_DUE, 'Pay on Delivery'),
        (PAY_EXPIRED, 'Session Expired'),
        (PAY_REFUNDED, 'Refunded'),
    ]

    DELIVERY_STANDARD = 'standard'
    DELIVERY_EXPRESS = 'express'
    DELIVERY_CHOICES = [
        (DELIVERY_STANDARD, 'Standard Delivery (3–5 Days · ₹149)'),
        (DELIVERY_EXPRESS, 'Express Delivery (1–2 Days · ₹249)'),
    ]

    REFUND_NONE = 'none'
    REFUND_INITIATED = 'initiated'
    REFUND_COMPLETED = 'completed'
    REFUND_CHOICES = [
        (REFUND_NONE, 'No Refund'),
        (REFUND_INITIATED, 'Refund Initiated'),
        (REFUND_COMPLETED, 'Refund Completed'),
    ]

    order_number = models.CharField(max_length=24, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
    )
    selected_address = models.ForeignKey(
        Address,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
    )
    full_name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=32)
    address_line = models.CharField(max_length=220)
    delivery_landmark = models.CharField(max_length=120, blank=True, default='')
    delivery_area = models.CharField(max_length=140, blank=True, default='')
    delivery_state = models.CharField(max_length=80, blank=True, default='')
    delivery_formatted_address = models.CharField(max_length=320, blank=True, default='')
    delivery_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    delivery_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    city = models.CharField(max_length=80)
    postal_code = models.CharField(max_length=24)
    country = models.CharField(max_length=80, default='India')
    notes = models.TextField(blank=True)
    delivery_option = models.CharField(max_length=16, choices=DELIVERY_CHOICES, default=DELIVERY_STANDARD)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
    )
    payment_method = models.CharField(
        max_length=16,
        choices=PAYMENT_METHOD_CHOICES,
        default=PAYMENT_COD,
    )
    payment_status = models.CharField(
        max_length=16,
        choices=PAYMENT_STATUS_CHOICES,
        default=PAY_PENDING,
    )
    refund_status = models.CharField(
        max_length=16,
        choices=REFUND_CHOICES,
        default=REFUND_NONE,
    )
    payment_reference = models.CharField(max_length=64, blank=True)
    razorpay_payment_id = models.CharField(max_length=64, blank=True)
    netbanking_bank = models.CharField(max_length=60, blank=True)
    upi_id = models.CharField(max_length=100, blank=True)
    upi_expires_at = models.DateTimeField(null=True, blank=True)
    card_last4 = models.CharField(max_length=4, blank=True)
    card_brand = models.CharField(max_length=24, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    email_sent = models.BooleanField(default=False)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    sms_sent = models.BooleanField(default=False)
    sms_sent_at = models.DateTimeField(null=True, blank=True)
    sms_message = models.TextField(blank=True)
    promo_code = models.CharField(max_length=32, blank=True)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    shipping_cost = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    total = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['status', 'created_at']),
        ]

    def save(self, *args, **kwargs):
        if not self.order_number:
            self.order_number = f"AF-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.order_number} ({self.full_name})"

    def get_absolute_url(self) -> str:
        return reverse('store:order_detail', kwargs={'order_number': self.order_number})

    @property
    def can_cancel(self) -> bool:
        return self.status in {self.STATUS_PENDING, self.STATUS_CONFIRMED, self.STATUS_PROCESSING}

    @property
    def can_return(self) -> bool:
        return self.status == self.STATUS_DELIVERED

    @property
    def is_upi_active(self) -> bool:
        return (
            self.payment_method == self.PAYMENT_UPI
            and self.payment_status == self.PAY_PENDING
            and self.upi_expires_at is not None
            and timezone.now() < self.upi_expires_at
        )

    @property
    def upi_seconds_remaining(self) -> int:
        if not self.upi_expires_at:
            return 0
        return max(0, int((self.upi_expires_at - timezone.now()).total_seconds()))


class OrderItem(models.Model):
    """Line item belonging to an Order."""

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='items',
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        related_name='order_items',
    )
    product_name = models.CharField(max_length=140)
    variant_label = models.CharField(max_length=80, blank=True)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"{self.quantity} x {self.product_name}"

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity


class PaymentTransaction(models.Model):
    """Audit record of a payment gateway transaction (never stores raw card/CVV)."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='transactions')
    gateway = models.CharField(max_length=32)
    transaction_id = models.CharField(max_length=64, unique=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=24, default='captured')
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"{self.transaction_id} ({self.gateway}: {self.status})"


class ReturnRequest(models.Model):
    """Customer return, replacement, or cancellation log."""

    TYPE_CHOICES = [('return', 'Return & Refund'), ('replace', 'Replacement')]
    STATUS_CHOICES = [
        ('requested', 'Requested'),
        ('approved', 'Approved'),
        ('picked_up', 'Picked Up'),
        ('refunded', 'Refunded'),
        ('rejected', 'Rejected'),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='return_requests')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    request_type = models.CharField(max_length=16, choices=TYPE_CHOICES, default='return')
    reason = models.TextField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='requested')
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"{self.order.order_number} ({self.status})"


class SearchHistory(models.Model):
    """Tracks user/session product search history for autocomplete & recommendations."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    query = models.CharField(max_length=120)
    category_slug = models.CharField(max_length=90, blank=True)
    results_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"{self.query} ({self.results_count})"


class NewsletterSubscriber(models.Model):
    """Email subscription captured from the storefront footer."""

    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return self.email


class LimitedOffer(models.Model):
    """Admin-configurable limited-period flash offer banner with live countdown."""

    title = models.CharField(max_length=140)
    subtitle = models.CharField(max_length=220, blank=True)
    badge_text = models.CharField(max_length=40, default='Limited Period Offer')
    promo_code = models.CharField(max_length=32, blank=True, default='AYODHYA10')
    discount_percent = models.PositiveSmallIntegerField(default=10)
    ends_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_active', 'ends_at']

    def __str__(self) -> str:
        return f"{self.title} ({'Active' if self.is_live else 'Ended'})"

    @property
    def is_live(self) -> bool:
        return self.is_active and timezone.now() < self.ends_at

    @property
    def seconds_remaining(self) -> int:
        if not self.is_live:
            return 0
        return max(0, int((self.ends_at - timezone.now()).total_seconds()))


class Seller(models.Model):
    """Marketplace seller account profile linked to Django's User model."""

    STATUS_PENDING = 'PENDING'
    STATUS_APPROVED = 'APPROVED'
    STATUS_REJECTED = 'REJECTED'
    STATUS_SUSPENDED = 'SUSPENDED'

    APPROVAL_STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending Approval'),
        (STATUS_APPROVED, 'Approved'),
        (STATUS_REJECTED, 'Rejected'),
        (STATUS_SUSPENDED, 'Suspended'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='seller_profile',
    )
    full_name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=32)
    store_name = models.CharField(max_length=120)
    store_slug = models.SlugField(max_length=140, unique=True, blank=True)
    store_description = models.TextField(blank=True)
    business_address = models.TextField()
    gst_number = models.CharField(max_length=32, blank=True)
    pan_number = models.CharField(max_length=24, blank=True)
    approval_status = models.CharField(
        max_length=16,
        choices=APPROVAL_STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )
    is_active = models.BooleanField(default=True)
    admin_notes = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.store_slug:
            base = slugify(self.store_name) or f'seller-{uuid.uuid4().hex[:6]}'
            candidate = base[:130]
            counter = 1
            while Seller.objects.filter(store_slug=candidate).exclude(pk=self.pk).exists():
                candidate = f'{base[:120]}-{counter}'
                counter += 1
            self.store_slug = candidate
        super().save(*args, **kwargs)

    @property
    def is_approved(self) -> bool:
        return self.approval_status == self.STATUS_APPROVED and self.is_active

    def __str__(self) -> str:
        return f'{self.store_name} ({self.approval_status})'


class CustomerProfile(models.Model):
    """User role and profile storing avatar, referral code, and rewards balance."""

    ROLE_ADMIN = 'ADMIN'
    ROLE_SELLER = 'SELLER'
    ROLE_CUSTOMER = 'CUSTOMER'

    ROLE_CHOICES = [
        (ROLE_ADMIN, 'Admin'),
        (ROLE_SELLER, 'Seller'),
        (ROLE_CUSTOMER, 'Customer'),
    ]

    AVATAR_CHOICES = [
        ('avatar-1', 'Saffron Crest'),
        ('avatar-2', 'Charcoal Studio'),
        ('avatar-3', 'Forest Olive'),
        ('avatar-4', 'Royal Terracotta'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    role = models.CharField(
        max_length=16,
        choices=ROLE_CHOICES,
        default=ROLE_CUSTOMER,
        db_index=True,
    )
    avatar_choice = models.CharField(max_length=32, choices=AVATAR_CHOICES, default='avatar-1')
    phone = models.CharField(max_length=32, blank=True)
    city = models.CharField(max_length=80, blank=True)
    reward_points = models.PositiveIntegerField(default=250)
    referral_code = models.CharField(max_length=24, unique=True, blank=True)
    total_saved = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.referral_code:
            prefix = (self.user.username[:4] if self.user_id else 'AYOD').upper()
            self.referral_code = f"AF-{prefix}-{uuid.uuid4().hex[:4].upper()}"
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.user.username} ({self.role} · {self.reward_points} pts)"


def get_or_create_profile(user) -> CustomerProfile | None:
    if not user or not user.is_authenticated:
        return None
    default_role = (
        CustomerProfile.ROLE_ADMIN
        if (user.is_superuser or user.is_staff)
        else (
            CustomerProfile.ROLE_SELLER
            if Seller.objects.filter(user=user).exists()
            else CustomerProfile.ROLE_CUSTOMER
        )
    )
    profile, _ = CustomerProfile.objects.get_or_create(
        user=user,
        defaults={'role': default_role},
    )
    if (user.is_superuser or user.is_staff) and profile.role != CustomerProfile.ROLE_ADMIN:
        profile.role = CustomerProfile.ROLE_ADMIN
        profile.save(update_fields=['role'])
    return profile
