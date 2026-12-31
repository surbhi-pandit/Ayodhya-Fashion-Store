from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from store.models import Address, Coupon, CustomerProfile, NewsletterSubscriber, Order, Product, WishlistItem


class StorefrontTests(TestCase):
    """End-to-end tests for catalog, cart, promo codes, checkout, and order tracking."""

    @classmethod
    def setUpTestData(cls):
        call_command('seed_store')

    def test_home_and_catalog_pages_render(self):
        home_res = self.client.get(reverse('store:home'))
        self.assertEqual(home_res.status_code, 200)
        self.assertContains(home_res, 'Ayodhya')
        self.assertContains(home_res, 'Limited Period Offer')
        self.assertContains(home_res, 'id="ai-fab-btn"')

        cat_res = self.client.get(reverse('store:catalog'))
        self.assertEqual(cat_res.status_code, 200)
        self.assertContains(cat_res, 'Apple iPhone 17 Pro')

    def test_catalog_search_and_category_filter(self):
        res = self.client.get(reverse('store:catalog'), {'q': 'brass'})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Solis Brushed Brass Lamp')
        self.assertNotContains(res, 'Fluted Limestone Indoor Planter')

        cat_res = self.client.get(reverse('store:catalog'), {'category': 'furniture-home'})
        self.assertEqual(cat_res.status_code, 200)
        self.assertContains(cat_res, 'Kuro Stoneware Coffee Carafe')

        # Sub-category & keyword search checks across marketplace categories
        for query, expected_name in [
            ('iphone', 'Apple iPhone 17 Pro'),
            ('laptops', 'Dell Inspiron 14 Plus Ultrabook'),
            ('phone accessories', '65W GaN Charger'),
            ('shirt', 'Sora Organic Cotton Casual Shirt'),
            ('pant', 'Tailored Stretch Cotton Chino Pant'),
            ('tshirt', 'Heavyweight Supima Crew T-Shirt'),
            ('lower', 'Tapered Charcoal Cotton Track Lower'),
            ('fridge', 'LG 324L 3-Star Double-Door Refrigerator'),
        ]:
            q_res = self.client.get(reverse('store:catalog'), {'q': query})
            self.assertEqual(q_res.status_code, 200)
            self.assertContains(q_res, expected_name)

    def test_guest_checkout_redirects_to_login(self):
        product = Product.objects.get(slug='kuro-stoneware-carafe')
        self.client.post(reverse('store:cart_add', args=[product.id]), {'quantity': 1})

        get_res = self.client.get(reverse('store:checkout'))
        self.assertRedirects(get_res, f"{reverse('store:login')}?next={reverse('store:checkout')}")

        post_res = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Guest User',
                'email': 'guest@example.com',
                'phone': '+91 98200 12345',
                'address_line': '100 Studio Lane',
                'city': 'Mumbai',
                'postal_code': '400001',
                'country': 'India',
                'payment_method': Order.PAYMENT_COD,
            },
        )
        self.assertRedirects(post_res, f"{reverse('store:login')}?next={reverse('store:checkout')}")
        self.assertFalse(Order.objects.filter(email='guest@example.com').exists())

    def test_cart_add_promo_and_checkout_flow(self):
        shopper = User.objects.create_user(username='amol_buyer', email='amol@example.com', password='Password!123')
        self.client.force_login(shopper)
        product = Product.objects.get(slug='kuro-stoneware-carafe')
        initial_stock = product.stock
        variant = product.variants.first()
        initial_variant_stock = variant.stock if variant else None

        # AJAX add to cart
        add_res = self.client.post(
            reverse('store:cart_add', args=[product.id]),
            {'quantity': 2},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(add_res.status_code, 200)
        payload = add_res.json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['cart']['count'], 2)
        # Carafe is ₹1,199 x 2 = ₹2,398.00
        self.assertEqual(payload['cart']['subtotal'], '2398.00')

        # Apply AYODHYA10 promo code (10% off)
        promo_res = self.client.post(
            reverse('store:cart_apply_promo'),
            {'promo_code': 'AYODHYA10'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(promo_res.status_code, 200)
        promo_payload = promo_res.json()
        self.assertEqual(promo_payload['cart']['discount_amount'], '239.80')
        # 2398 - 239.80 = 2158.20 (< 5000 free shipping threshold -> ₹149 shipping)
        self.assertEqual(promo_payload['cart']['shipping_cost'], '149.00')
        self.assertEqual(promo_payload['cart']['total'], '2307.20')

        # Checkout via Cash on Delivery
        checkout_res = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Amol Vishwakarma',
                'email': 'amol@example.com',
                'phone': '+91 98200 12345',
                'address_line': '100 Studio Lane',
                'city': 'Mumbai',
                'postal_code': '400001',
                'country': 'India',
                'notes': 'Leave at reception',
                'payment_method': Order.PAYMENT_COD,
            },
        )
        self.assertEqual(checkout_res.status_code, 302)

        order = Order.objects.get(email='amol@example.com')
        self.assertEqual(order.total, Decimal('2307.20'))
        self.assertEqual(order.payment_method, Order.PAYMENT_COD)
        self.assertEqual(order.payment_status, Order.PAY_COD_DUE)
        self.assertTrue(order.email_sent)
        self.assertTrue(order.sms_sent)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(order.items.count(), 1)

        product.refresh_from_db()
        self.assertEqual(product.stock, initial_stock - 2)
        if variant:
            variant.refresh_from_db()
            self.assertLessEqual(variant.stock, product.stock)

        # Confirm success & detail pages load with unique per-order animation
        success_res = self.client.get(reverse('store:order_success', args=[order.order_number]))
        self.assertEqual(success_res.status_code, 200)
        self.assertContains(success_res, order.order_number)
        self.assertContains(success_res, 'mode-anim-cod')
        self.assertContains(success_res, 'replay-order-anim')
        self.assertContains(success_res, 'Confirmation Email')
        self.assertContains(success_res, 'Confirmation SMS')

        detail_res = self.client.get(reverse('store:order_detail', args=[order.order_number]))
        self.assertEqual(detail_res.status_code, 200)

    def test_card_payment_checkout_and_notifications(self):
        shopper = User.objects.create_user(username='priya_buyer', email='priya@example.com', password='Password!123')
        self.client.force_login(shopper)
        product = Product.objects.get(slug='solis-brushed-brass-lamp')
        self.client.post(reverse('store:cart_add', args=[product.id]), {'quantity': 1})

        res = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Priya Sharma',
                'email': 'priya@example.com',
                'phone': '+91 98111 22334',
                'address_line': '22 Linking Road',
                'city': 'Mumbai',
                'postal_code': '400050',
                'country': 'India',
                'payment_method': Order.PAYMENT_CARD,
                'card_holder': 'Priya Sharma',
                'card_number': '4532 1234 5678 4242',
                'card_expiry': '08/29',
                'card_cvv': '842',
            },
        )
        self.assertEqual(res.status_code, 302)
        order = Order.objects.get(email='priya@example.com')
        self.assertEqual(order.payment_status, Order.PAY_PAID)
        self.assertEqual(order.card_brand, 'Visa')
        self.assertEqual(order.card_last4, '4242')
        self.assertTrue(order.email_sent)
        self.assertTrue(order.sms_sent)
        self.assertEqual(len(mail.outbox), 1)
        card_success = self.client.get(reverse('store:order_success', args=[order.order_number]))
        self.assertContains(card_success, 'mode-anim-card')

    def test_upi_15min_activation_confirmation_and_expiry_redirect(self):
        shopper = User.objects.create_user(username='rohan_buyer', email='rohan@example.com', password='Password!123')
        self.client.force_login(shopper)
        product = Product.objects.get(slug='dieter-analog-desk-clock')
        initial_stock = product.stock
        self.client.post(reverse('store:cart_add', args=[product.id]), {'quantity': 1})

        # Start UPI checkout -> redirects to 15-min UPI gateway
        res = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Rohan Mehta',
                'email': 'rohan@example.com',
                'phone': '+91 99000 55443',
                'address_line': '8 MG Road',
                'city': 'Bengaluru',
                'postal_code': '560001',
                'country': 'India',
                'payment_method': Order.PAYMENT_UPI,
                'upi_id': 'rohan@okaxis',
            },
        )
        order = Order.objects.get(email='rohan@example.com')
        self.assertRedirects(res, reverse('store:upi_payment', args=[order.order_number]))
        self.assertEqual(order.payment_status, Order.PAY_PENDING)
        self.assertTrue(order.is_upi_active)
        self.assertGreater(order.upi_seconds_remaining, 850)

        # Simulate 15-minute expiry -> redirects back to checkout and preserves cart
        Order.objects.filter(id=order.id).update(upi_expires_at=timezone.now() - timedelta(seconds=5))
        expired_res = self.client.get(reverse('store:upi_payment', args=[order.order_number]))
        self.assertRedirects(expired_res, reverse('store:checkout'))
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PAY_EXPIRED)
        self.assertEqual(order.status, Order.STATUS_CANCELLED)
        product.refresh_from_db()
        self.assertEqual(product.stock, initial_stock)

        # Retry UPI checkout and complete payment within 15 minutes
        retry_res = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Rohan Mehta',
                'email': 'rohan@example.com',
                'phone': '+91 99000 55443',
                'address_line': '8 MG Road',
                'city': 'Bengaluru',
                'postal_code': '560001',
                'country': 'India',
                'payment_method': Order.PAYMENT_UPI,
                'upi_id': 'rohan@okaxis',
            },
        )
        paid_order = Order.objects.filter(email='rohan@example.com').first()
        self.assertRedirects(retry_res, reverse('store:upi_payment', args=[paid_order.order_number]))

        confirm_res = self.client.post(
            reverse('store:upi_payment', args=[paid_order.order_number]),
            {'action': 'confirm', 'upi_id': 'rohan@okaxis'},
        )
        self.assertRedirects(confirm_res, reverse('store:order_success', args=[paid_order.order_number]))
        upi_success = self.client.get(reverse('store:order_success', args=[paid_order.order_number]))
        self.assertContains(upi_success, 'mode-anim-upi')
        paid_order.refresh_from_db()
        self.assertEqual(paid_order.payment_status, Order.PAY_PAID)
        self.assertEqual(paid_order.status, Order.STATUS_CONFIRMED)
        self.assertTrue(paid_order.email_sent)
        self.assertTrue(paid_order.sms_sent)
        product.refresh_from_db()
        self.assertEqual(product.stock, initial_stock - 1)

    def test_product_review_and_newsletter(self):
        product = Product.objects.get(slug='dieter-analog-desk-clock')
        rev_res = self.client.post(
            product.get_absolute_url(),
            {
                'author_name': 'Nadia K.',
                'rating': 5,
                'comment': 'Zero ticking sound and crisp dial legibility.',
            },
        )
        self.assertEqual(rev_res.status_code, 302)
        self.assertTrue(product.reviews.filter(author_name='Nadia K.').exists())

        news_res = self.client.post(
            reverse('store:newsletter_subscribe'),
            {'email': 'studio.fan@example.com'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(news_res.status_code, 200)
        self.assertTrue(NewsletterSubscriber.objects.filter(email='studio.fan@example.com').exists())

    def test_ai_recommendations_and_natural_language_finder(self):
        # Product detail tracks viewed product & renders AI smart pairings
        laptop = Product.objects.get(slug='aether-pro-14-ultrabook')
        detail_res = self.client.get(laptop.get_absolute_url())
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, 'Frequently Bought Together')

        # AI Finder with budget constraint ("under 5000") + fitness intent
        ai_res = self.client.get(
            reverse('store:ai_finder'),
            {'prompt': 'Gift for fitness lover under 5000'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ai_res.status_code, 200)
        data = ai_res.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['max_budget'], 5000.0)
        self.assertTrue(len(data['results']) >= 1)
        for rec in data['results']:
            self.assertLessEqual(float(rec['price']), 5000.0)

    def test_profile_and_rewards_account_flow(self):
        reg_res = self.client.post(
            reverse('store:register'),
            {
                'username': 'ayodhyafan',
                'first_name': 'Amol',
                'last_name': 'V',
                'email': 'fan@ayodhyafashion.in',
                'password1': 'StrongPass!2026',
                'password2': 'StrongPass!2026',
            },
        )
        self.assertRedirects(reg_res, reverse('store:home'))
        profile = CustomerProfile.objects.get(user__username='ayodhyafan')
        self.assertEqual(profile.reward_points, 250)

        prof_res = self.client.get(reverse('store:profile'))
        self.assertEqual(prof_res.status_code, 200)
        self.assertContains(prof_res, profile.referral_code)

        rew_res = self.client.get(reverse('store:rewards'))
        self.assertEqual(rew_res.status_code, 200)
        self.assertContains(rew_res, '250 pts')

    def test_rest_api_autocomplete_and_pincode_check(self):
        # Products API with price + brand filters
        api_res = self.client.get(reverse('store:api_products'), {'brand': 'apple', 'max_price': '150000'})
        self.assertEqual(api_res.status_code, 200)
        data = api_res.json()
        self.assertTrue(data['ok'])
        self.assertGreaterEqual(data['count'], 3)

        # Product detail API
        p_res = self.client.get(reverse('store:api_product_detail', args=['apple-iphone-17-pro']))
        self.assertEqual(p_res.status_code, 200)
        self.assertEqual(p_res.json()['product']['brand'], 'Apple')

        # Autocomplete suggestions + search history
        self.client.get(reverse('store:catalog'), {'q': 'iPhone'})
        sug_res = self.client.get(reverse('store:api_search_suggest'), {'q': 'iPhone'})
        self.assertEqual(sug_res.status_code, 200)
        self.assertTrue(len(sug_res.json()['products']) >= 1)

        # PIN Code validation
        ok_pin = self.client.get(reverse('store:api_check_pincode'), {'pin': '400001', 'save': '1'})
        self.assertEqual(ok_pin.status_code, 200)
        self.assertTrue(ok_pin.json()['ok'])

        bad_pin = self.client.get(reverse('store:api_check_pincode'), {'pin': '123'})
        self.assertEqual(bad_pin.status_code, 400)

    def test_wishlist_addresses_razorpay_cancel_return_and_pdf_invoice(self):
        user = User.objects.create_user(username='shopper1', email='shopper1@example.com', password='Password!123')
        self.client.force_login(user)

        product = Product.objects.get(slug='apple-watch-series-11')
        initial_stock = product.stock

        # Wishlist toggle & move to cart
        w_res = self.client.post(reverse('store:wishlist_toggle', args=[product.id]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(w_res.status_code, 200)
        self.assertTrue(w_res.json()['saved'])
        self.assertTrue(WishlistItem.objects.filter(user=user, product=product).exists())

        move_res = self.client.post(reverse('store:wishlist_move_to_cart', args=[product.id]))
        self.assertRedirects(move_res, reverse('store:wishlist'))
        self.assertFalse(WishlistItem.objects.filter(user=user, product=product).exists())

        # Save delivery address
        addr_res = self.client.post(
            reverse('store:addresses'),
            {
                'label': 'Home',
                'full_name': 'Amol V',
                'phone': '+91 98200 11111',
                'address_line': '10 Marine Drive',
                'city': 'Mumbai',
                'state': 'Maharashtra',
                'postal_code': '400020',
                'country': 'India',
                'is_default': True,
            },
        )
        self.assertRedirects(addr_res, reverse('store:addresses'))
        self.assertEqual(Address.objects.filter(user=user).count(), 1)

        # Razorpay test sandbox checkout
        chk_res = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Amol V',
                'email': 'shopper1@example.com',
                'phone': '+91 98200 11111',
                'address_line': '10 Marine Drive',
                'city': 'Mumbai',
                'postal_code': '400020',
                'country': 'India',
                'delivery_option': Order.DELIVERY_EXPRESS,
                'payment_method': Order.PAYMENT_RAZORPAY,
            },
        )
        order = Order.objects.get(user=user)
        self.assertRedirects(chk_res, reverse('store:razorpay_sandbox', args=[order.order_number]))

        auth_res = self.client.post(reverse('store:razorpay_sandbox', args=[order.order_number]), {'action': 'authorize'})
        self.assertRedirects(auth_res, reverse('store:order_success', args=[order.order_number]))
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PAY_PAID)
        self.assertTrue(order.razorpay_payment_id.startswith('pay_test_'))

        # Download PDF invoice
        pdf_res = self.client.get(reverse('store:order_invoice_pdf', args=[order.order_number]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res['Content-Type'], 'application/pdf')
        self.assertTrue(pdf_res.content.startswith(b'%PDF-1.4'))

        # Cancel pre-shipment order -> restores stock & marks refund initiated
        cancel_res = self.client.post(reverse('store:order_cancel', args=[order.order_number]))
        self.assertRedirects(cancel_res, reverse('store:order_detail', args=[order.order_number]))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.STATUS_CANCELLED)
        self.assertEqual(order.refund_status, Order.REFUND_INITIATED)
        product.refresh_from_db()
        self.assertEqual(product.stock, initial_stock)

    def test_admin_dashboard_access_and_coupon_creation(self):
        regular = User.objects.create_user(username='normuser', password='Password!123')
        self.client.force_login(regular)
        denied = self.client.get(reverse('store:admin_dashboard'))
        self.assertEqual(denied.status_code, 403)

        staff = User.objects.create_user(username='adminstaff', password='Password!123', is_staff=True)
        self.client.force_login(staff)
        dash_res = self.client.get(reverse('store:admin_dashboard'))
        self.assertEqual(dash_res.status_code, 200)
        self.assertContains(dash_res, 'Marketplace Admin Dashboard')

        c_res = self.client.post(
            reverse('store:admin_coupon_create'),
            {
                'code': 'MEGA500',
                'description': 'Flat ₹500 off',
                'discount_type': Coupon.TYPE_FLAT,
                'discount_value': '500.00',
                'min_order_amount': '2000.00',
                'is_active': True,
            },
        )
        self.assertRedirects(c_res, reverse('store:admin_dashboard'))
        self.assertTrue(Coupon.objects.filter(code='MEGA500').exists())
