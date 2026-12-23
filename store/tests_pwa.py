import io
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from PIL import Image


class PWATests(TestCase):
    """Verify web manifest, branded icons, service worker, offline page, and security exclusions."""

    @classmethod
    def setUpTestData(cls):
        call_command('seed_store')

    def test_manifest_endpoint_and_icon_dimensions(self):
        res = self.client.get('/manifest.json')
        self.assertEqual(res.status_code, 200)
        self.assertIn('application/manifest+json', res['Content-Type'])

        data = json.loads(res.content.decode('utf-8'))
        self.assertEqual(data['name'], 'Ayodhya Fashion Store')
        self.assertEqual(data['short_name'], 'Ayodhya Fashion Store')
        self.assertEqual(data['start_url'], '/')
        self.assertEqual(data['scope'], '/')
        self.assertEqual(data['display'], 'standalone')
        self.assertEqual(data['orientation'], 'portrait')
        self.assertEqual(data['theme_color'], '#c26d4a')
        self.assertEqual(data['background_color'], '#fbf9f6')

        purposes = set()
        expected_sizes = {(192, 192), (512, 512)}
        seen_sizes = set()
        for icon in data['icons']:
            purposes.add(icon.get('purpose'))
            icon_rel = icon['src'].lstrip('/')
            icon_path = Path(settings.BASE_DIR) / icon_rel
            self.assertTrue(icon_path.is_file(), f"Missing manifest icon: {icon_path}")
            with Image.open(icon_path) as im:
                seen_sizes.add(im.size)
                self.assertEqual(im.format, 'PNG')
                w, h = map(int, icon['sizes'].split('x'))
                self.assertEqual(im.size, (w, h))

        self.assertTrue(expected_sizes.issubset(seen_sizes))
        self.assertIn('maskable', purposes)
        self.assertIn('any', purposes)

        # Apple touch icon & favicon exist and are valid PNGs
        apple_path = Path(settings.BASE_DIR) / 'static' / 'pwa' / 'icons' / 'apple-touch-icon.png'
        with Image.open(apple_path) as im:
            self.assertEqual(im.size, (180, 180))
            self.assertEqual(im.format, 'PNG')

    def test_service_worker_headers_and_private_route_exclusions(self):
        res = self.client.get('/sw.js')
        self.assertEqual(res.status_code, 200)
        self.assertIn('javascript', res['Content-Type'])
        self.assertEqual(res['Service-Worker-Allowed'], '/')
        self.assertIn('no-cache', res['Cache-Control'])

        sw_source = res.content.decode('utf-8')
        self.assertIn("CACHE_VERSION", sw_source)
        self.assertIn("OFFLINE_URL = '/static/pwa/offline.html'", sw_source)
        for sensitive_prefix in ('/account/', '/checkout', '/payment/', '/cart', '/wishlist', '/orders', '/api/', '/admin'):
            self.assertIn(sensitive_prefix, sw_source)
        self.assertIn("request.method !== 'GET'", sw_source)
        self.assertIn("SKIP_WAITING", sw_source)

    def test_offline_page_and_favicon(self):
        offline_res = self.client.get('/offline/')
        self.assertEqual(offline_res.status_code, 200)
        self.assertContains(offline_res, 'You are currently offline')
        self.assertContains(offline_res, 'Retry Connection')
        self.assertContains(offline_res, 'AYODHYA')

        fav_res = self.client.get('/favicon.ico')
        self.assertEqual(fav_res.status_code, 200)
        self.assertEqual(fav_res['Content-Type'], 'image/png')
        with Image.open(io.BytesIO(fav_res.content)) as im:
            self.assertEqual(im.size, (32, 32))

    def test_base_home_and_profile_include_pwa_meta_and_install_ui(self):
        home_res = self.client.get(reverse('store:home'))
        self.assertEqual(home_res.status_code, 200)
        self.assertContains(home_res, '<link rel="manifest" href="/manifest.json">')
        self.assertContains(home_res, '<meta name="theme-color" content="#c26d4a">')
        self.assertContains(home_res, 'apple-touch-icon.png')
        self.assertContains(home_res, 'static/pwa/pwa.js')
        self.assertContains(home_res, 'data-pwa-install-btn')
        self.assertContains(home_res, 'id="pwa-install-fab-btn"')
        self.assertContains(home_res, 'Install Ayodhya Fashion App')
        self.assertContains(home_res, 'Ayodhya Fashion Logo')
        self.assertContains(home_res, 'id="pwa-help-backdrop"')
        self.assertContains(home_res, 'id="pwa-update-bar"')

        user = User.objects.create_user(username='pwafan', email='pwafan@example.com', password='Password!123')
        self.client.force_login(user)
        prof_res = self.client.get(reverse('store:profile'))
        self.assertEqual(prof_res.status_code, 200)
        self.assertContains(prof_res, 'data-pwa-install-btn')
        self.assertContains(prof_res, 'data-pwa-installed-badge')
