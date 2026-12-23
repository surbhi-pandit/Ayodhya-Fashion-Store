import json

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from store.models import Address, Order, Product
from store.validators import (
    clean_address_type,
    normalize_indian_phone,
    normalize_indian_pincode,
)


class ManualAddressValidatorTests(TestCase):
    """Validate Indian mobile numbers, 6-digit PIN codes, and address types."""

    def test_phone_and_pincode_validation(self):
        self.assertEqual(normalize_indian_phone('9820012345'), '+91 98200 12345')
        self.assertEqual(normalize_indian_phone('+91 98200 12345'), '+91 98200 12345')
        self.assertEqual(normalize_indian_pincode('400001'), '400001')
        self.assertEqual(normalize_indian_pincode('560 038'), '560038')
        self.assertEqual(clean_address_type('work'), 'Work')

        for bad_phone in ('', '12345', '5820012345'):
            with self.assertRaises(ValidationError):
                normalize_indian_phone(bad_phone)

        for bad_pin in ('', '012345', '40001', '4000012', 'ABCDEF'):
            with self.assertRaises(ValidationError):
                normalize_indian_pincode(bad_pin)


class ManualAddressAndPincodeFlowTests(TestCase):
    """End-to-end manual address + PIN code creation, editing, deletion, and checkout tests."""

    @classmethod
    def setUpTestData(cls):
        call_command('seed_store')

    def setUp(self):
        self.alice = User.objects.create_user(username='alice', email='alice@example.com', password='Password!123')
        self.bob = User.objects.create_user(username='bob', email='bob@example.com', password='Password!123')
        self.product = Product.objects.get(slug='kuro-stoneware-carafe')

    def test_no_google_maps_markup_rendered(self):
        self.client.force_login(self.alice)
        self.client.post(reverse('store:cart_add', args=[self.product.id]), {'quantity': 1})

        for url in (reverse('store:home'), reverse('store:addresses'), reverse('store:checkout')):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            self.assertNotContains(res, 'maps.googleapis.com')
            self.assertNotContains(res, 'location_picker.js')
            self.assertNotContains(res, 'id="lp-backdrop"')

    def test_manual_address_add_edit_default_and_delete_via_views(self):
        self.client.force_login(self.alice)

        # Add first address manually with PIN code
        add_res = self.client.post(
            reverse('store:addresses'),
            {
                'label': 'Home',
                'full_name': 'Alice Sharma',
                'phone': '9820011223',
                'house_number': 'Flat 402, Sea Breeze',
                'street_address': 'Marine Drive',
                'landmark': 'Near Nariman Point',
                'area': 'South Mumbai',
                'city': 'Mumbai',
                'state': 'Maharashtra',
                'postal_code': '400021',
                'country': 'India',
                'is_default': False,
            },
        )
        self.assertRedirects(add_res, reverse('store:addresses'))
        addr1 = Address.objects.get(user=self.alice)
        self.assertTrue(addr1.is_default)  # Auto-default for first address
        self.assertEqual(addr1.postal_code, '400021')
        self.assertEqual(self.client.session['delivery_pincode'], '400021')

        # Invalid PIN code rejected cleanly
        bad_res = self.client.post(
            reverse('store:addresses'),
            {
                'label': 'Work',
                'full_name': 'Alice Sharma',
                'phone': '9820011223',
                'address_line': '10 MG Road',
                'city': 'Bengaluru',
                'state': 'Karnataka',
                'postal_code': '0012',
                'country': 'India',
            },
        )
        self.assertEqual(bad_res.status_code, 200)
        self.assertContains(bad_res, 'valid 6-digit Indian pincode')
        self.assertEqual(Address.objects.filter(user=self.alice).count(), 1)

        # Add second valid address
        self.client.post(
            reverse('store:addresses'),
            {
                'label': 'Work',
                'full_name': 'Alice Sharma',
                'phone': '9820011223',
                'address_line': 'Tower B, Bellandur',
                'city': 'Bengaluru',
                'state': 'Karnataka',
                'postal_code': '560103',
                'country': 'India',
            },
        )
        self.assertEqual(Address.objects.filter(user=self.alice).count(), 2)
        addr2 = Address.objects.get(user=self.alice, label='Work')

        # Edit second address & mark as default
        edit_res = self.client.post(
            reverse('store:address_edit', args=[addr2.id]),
            {
                'label': 'Work',
                'full_name': 'Alice S.',
                'phone': '9820011223',
                'house_number': 'Tower C',
                'street_address': 'Outer Ring Road',
                'area': 'Bellandur',
                'city': 'Bengaluru',
                'state': 'Karnataka',
                'postal_code': '560103',
                'country': 'India',
                'is_default': True,
            },
        )
        self.assertRedirects(edit_res, reverse('store:addresses'))
        addr1.refresh_from_db()
        addr2.refresh_from_db()
        self.assertFalse(addr1.is_default)
        self.assertTrue(addr2.is_default)
        self.assertEqual(addr2.full_name, 'Alice S.')

        # Delete default address -> promotes remaining address
        del_res = self.client.post(reverse('store:address_delete', args=[addr2.id]))
        self.assertRedirects(del_res, reverse('store:addresses'))
        addr1.refresh_from_db()
        self.assertTrue(addr1.is_default)

    def test_cross_user_address_protection_and_csrf(self):
        bob_addr = Address.objects.create(
            user=self.bob,
            label='Home',
            full_name='Bob Private',
            phone='+91 98200 99999',
            address_line='99 Secret Lane',
            city='Pune',
            state='Maharashtra',
            postal_code='411001',
            is_default=True,
        )
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(reverse('store:address_edit', args=[bob_addr.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('store:address_delete', args=[bob_addr.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('store:api_address_delete', args=[bob_addr.id])).status_code, 404)

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.alice)
        res = csrf_client.post(
            reverse('store:api_addresses'),
            data=json.dumps({'full_name': 'X'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 403)

    def test_checkout_saves_manual_address_and_validates_pincode(self):
        self.client.force_login(self.alice)
        self.client.post(reverse('store:cart_add', args=[self.product.id]), {'quantity': 1})

        # Invalid PIN rejected on checkout
        bad_chk = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Alice Sharma',
                'email': 'alice@example.com',
                'phone': '9820011223',
                'address_line': '14 Kala Ghoda',
                'city': 'Mumbai',
                'postal_code': '123',
                'country': 'India',
                'save_address': 'on',
                'payment_method': Order.PAYMENT_COD,
            },
        )
        self.assertEqual(bad_chk.status_code, 200)
        self.assertContains(bad_chk, 'valid 6-digit Indian pincode')

        # Valid manual address & PIN code saves address and creates order snapshot
        ok_chk = self.client.post(
            reverse('store:checkout'),
            {
                'full_name': 'Alice Sharma',
                'email': 'alice@example.com',
                'phone': '9820011223',
                'address_line': '14 Kala Ghoda',
                'city': 'Mumbai',
                'postal_code': '400001',
                'country': 'India',
                'save_address': 'on',
                'payment_method': Order.PAYMENT_COD,
            },
        )
        self.assertEqual(ok_chk.status_code, 302)
        saved_addr = Address.objects.get(user=self.alice)
        self.assertEqual(saved_addr.postal_code, '400001')
        order = Order.objects.get(user=self.alice)
        self.assertEqual(order.selected_address_id, saved_addr.id)
        self.assertEqual(order.postal_code, '400001')

        # Header manual PIN code popover endpoint works
        pin_res = self.client.post(reverse('store:set_location_pincode'), {'pincode': '110001'})
        self.assertEqual(pin_res.status_code, 302)
        self.assertEqual(self.client.session['delivery_pincode'], '110001')
