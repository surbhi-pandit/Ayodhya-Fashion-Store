from io import BytesIO
from pathlib import Path
import json
import shutil
import tempfile
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image, ImageDraw

from store.image_automation import (
    ConfigurationError,
    ImageProcessingError,
    ImageSearchCandidate,
    ProductImageAutomationService,
    RateLimitError,
    SerpApiImageProvider,
    build_product_query,
    compute_dhash,
    evaluate_candidate,
    generate_reports,
    hamming_distance,
    is_duplicate_hash,
    safe_cleanup_file,
    safe_filename,
)
from store.image_automation.processor import (
    get_product_media_dir,
    process_and_save_image,
    validate_and_open_image,
)
from store.image_automation.service import remove_invalid_gallery_images
from store.models import Brand, Category, ImageAutomationLog, Product, ProductImage


def _make_image_bytes(size=(800, 800), color=(40, 90, 160), pattern=0, fmt='PNG') -> bytes:
    """Create a distinct synthetic test image with deterministic geometric variation."""
    img = Image.new('RGB', size, color=color)
    draw = ImageDraw.Draw(img)
    w, h = size
    if pattern == 0:
        draw.rectangle([w // 6, h // 6, 5 * w // 6, 5 * h // 6], fill=(230, 230, 230), outline=(20, 20, 20), width=8)
    elif pattern == 1:
        draw.ellipse([w // 8, h // 8, 7 * w // 8, 7 * h // 8], fill=(240, 200, 120), outline=(10, 10, 10), width=8)
    elif pattern == 2:
        draw.polygon([(w // 2, h // 8), (7 * w // 8, 7 * h // 8), (w // 8, 7 * h // 8)], fill=(120, 220, 160))
    elif pattern == 3:
        for i in range(0, w, 90):
            draw.rectangle([i, 0, i + 45, h], fill=(255 - (i % 200), 60, 120))
    else:
        for i in range(0, h, 80):
            draw.rectangle([0, i, w, i + 40], fill=(30, 180, 220 - (i % 150)))
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


class FakeSearchProvider:
    """Deterministic fake image search provider for zero-credit automated tests."""

    name = 'fake_serpapi'

    def __init__(self, candidates_by_query=None, configured=True, raise_exc=None):
        self.candidates = candidates_by_query or []
        self.configured = configured
        self.raise_exc = raise_exc
        self.queries_called = []

    def is_configured(self):
        return self.configured

    def search(self, query, num_results=20):
        self.queries_called.append(query)
        if self.raise_exc:
            raise self.raise_exc
        return list(self.candidates)


class ImageAutomationTests(TestCase):
    """Comprehensive unit & integration tests for Kova Store Product Image Automation Manager."""

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix='kova_img_test_'))
        self.media_dir = self.tmpdir / 'media'
        self.reports_dir = self.tmpdir / 'reports'
        self.logs_dir = self.tmpdir / 'logs'
        self.media_dir.mkdir(parents=True)
        self.reports_dir.mkdir(parents=True)
        self.logs_dir.mkdir(parents=True)

        self.override = override_settings(
            MEDIA_ROOT=self.media_dir,
            MEDIA_URL='/media/',
            IMAGE_REPORTS_DIR=self.reports_dir,
            IMAGE_LOG_PATH=self.logs_dir / 'image_automation.log',
            IMAGE_CONFIDENCE_THRESHOLD=0.82,
            IMAGE_MIN_WIDTH=400,
            IMAGE_MIN_HEIGHT=400,
            SERPAPI_API_KEY='test-key-not-real',
        )
        self.override.enable()

        self.cat_mobiles = Category.objects.create(name='Mobiles & Accessories', slug='mobiles-accessories')
        self.cat_laptops = Category.objects.create(name='Laptops & Computers', slug='laptops-computers')
        self.brand_samsung = Brand.objects.create(name='Samsung', slug='samsung')
        self.brand_studio = Brand.objects.create(name='Ayodhya Studio', slug='ayodhya-studio')

        self.samsung = Product.objects.create(
            category=self.cat_mobiles,
            brand=self.brand_samsung,
            sub_category='Phones',
            name='Samsung Galaxy S24 Ultra 256GB Titanium Gray',
            slug='samsung-galaxy-s24-ultra-256gb',
            sku='AF-MOB-901',
            subtitle='Flagship 5G smartphone',
            description='Preserved product description.',
            specifications={'Storage': '256GB', 'Color': 'Titanium Gray'},
            price=119999,
            stock=12,
            image_path='store/images/product-phone.jpg',
        )
        ProductImage.objects.create(
            product=self.samsung,
            image_path='store/images/product-phone.jpg',
            alt_text='Legacy placeholder',
        )

        self.private_label = Product.objects.create(
            category=self.cat_laptops,
            brand=self.brand_studio,
            sub_category='Laptops',
            name='Minimalist Aluminum Laptop Stand',
            slug='minimalist-laptop-stand',
            sku='AF-LAP-902',
            subtitle='Ergonomic stand',
            description='Private label test item.',
            price=1499,
            stock=20,
            image_path='store/images/product-laptop.jpg',
        )

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # 1. Query Generation
    def test_query_builder_branded_and_private_label(self):
        profile = build_product_query(self.samsung)
        self.assertIn('Samsung Galaxy S24 Ultra', profile.primary_query)
        self.assertIn('official product images', profile.primary_query)
        self.assertIn('titanium gray', profile.color_tokens)
        self.assertIn('256gb', profile.variant_tokens)
        self.assertIn('s24', profile.model_tokens)
        self.assertFalse(profile.is_private_label)

        priv_profile = build_product_query(self.private_label)
        self.assertTrue(priv_profile.is_private_label)
        self.assertNotIn('Ayodhya Studio', priv_profile.primary_query)
        self.assertIn('Minimalist Aluminum Laptop Stand', priv_profile.primary_query)

    # 2. Image Search Provider (Mocked — zero paid credits)
    def test_serpapi_missing_key_raises_configuration_error(self):
        provider = SerpApiImageProvider(api_key='')
        self.assertFalse(provider.is_configured())
        with self.assertRaises(ConfigurationError):
            provider.search('Samsung Galaxy S24 Ultra')

    @patch('store.image_automation.providers.requests.get')
    def test_serpapi_parses_results_and_handles_rate_limit(self, mock_get):
        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.json.return_value = {
            'images_results': [
                {
                    'original': 'https://images.samsung.com/s24-ultra-titanium-gray.jpg',
                    'title': 'Samsung Galaxy S24 Ultra 256GB Titanium Gray Official',
                    'link': 'https://www.samsung.com/in/smartphones/galaxy-s24-ultra/',
                    'original_width': 1200,
                    'original_height': 1200,
                    'position': 1,
                }
            ]
        }
        mock_get.return_value = ok_resp
        provider = SerpApiImageProvider(api_key='fake-key')
        results = provider.search('Samsung Galaxy S24 Ultra', num_results=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].source_domain, 'samsung.com')
        self.assertEqual(results[0].width, 1200)

        rate_resp = MagicMock()
        rate_resp.status_code = 429
        mock_get.return_value = rate_resp
        provider_fast = SerpApiImageProvider(api_key='fake-key', max_retries=1)
        with self.assertRaises(RateLimitError):
            provider_fast.search('Samsung Galaxy S24 Ultra')

    # 3. Matching & Confidence Calculation
    def test_matching_accepts_official_and_rejects_stock_or_wrong_model(self):
        profile = build_product_query(self.samsung)

        official = ImageSearchCandidate(
            url='https://images.samsung.com/is/image/samsung/s24-ultra-titanium-gray-256gb.jpg',
            title='Samsung Galaxy S24 Ultra 5G 256GB Titanium Gray Official Smartphone',
            source_url='https://www.samsung.com/in/smartphones/galaxy-s24-ultra/',
            width=1200,
            height=1200,
        )
        ev_ok = evaluate_candidate(official, profile, threshold=0.82)
        self.assertTrue(ev_ok.accepted)
        self.assertTrue(ev_ok.is_verified)
        self.assertGreaterEqual(ev_ok.confidence, 0.90)

        stock = ImageSearchCandidate(
            url='https://image.shutterstock.com/samsung-s24-ultra.jpg',
            title='Samsung Galaxy S24 Ultra 256GB Titanium Gray',
            source_url='https://www.shutterstock.com/image/123',
            width=1200,
            height=1200,
        )
        ev_stock = evaluate_candidate(stock, profile, threshold=0.82)
        self.assertFalse(ev_stock.accepted)
        self.assertFalse(ev_stock.is_verified)

        wrong_model = ImageSearchCandidate(
            url='https://www.samsung.com/galaxy-s21-phone.jpg',
            title='Samsung Galaxy S21 128GB Black Smartphone',
            source_url='https://www.samsung.com/in/galaxy-s21/',
            width=1200,
            height=1200,
        )
        ev_wrong = evaluate_candidate(wrong_model, profile, threshold=0.82)
        self.assertFalse(ev_wrong.accepted)
        self.assertFalse(ev_wrong.is_verified)

    # 4. Download Validation, Optimization & Duplicate Detection
    def test_validation_webp_conversion_and_dhash_duplicate_detection(self):
        with self.assertRaises(ImageProcessingError):
            validate_and_open_image(b'not-a-real-image')

        small = _make_image_bytes(size=(150, 150))
        with self.assertRaises(ImageProcessingError):
            validate_and_open_image(small)

        raw_a = _make_image_bytes(size=(1600, 1600), pattern=0)
        raw_b = _make_image_bytes(size=(900, 900), pattern=1)
        img_a, fmt_a = validate_and_open_image(raw_a)
        img_b, _ = validate_and_open_image(raw_b)
        self.assertEqual(fmt_a, 'PNG')

        hash_a = compute_dhash(img_a)
        hash_a_copy = compute_dhash(img_a.resize((800, 800)))
        hash_b = compute_dhash(img_b)
        self.assertTrue(is_duplicate_hash(hash_a_copy, {hash_a}))
        self.assertGreater(hamming_distance(hash_a, hash_b), 6)

        rel_dir = get_product_media_dir(self.samsung)
        self.assertEqual(rel_dir.as_posix(), 'products/mobiles/af-mob-901')
        saved = process_and_save_image(img_a, rel_dir, 'main', source_url='https://example.com/a.png', make_thumbnail=True)
        self.assertTrue((self.media_dir / saved.media_path).is_file())
        self.assertTrue((self.media_dir / saved.thumbnail_path).is_file())
        self.assertLessEqual(saved.width, 1400)
        self.assertTrue(saved.media_path.endswith('.webp'))

        # Safe cleanup blocks path traversal outside MEDIA_ROOT/products
        self.assertFalse(safe_cleanup_file('../../db.sqlite3'))
        self.assertTrue(safe_cleanup_file(saved.media_path))
        self.assertFalse((self.media_dir / saved.media_path).exists())
        self.assertEqual(safe_filename('AF_MOB 101!'), 'af-mob-101')

    # 5. End-to-End Service, Gallery Creation, Idempotency & DB Preservation
    @patch('store.image_automation.service.download_and_process_image')
    def test_service_creates_gallery_preserves_product_data_and_is_idempotent(self, mock_dl):
        orig_id = self.samsung.id
        orig_price = self.samsung.price
        orig_stock = self.samsung.stock
        orig_desc = self.samsung.description

        candidates = [
            ImageSearchCandidate(
                url=f'https://images.samsung.com/s24-ultra-titanium-gray-256gb-view-{i}.jpg',
                title=f'Samsung Galaxy S24 Ultra 5G 256GB Titanium Gray Official View {i}',
                source_url='https://www.samsung.com/in/smartphones/galaxy-s24-ultra/',
                width=1200,
                height=1200,
            )
            for i in range(1, 5)
        ]

        def fake_download(url, rel_dir, stem, existing_hashes=None, make_thumbnail=False, timeout=None):
            idx = int(url.rsplit('-', 1)[-1].split('.')[0])
            raw = _make_image_bytes(size=(900, 900), pattern=idx - 1)
            img, _ = validate_and_open_image(raw)
            return process_and_save_image(img, rel_dir, stem, source_url=url, make_thumbnail=make_thumbnail)

        mock_dl.side_effect = fake_download
        provider = FakeSearchProvider(candidates_by_query=candidates)
        service = ProductImageAutomationService(provider=provider, confidence_threshold=0.82)

        result = service.process_product(self.samsung, images_per_product=4)
        self.assertEqual(result.status, 'processed')
        self.assertEqual(result.images_downloaded, 4)

        self.samsung.refresh_from_db()
        self.assertEqual(self.samsung.id, orig_id)
        self.assertEqual(self.samsung.price, orig_price)
        self.assertEqual(self.samsung.stock, orig_stock)
        self.assertEqual(self.samsung.description, orig_desc)
        self.assertTrue(self.samsung.image_verified)
        self.assertEqual(self.samsung.image_status, Product.IMAGE_STATUS_PROCESSED)
        self.assertEqual(self.samsung.images.filter(is_automated=True).count(), 4)
        self.assertTrue(self.samsung.main_image_url.startswith('/media/products/mobiles/af-mob-901/main.webp'))

        # Rerun is idempotent and skips already-verified product
        rerun = service.process_product(self.samsung, images_per_product=4, force=False)
        self.assertEqual(rerun.status, 'skipped')
        self.assertEqual(self.samsung.images.count(), 4)

        # Report generation
        csv_path, json_path, summary = generate_reports([result], output_dir=self.reports_dir)
        self.assertTrue(csv_path.is_file())
        self.assertTrue(json_path.is_file())
        payload = json.loads(json_path.read_text(encoding='utf-8'))
        self.assertEqual(payload['summary']['successfully_processed'], 1)
        self.assertEqual(summary['images_downloaded'], 4)

    # 6. Failure Recovery & Verified Image Protection
    @patch('store.image_automation.service.download_and_process_image')
    def test_failure_retains_existing_verified_image_and_blocks_downgrade(self, mock_dl):
        self.samsung.main_image_file = 'products/mobiles/af-mob-901/main.webp'
        self.samsung.image_verified = True
        self.samsung.image_confidence = 0.96
        self.samsung.image_status = Product.IMAGE_STATUS_PROCESSED
        self.samsung.save()

        weak_candidate = ImageSearchCandidate(
            url='https://www.amazon.in/s24-ultra-phone.jpg',
            title='Samsung Galaxy S24 Ultra phone',
            source_url='https://www.amazon.in/dp/B000',
            width=800,
            height=800,
        )
        service = ProductImageAutomationService(
            provider=FakeSearchProvider(candidates_by_query=[weak_candidate]),
            confidence_threshold=0.70,
        )
        res = service.process_product(self.samsung, force=True)
        self.assertEqual(res.status, 'skipped')
        self.samsung.refresh_from_db()
        self.assertEqual(self.samsung.image_confidence, 0.96)
        self.assertEqual(self.samsung.main_image_file, 'products/mobiles/af-mob-901/main.webp')
        mock_dl.assert_not_called()

    # 7. Management Command Arguments & Missing API Key Error
    def test_management_command_missing_api_key_and_dry_run(self):
        with override_settings(SERPAPI_API_KEY=''):
            with self.assertRaises(CommandError):
                call_command('automate_product_images', '--all', '--dry-run')

        with self.assertRaises(CommandError):
            call_command('automate_product_images', '--all', '--images-per-product', '2')

        candidates = [
            ImageSearchCandidate(
                url='https://images.samsung.com/s24-ultra-titanium-gray-256gb.jpg',
                title='Samsung Galaxy S24 Ultra 5G 256GB Titanium Gray Official',
                source_url='https://www.samsung.com/in/smartphones/galaxy-s24-ultra/',
                width=1200,
                height=1200,
            )
        ]
        fake_provider = FakeSearchProvider(candidates_by_query=candidates)
        with patch('store.management.commands.automate_product_images.get_image_search_provider', return_value=fake_provider):
            call_command(
                'automate_product_images',
                '--product-id',
                str(self.samsung.id),
                '--dry-run',
                '--images-per-product',
                '3',
                '--threshold',
                '0.82',
            )
        self.samsung.refresh_from_db()
        self.assertEqual(self.samsung.main_image_file, '')  # dry-run never modifies product media
        self.assertTrue(ImageAutomationLog.objects.filter(product=self.samsung, is_dry_run=True).exists())
        self.assertTrue((self.reports_dir / 'product_image_automation_report.json').is_file())

