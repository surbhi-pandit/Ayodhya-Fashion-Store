"""Django management command for automated Kova Store product image discovery & management."""

import logging
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from store.image_automation import (
    ConfigurationError,
    ProductImageAutomationService,
    RateLimitError,
    generate_reports,
    get_image_search_provider,
)
from store.image_automation.config import CATEGORY_FOLDER_ALIASES
from store.models import Product


def _configure_file_logger() -> logging.Logger:
    log_path = Path(getattr(settings, 'IMAGE_LOG_PATH', Path(settings.BASE_DIR) / 'logs' / 'image_automation.log'))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd_logger = logging.getLogger('store.image_automation')
    cmd_logger.setLevel(logging.INFO)
    if not any(isinstance(h, logging.FileHandler) and Path(h.baseFilename) == log_path.resolve() for h in cmd_logger.handlers):
        handler = logging.FileHandler(log_path, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s'))
        cmd_logger.addHandler(handler)
    return cmd_logger


class Command(BaseCommand):
    help = 'Automatically discover, validate, optimize, and assign accurate 3-5 images per product.'

    def add_arguments(self, parser):
        parser.add_argument('--all', action='store_true', help='Process all products in the catalog.')
        parser.add_argument('--product-id', type=int, help='Process a single product by database ID.')
        parser.add_argument('--category', type=str, help='Process products belonging to a category slug or folder alias.')
        parser.add_argument('--missing-only', action='store_true', help='Process only products without verified automated images.')
        parser.add_argument('--force', action='store_true', help='Replace existing images only if new match confidence is >= existing verified confidence.')
        parser.add_argument('--dry-run', action='store_true', help='Discover and evaluate images without downloading or modifying the database.')
        parser.add_argument('--limit', type=int, help='Maximum number of products to process.')
        parser.add_argument(
            '--images-per-product',
            type=int,
            default=int(getattr(settings, 'MAX_IMAGES_PER_PRODUCT', 5)),
            help='Number of unique images per product (3 to 5; default: 5).',
        )
        parser.add_argument(
            '--threshold',
            type=float,
            default=None,
            help='Override IMAGE_CONFIDENCE_THRESHOLD (0.0 - 1.0).',
        )

    def handle(self, *args, **options):
        cmd_logger = _configure_file_logger()

        images_per_product = options['images_per_product']
        if not (3 <= images_per_product <= 5):
            raise CommandError('--images-per-product must be between 3 and 5.')

        threshold = options['threshold']
        if threshold is not None and not (0.0 <= threshold <= 1.0):
            raise CommandError('--threshold must be between 0.0 and 1.0.')

        # Validate provider & API credentials upfront — never silently fall back to generic images.
        try:
            provider = get_image_search_provider()
            service = ProductImageAutomationService(provider=provider, confidence_threshold=threshold)
            service.ensure_configured()
        except ConfigurationError as exc:
            cmd_logger.error('Configuration error: %s', exc)
            raise CommandError(str(exc)) from exc

        qs = self._build_queryset(options)
        total_selected = qs.count()
        if total_selected == 0:
            self.stdout.write(self.style.WARNING('No products matched the specified filters.'))
            return

        mode_label = 'DRY-RUN' if options['dry_run'] else ('FORCE-REFRESH' if options['force'] else 'LIVE')
        self.stdout.write(
            self.style.NOTICE(
                f'Kova Product Image Automation Manager [{mode_label}] | '
                f'Provider: {provider.name} | Threshold: {service.confidence_threshold:.2f} | '
                f'Target images/product: {images_per_product} | Products: {total_selected}'
            )
        )
        cmd_logger.info(
            'Starting run mode=%s provider=%s threshold=%.2f images=%d count=%d',
            mode_label,
            provider.name,
            service.confidence_threshold,
            images_per_product,
            total_selected,
        )

        results = []
        stopped_due_to_limit = False

        for idx, product in enumerate(qs.iterator(chunk_size=20), start=1):
            self.stdout.write(f'\n[{idx}/{total_selected}] #{product.id} {product.sku} — {product.name}')
            try:
                res = service.process_product(
                    product,
                    images_per_product=images_per_product,
                    dry_run=options['dry_run'],
                    force=options['force'],
                )
            except RateLimitError as exc:
                self.stderr.write(self.style.ERROR(f'Rate limit / quota hit: {exc}. Stopping safely and saving partial report.'))
                cmd_logger.error('Rate limit hit at product %s: %s', product.id, exc)
                stopped_due_to_limit = True
                break
            except ConfigurationError as exc:
                cmd_logger.error('Configuration error at product %s: %s', product.id, exc)
                raise CommandError(str(exc)) from exc

            results.append(res)
            conf_str = f'{res.avg_confidence:.2f}' if res.avg_confidence is not None else 'n/a'
            summary_line = (
                f'  Status: {res.status.upper()} | Query: "{res.search_query}" | '
                f'Candidates: {res.candidates_found} (accepted={res.candidates_accepted}, rejected={res.candidates_rejected}) | '
                f'Downloaded: {res.images_downloaded} | Avg Confidence: {conf_str}'
            )
            if res.status in {'processed', 'dry_run'}:
                self.stdout.write(self.style.SUCCESS(summary_line))
            elif res.status in {'partial', 'skipped'}:
                self.stdout.write(self.style.WARNING(summary_line))
            else:
                self.stdout.write(self.style.ERROR(summary_line))

            if res.failure_reason:
                self.stdout.write(f'  Note: {res.failure_reason}')
            for rej in res.rejection_notes[:3]:
                self.stdout.write(f'  Rejected candidate: {rej}')

            cmd_logger.info(
                'product=%s sku=%s status=%s candidates=%d accepted=%d rejected=%d downloaded=%d conf=%s reason=%s',
                product.id,
                product.sku,
                res.status,
                res.candidates_found,
                res.candidates_accepted,
                res.candidates_rejected,
                res.images_downloaded,
                conf_str,
                res.failure_reason,
            )

        csv_path, json_path, summary = generate_reports(results)

        self.stdout.write('\n' + '=' * 64)
        self.stdout.write(f"Total products: {summary['total_products']}")
        self.stdout.write(f"Successfully processed: {summary['successfully_processed']}")
        self.stdout.write(f"Partially processed: {summary['partially_processed']}")
        self.stdout.write(f"Failed: {summary['failed']}")
        self.stdout.write(f"Skipped: {summary['skipped']}")
        if options['dry_run']:
            self.stdout.write(f"Dry-run evaluated: {summary['dry_run']}")
        self.stdout.write(f"Images downloaded: {summary['images_downloaded']}")
        self.stdout.write(f"Products requiring manual review: {summary['products_requiring_manual_review']}")
        self.stdout.write(f'CSV report:  {csv_path}')
        self.stdout.write(f'JSON report: {json_path}')
        if stopped_due_to_limit:
            self.stdout.write(self.style.WARNING('Run ended early due to API rate limit; partial results were saved.'))
        self.stdout.write('=' * 64)

    def _build_queryset(self, options):
        qs = Product.objects.select_related('category', 'brand').prefetch_related('variants', 'images').order_by('id')

        if options.get('product_id'):
            qs = qs.filter(id=options['product_id'])
        elif options.get('category'):
            raw_cat = options['category'].strip().lower()
            resolved_slug = CATEGORY_FOLDER_ALIASES.get(raw_cat, raw_cat)
            qs = qs.filter(category__slug=resolved_slug)
        elif options.get('missing_only'):
            qs = qs.filter(
                Q(main_image_file='')
                | Q(image_verified=False)
                | Q(image_status__in=[
                    Product.IMAGE_STATUS_GENERIC,
                    Product.IMAGE_STATUS_MISSING,
                    Product.IMAGE_STATUS_FAILED,
                    Product.IMAGE_STATUS_LOW_CONFIDENCE,
                ])
            )
        elif not options.get('all'):
            raise CommandError('Specify one of --all, --product-id, --category, or --missing-only.')

        if options.get('limit') is not None:
            limit_val = max(1, int(options['limit']))
            qs = qs[:limit_val]

        return qs
