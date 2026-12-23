from decimal import Decimal

from django.conf import settings

from .models import CartRecord, CartRecordItem, Coupon, Product

CART_SESSION_KEY = 'kova_cart'
PROMO_SESSION_KEY = 'kova_promo'
DELIVERY_SESSION_KEY = 'kova_delivery'

PROMO_CODES = {
    'AYODHYA10': Decimal('0.10'),
    'KOVA10': Decimal('0.10'),
    'WELCOME15': Decimal('0.15'),
    'FESTIVE20': Decimal('0.20'),
}

FREE_SHIPPING_THRESHOLD = Decimal('5000.00')
STANDARD_SHIPPING_COST = Decimal('249.00')
EXPRESS_SHIPPING_COST = Decimal('149.00')


class Cart:
    """Session-backed shopping cart with DB persistence for authenticated users and Coupon support."""

    def __init__(self, request):
        self.request = request
        self.session = request.session
        cart = self.session.get(CART_SESSION_KEY)
        if cart is None:
            cart = self.session[CART_SESSION_KEY] = {}
        self.cart = cart
        self.promo_code = self.session.get(PROMO_SESSION_KEY, '')
        self.delivery_option = self.session.get(DELIVERY_SESSION_KEY, 'standard')

        # Hydrate from DB for authenticated users if session cart is empty
        if getattr(request, 'user', None) and request.user.is_authenticated and not self.cart:
            self._hydrate_from_db()

    def _hydrate_from_db(self) -> None:
        record = CartRecord.objects.filter(user=self.request.user).prefetch_related('items__product').first()
        if not record:
            return
        changed = False
        for item in record.items.all():
            if item.product and item.product.is_active and item.product.stock > 0:
                qty = min(item.quantity, item.product.stock)
                self.cart[str(item.product.id)] = {'quantity': qty, 'price': str(item.product.price)}
                changed = True
        if record.promo_code and not self.promo_code:
            self.promo_code = record.promo_code
            self.session[PROMO_SESSION_KEY] = record.promo_code
            changed = True
        if changed:
            self.session.modified = True

    def sync_to_db(self) -> None:
        """Persist current cart items into CartRecord for logged-in customers."""
        user = getattr(self.request, 'user', None)
        if not user or not user.is_authenticated:
            return
        record, _ = CartRecord.objects.get_or_create(user=user)
        record.promo_code = self.promo_code
        record.save(update_fields=['promo_code', 'updated_at'])

        current_ids = set()
        for pid_str, raw in self.cart.items():
            try:
                pid = int(pid_str)
            except ValueError:
                continue
            product = Product.objects.filter(id=pid, is_active=True).first()
            if not product:
                continue
            current_ids.add(pid)
            CartRecordItem.objects.update_or_create(
                cart=record,
                product=product,
                defaults={'quantity': max(1, int(raw['quantity']))},
            )
        CartRecordItem.objects.filter(cart=record).exclude(product_id__in=current_ids).delete()

    def merge_into_db_on_login(self, user) -> None:
        """Merge anonymous session cart with persisted DB cart after login."""
        record, _ = CartRecord.objects.get_or_create(user=user)
        for pid_str, raw in list(self.cart.items()):
            product = Product.objects.filter(id=int(pid_str), is_active=True).first()
            if not product or product.stock <= 0:
                continue
            db_item, created = CartRecordItem.objects.get_or_create(
                cart=record,
                product=product,
                defaults={'quantity': min(int(raw['quantity']), product.stock)},
            )
            if not created:
                db_item.quantity = min(db_item.quantity + int(raw['quantity']), product.stock)
                db_item.save(update_fields=['quantity'])
        self.cart.clear()
        self._hydrate_from_db()

    def add(self, product: Product, quantity: int = 1, override_quantity: bool = False) -> int:
        product_id = str(product.id)
        if product_id not in self.cart:
            self.cart[product_id] = {'quantity': 0, 'price': str(product.price)}

        if override_quantity:
            new_qty = quantity
        else:
            new_qty = self.cart[product_id]['quantity'] + quantity

        new_qty = max(1, min(new_qty, product.stock))
        self.cart[product_id]['quantity'] = new_qty
        self.cart[product_id]['price'] = str(product.price)
        self.save()
        return new_qty

    def remove(self, product_id: int) -> None:
        pid = str(product_id)
        if pid in self.cart:
            del self.cart[pid]
            self.save()

    def set_delivery_option(self, option: str) -> None:
        self.delivery_option = 'express' if option == 'express' else 'standard'
        self.session[DELIVERY_SESSION_KEY] = self.delivery_option
        self.session.modified = True

    def apply_promo(self, code: str) -> bool:
        normalized = code.strip().upper()
        if not normalized:
            self.session[PROMO_SESSION_KEY] = ''
            self.promo_code = ''
            self.save()
            return True

        coupon = Coupon.objects.filter(code__iexact=normalized, is_active=True).first()
        if coupon and coupon.is_valid_for(self.subtotal):
            self.session[PROMO_SESSION_KEY] = coupon.code
            self.promo_code = coupon.code
            self.save()
            return True

        if normalized in PROMO_CODES:
            self.session[PROMO_SESSION_KEY] = normalized
            self.promo_code = normalized
            self.save()
            return True
        return False

    def clear(self) -> None:
        self.session.pop(CART_SESSION_KEY, None)
        self.session.pop(PROMO_SESSION_KEY, None)
        self.session.pop(DELIVERY_SESSION_KEY, None)
        self.cart = {}
        self.promo_code = ''
        self.delivery_option = 'standard'
        self.session.modified = True
        user = getattr(self.request, 'user', None)
        if user and user.is_authenticated:
            CartRecord.objects.filter(user=user).delete()

    def save(self) -> None:
        self.session.modified = True
        self.sync_to_db()

    def __len__(self) -> int:
        return sum(item['quantity'] for item in self.cart.values())

    def __iter__(self):
        product_ids = [int(pid) for pid in self.cart.keys()]
        products = Product.objects.filter(id__in=product_ids, is_active=True).select_related('category', 'brand')
        product_map = {p.id: p for p in products}

        for pid_str, raw_item in list(self.cart.items()):
            product = product_map.get(int(pid_str))
            if not product:
                continue
            price = product.price
            qty = min(int(raw_item['quantity']), max(product.stock, 1))
            yield {
                'product': product,
                'quantity': qty,
                'price': price,
                'line_total': price * qty,
            }

    @property
    def subtotal(self) -> Decimal:
        return sum((item['line_total'] for item in self), Decimal('0.00'))

    @property
    def discount_amount(self) -> Decimal:
        if not self.promo_code:
            return Decimal('0.00')
        coupon = Coupon.objects.filter(code__iexact=self.promo_code, is_active=True).first()
        if coupon:
            return coupon.calculate_discount(self.subtotal)
        rate = PROMO_CODES.get(self.promo_code, Decimal('0.00'))
        if not rate:
            return Decimal('0.00')
        return (self.subtotal * rate).quantize(Decimal('0.01'))

    @property
    def shipping_cost(self) -> Decimal:
        if self.subtotal == Decimal('0.00'):
            return Decimal('0.00')
        if self.delivery_option == 'express':
            return EXPRESS_SHIPPING_COST
        discounted_subtotal = self.subtotal - self.discount_amount
        if discounted_subtotal >= FREE_SHIPPING_THRESHOLD:
            return Decimal('0.00')
        return STANDARD_SHIPPING_COST

    @property
    def amount_to_free_shipping(self) -> Decimal:
        discounted_subtotal = self.subtotal - self.discount_amount
        remaining = FREE_SHIPPING_THRESHOLD - discounted_subtotal
        return max(Decimal('0.00'), remaining)

    @property
    def free_shipping_progress(self) -> int:
        if FREE_SHIPPING_THRESHOLD <= 0:
            return 100
        discounted_subtotal = self.subtotal - self.discount_amount
        pct = int((discounted_subtotal / FREE_SHIPPING_THRESHOLD) * 100)
        return min(100, max(0, pct))

    @property
    def total(self) -> Decimal:
        return max(Decimal('0.00'), self.subtotal - self.discount_amount + self.shipping_cost)

    def to_payload(self) -> dict:
        items = [
            {
                'id': item['product'].id,
                'name': item['product'].name,
                'slug': item['product'].slug,
                'url': item['product'].get_absolute_url(),
                'image_url': item['product'].thumbnail_url,
                'price': f"{item['price']:.2f}",
                'quantity': item['quantity'],
                'stock': item['product'].stock,
                'line_total': f"{item['line_total']:.2f}",
            }
            for item in self
        ]
        return {
            'items': items,
            'count': len(self),
            'promo_code': self.promo_code,
            'delivery_option': self.delivery_option,
            'subtotal': f"{self.subtotal:.2f}",
            'discount_amount': f"{self.discount_amount:.2f}",
            'shipping_cost': f"{self.shipping_cost:.2f}",
            'total': f"{self.total:.2f}",
            'free_shipping_threshold': f"{FREE_SHIPPING_THRESHOLD:.0f}",
            'amount_to_free_shipping': f"{self.amount_to_free_shipping:.2f}",
            'free_shipping_progress': self.free_shipping_progress,
        }
