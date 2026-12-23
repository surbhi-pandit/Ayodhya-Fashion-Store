from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from store.models import Category, CustomerProfile, Order, OrderItem, Product, Seller


class RBACMarketplaceTests(TestCase):
    """Comprehensive tests for Admin, Seller, and Customer RBAC workflows and security."""

    def setUp(self):
        self.category = Category.objects.create(name='Electronics', slug='electronics')
        self.legacy_product = Product.objects.create(
            category=self.category,
            seller=None,
            name='Legacy Platform Speaker',
            slug='legacy-platform-speaker',
            sku='LEGACY-001',
            subtitle='Platform item',
            description='Existing item owned by platform/admin.',
            price=Decimal('2999.00'),
            stock=10,
            image_path='store/images/product-speaker.svg',
        )

        self.admin_user = User.objects.create_user(
            username='admin1',
            email='admin1@kova.in',
            password='Password!123',
            is_staff=True,
            is_superuser=True,
        )
        CustomerProfile.objects.create(user=self.admin_user, role=CustomerProfile.ROLE_ADMIN)

        self.customer_user = User.objects.create_user(
            username='cust1',
            email='cust1@kova.in',
            password='Password!123',
        )
        CustomerProfile.objects.create(user=self.customer_user, role=CustomerProfile.ROLE_CUSTOMER)

        self.seller_a_user = User.objects.create_user(
            username='sellera',
            email='sellera@kova.in',
            password='Password!123',
        )
        CustomerProfile.objects.create(user=self.seller_a_user, role=CustomerProfile.ROLE_SELLER)
        self.seller_a = Seller.objects.create(
            user=self.seller_a_user,
            full_name='Seller One',
            email='sellera@kova.in',
            phone='9800000001',
            store_name='Alpha Electronics',
            business_address='1 Alpha Road, Mumbai',
            approval_status=Seller.STATUS_APPROVED,
            is_active=True,
        )
        self.prod_a = Product.objects.create(
            category=self.category,
            seller=self.seller_a,
            name='Alpha Phone X',
            slug='alpha-phone-x',
            sku='ALP-001',
            subtitle='Alpha flagship',
            description='Sold by Alpha.',
            price=Decimal('25000.00'),
            stock=5,
            image_path='store/images/product-phone.jpg',
        )

        self.seller_b_user = User.objects.create_user(
            username='sellerb',
            email='sellerb@kova.in',
            password='Password!123',
        )
        CustomerProfile.objects.create(user=self.seller_b_user, role=CustomerProfile.ROLE_SELLER)
        self.seller_b = Seller.objects.create(
            user=self.seller_b_user,
            full_name='Seller Two',
            email='sellerb@kova.in',
            phone='9800000002',
            store_name='Beta Gadgets',
            business_address='2 Beta Road, Delhi',
            approval_status=Seller.STATUS_APPROVED,
            is_active=True,
        )
        self.prod_b = Product.objects.create(
            category=self.category,
            seller=self.seller_b,
            name='Beta Watch Z',
            slug='beta-watch-z',
            sku='BET-001',
            subtitle='Beta wearable',
            description='Sold by Beta.',
            price=Decimal('10000.00'),
            stock=8,
            image_path='store/images/product-smartwatch.svg',
        )

    # 1. Customer & Seller Registration (no public ADMIN escalation)
    def test_customer_registration_prevents_role_escalation(self):
        res = self.client.post(
            reverse('store:register'),
            {
                'username': 'newbuyer',
                'first_name': 'Neha',
                'last_name': 'Rao',
                'email': 'neha@example.com',
                'password1': 'StrongPass!2026',
                'password2': 'StrongPass!2026',
                'role': 'ADMIN',  # Attempted privilege escalation must be ignored
            },
        )
        self.assertRedirects(res, reverse('store:home'))
        user = User.objects.get(username='newbuyer')
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.profile.role, CustomerProfile.ROLE_CUSTOMER)

    def test_seller_registration_creates_pending_seller(self):
        res = self.client.post(
            reverse('store:seller_register'),
            {
                'username': 'newvendor',
                'full_name': 'Kiran Mehta',
                'email': 'kiran@vendor.in',
                'phone': '9820099999',
                'store_name': 'Kiran Tech Store',
                'store_description': 'Laptops and audio gear',
                'business_address': '42 MG Road, Pune',
                'gst_number': '27AABCU9603R1ZM',
                'pan_number': 'ABCDE1234F',
                'password1': 'StrongPass!2026',
                'password2': 'StrongPass!2026',
            },
        )
        self.assertRedirects(res, reverse('store:seller_dashboard'))
        user = User.objects.get(username='newvendor')
        self.assertFalse(user.is_staff)
        self.assertEqual(user.profile.role, CustomerProfile.ROLE_SELLER)
        seller = Seller.objects.get(user=user)
        self.assertEqual(seller.approval_status, Seller.STATUS_PENDING)

        # Pending seller cannot add products
        add_res = self.client.get(reverse('store:seller_product_add'))
        self.assertEqual(add_res.status_code, 403)
        post_res = self.client.post(reverse('store:seller_product_add'), {'name': 'Sneaky Item'})
        self.assertEqual(post_res.status_code, 403)

    # 2. Admin Approval, Rejection & Suspension Workflow
    def test_admin_seller_approve_reject_suspend_workflow(self):
        pending_user = User.objects.create_user(username='pend1', email='pend1@kova.in', password='Password!123')
        CustomerProfile.objects.create(user=pending_user, role=CustomerProfile.ROLE_SELLER)
        pending_seller = Seller.objects.create(
            user=pending_user,
            full_name='Pending Owner',
            email='pend1@kova.in',
            phone='9811111111',
            store_name='Pending Store',
            business_address='Delhi',
            approval_status=Seller.STATUS_PENDING,
        )

        # Approve
        self.client.force_login(self.admin_user)
        self.client.post(
            reverse('store:admin_seller_action', args=[pending_seller.id]),
            {'action': 'approve', 'admin_notes': 'Welcome aboard!'},
        )
        pending_seller.refresh_from_db()
        self.assertEqual(pending_seller.approval_status, Seller.STATUS_APPROVED)
        self.assertTrue(pending_seller.is_approved)
        self.assertEqual(len(mail.outbox), 1)

        # Reject
        self.client.post(reverse('store:admin_seller_action', args=[pending_seller.id]), {'action': 'reject'})
        pending_seller.refresh_from_db()
        self.assertEqual(pending_seller.approval_status, Seller.STATUS_REJECTED)
        self.assertFalse(pending_seller.is_approved)

        # Seller A cannot approve pending_seller (403)
        self.client.force_login(self.seller_a_user)
        denied = self.client.post(
            reverse('store:admin_seller_action', args=[pending_seller.id]),
            {'action': 'approve'},
        )
        self.assertEqual(denied.status_code, 403)

    # 3. Login Redirection by Role
    def test_login_redirection_by_role(self):
        for username, expected_route in [
            ('admin1', reverse('store:admin_dashboard_rbac')),
            ('sellera', reverse('store:seller_dashboard')),
            ('cust1', reverse('store:customer_dashboard')),
        ]:
            self.client.logout()
            res = self.client.post(reverse('store:login'), {'username': username, 'password': 'Password!123'})
            self.assertRedirects(res, expected_route)

    # 4. Dashboard Permissions (HTTP 403)
    def test_dashboard_role_isolation_returns_403(self):
        # Customer cannot access Admin or Seller dashboards
        self.client.force_login(self.customer_user)
        self.assertEqual(self.client.get(reverse('store:customer_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('store:admin_dashboard_rbac')).status_code, 403)
        self.assertEqual(self.client.get(reverse('store:admin_sellers_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('store:seller_dashboard')).status_code, 403)

        # Seller cannot access Admin or Customer dashboards
        self.client.force_login(self.seller_a_user)
        self.assertEqual(self.client.get(reverse('store:seller_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('store:admin_dashboard_rbac')).status_code, 403)
        self.assertEqual(self.client.get(reverse('store:customer_dashboard')).status_code, 403)

        # Admin can access Admin dashboard & Seller management, not Customer dashboard
        self.client.force_login(self.admin_user)
        self.assertEqual(self.client.get(reverse('store:admin_dashboard_rbac')).status_code, 200)
        self.assertEqual(self.client.get(reverse('store:admin_sellers_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('store:customer_dashboard')).status_code, 403)

    # 5. Product Ownership & IDOR Prevention
    def test_seller_product_creation_and_ownership_protection(self):
        self.client.force_login(self.seller_a_user)

        # Seller A creates product; even forged seller ID is ignored
        res = self.client.post(
            reverse('store:seller_product_add'),
            {
                'category': self.category.id,
                'seller': self.seller_b.id,
                'name': 'Alpha Earbuds Pro',
                'sku': 'ALP-002',
                'subtitle': 'Wireless earbuds',
                'description': 'Owned strictly by Alpha.',
                'warranty_info': '1 Year',
                'return_policy': '7 Days',
                'price': '3999.00',
                'stock': '15',
                'is_active': 'on',
            },
        )
        self.assertRedirects(res, reverse('store:seller_products'))
        created = Product.objects.get(sku='ALP-002')
        self.assertEqual(created.seller_id, self.seller_a.id)

        # Seller A CANNOT edit or delete Seller B's or legacy platform products
        self.assertEqual(self.client.get(reverse('store:seller_product_edit', args=[self.prod_b.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('store:seller_product_delete', args=[self.prod_b.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('store:seller_product_delete', args=[self.legacy_product.id])).status_code, 403)
        self.assertTrue(Product.objects.filter(id=self.prod_b.id).exists())
        self.assertTrue(Product.objects.filter(id=self.legacy_product.id).exists())

    # 6. Multi-Seller Order Visibility & Permitted Transitions
    def test_seller_order_isolation_and_status_transition_guards(self):
        order = Order.objects.create(
            user=self.customer_user,
            full_name='Customer One',
            email='cust1@kova.in',
            phone='9800012345',
            address_line='10 Market St',
            city='Mumbai',
            postal_code='400001',
            status=Order.STATUS_CONFIRMED,
            subtotal=Decimal('35000.00'),
            total=Decimal('35000.00'),
        )
        OrderItem.objects.create(
            order=order,
            product=self.prod_a,
            product_name=self.prod_a.name,
            unit_price=self.prod_a.price,
            quantity=1,
        )
        OrderItem.objects.create(
            order=order,
            product=self.prod_b,
            product_name=self.prod_b.name,
            unit_price=self.prod_b.price,
            quantity=1,
        )

        # Seller A sees ONLY Alpha Phone X, NOT Beta Watch Z
        self.client.force_login(self.seller_a_user)
        ord_res = self.client.get(reverse('store:seller_orders'))
        self.assertEqual(ord_res.status_code, 200)
        self.assertContains(ord_res, 'Alpha Phone X')
        self.assertNotContains(ord_res, 'Beta Watch Z')

        # Seller A CANNOT mark order delivered directly (403)
        bad_status = self.client.post(
            reverse('store:seller_order_update_status', args=[order.order_number]),
            {'status': Order.STATUS_DELIVERED},
        )
        self.assertEqual(bad_status.status_code, 403)

        # Seller A CAN advance confirmed -> shipped
        ok_status = self.client.post(
            reverse('store:seller_order_update_status', args=[order.order_number]),
            {'status': Order.STATUS_SHIPPED},
        )
        self.assertRedirects(ok_status, reverse('store:seller_orders'))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.STATUS_SHIPPED)

        # Seller A CANNOT read full cross-seller order via API (403)
        api_res = self.client.get(reverse('store:api_order_status', args=[order.order_number]))
        self.assertEqual(api_res.status_code, 403)

    # 7. Suspended Seller Hides Products & Blocks Actions; Legacy Products Stay Visible
    def test_suspended_seller_restrictions_and_legacy_visibility(self):
        self.seller_a.approval_status = Seller.STATUS_SUSPENDED
        self.seller_a.is_active = False
        self.seller_a.save()

        # Storefront hides suspended seller product but keeps legacy product visible
        cat_res = self.client.get(reverse('store:catalog'))
        self.assertContains(cat_res, 'Legacy Platform Speaker')
        self.assertNotContains(cat_res, 'Alpha Phone X')

        # Direct product detail returns 404 for suspended seller product
        self.assertEqual(self.client.get(self.prod_a.get_absolute_url()).status_code, 404)

        # Suspended seller blocked from adding/editing products (403)
        self.client.force_login(self.seller_a_user)
        self.assertEqual(self.client.get(reverse('store:seller_product_add')).status_code, 403)
        self.assertEqual(self.client.post(reverse('store:seller_product_edit', args=[self.prod_a.id]), {}).status_code, 403)
