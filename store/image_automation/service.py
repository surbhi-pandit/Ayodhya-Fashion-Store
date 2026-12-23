"""Orchestration service for automated product image discovery, DB updates & reporting."""

import csv
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
from typing import Iterable

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from store.models import ImageAutomationLog, Product, ProductImage

from .matcher import MatchEvaluation, evaluate_candidate
from .processor import (
    ImageProcessingError,
    ProcessedImage,
    download_and_process_image,
    get_product_media_dir,
    safe_cleanup_file,
)
from .providers import (
    BaseImageSearchProvider,
    ConfigurationError,
    ImageSearchError,
    RateLimitError,
    get_image_search_provider,
)
from .query_builder import build_product_query

logger = logging.getLogger(__name__)


@dataclass
class ProductProcessResult:
    """Structured result for one product processed by the automation manager."""

    product_id: int
    product_name: str
    sku: str
    search_query: str
    status: str = 'pending'  # processed | partial | low_confidence | failed | dry_run | skipped
    candidates_found: int = 0
    candidates_accepted: int = 0
    candidates_rejected: int = 0
    images_downloaded: int = 0
    avg_confidence: float | None = None
    max_confidence: float | None = None
    selected_urls: list[str] = field(default_factory=list)
    local_paths: list[str] = field(default_factory=list)
    rejection_notes: list[str] = field(default_factory=list)
    failure_reason: str = ''
    requires_manual_review: bool = False

    def to_report_row(self) -> dict:
        return {
            'product_id': self.product_id,
            'product_name': self.product_name,
            'sku': self.sku,
            'search_query': self.search_query,
            'status': self.status,
            'candidates_found': self.candidates_found,
            'candidates_accepted': self.candidates_accepted,
            'candidates_rejected': self.candidates_rejected,
            'images_downloaded': self.images_downloaded,
            'avg_confidence': f'{self.avg_confidence:.3f}' if self.avg_confidence is not None else '',
            'max_confidence': f'{self.max_confidence:.3f}' if self.max_confidence is not None else '',
            'selected_image_urls': ' | '.join(self.selected_urls),
            'local_image_paths': ' | '.join(self.local_paths),
            'failure_reason': self.failure_reason,
            'requires_manual_review': 'yes' if self.requires_manual_review else 'no',
        }


class ProductImageAutomationService:
    """Coordinates search, matching, download, optimization, DB persistence & audit logging."""

    def __init__(
        self,
        provider: BaseImageSearchProvider | None = None,
        confidence_threshold: float | None = None,
        min_images: int = 3,
    ):
        self.provider = provider or get_image_search_provider()
        self.confidence_threshold = (
            float(confidence_threshold)
            if confidence_threshold is not None
            else float(getattr(settings, 'IMAGE_CONFIDENCE_THRESHOLD', 0.85))
        )
        self.min_images = max(1, min_images)

    def ensure_configured(self) -> None:
        if not self.provider.is_configured():
            raise ConfigurationError(
                f'Image search provider "{self.provider.name}" is not configured. '
                'Set SERPAPI_API_KEY in .env or environment variables.'
            )

    def process_product(
        self,
        product: Product,
        images_per_product: int = 5,
        dry_run: bool = False,
        force: bool = False,
    ) -> ProductProcessResult:
        """Discover, validate, optionally download and transactionally save images for one product."""
        self.ensure_configured()
        target_count = max(3, min(5, int(images_per_product)))
        profile = build_product_query(product)
        result = ProductProcessResult(
            product_id=product.id,
            product_name=product.name,
            sku=product.sku,
            search_query=profile.primary_query,
        )

        # Skip already-verified products unless --force is explicitly requested.
        if (
            not force
            and product.image_verified
            and product.main_image_file
            and product.valid_gallery_count >= self.min_images
        ):
            result.status = 'skipped'
            result.images_downloaded = 0
            result.avg_confidence = product.image_confidence
            result.max_confidence = product.image_confidence
            result.failure_reason = 'Already verified with sufficient gallery images (use --force to refresh).'
            return result

        # Query primary search first, then fallback queries if insufficient accepted candidates.
        queries_to_try = [profile.primary_query] + profile.fallback_queries
        seen_urls: set[str] = set()
        accepted_evals: list[MatchEvaluation] = []
        rejected_evals: list[MatchEvaluation] = []
        used_queries: list[str] = []

        try:
            for query in queries_to_try:
                used_queries.append(query)
                candidates = self.provider.search(query, num_results=max(15, target_count * 4))
                result.candidates_found += len(candidates)
                for cand in candidates:
                    if cand.url in seen_urls:
                        continue
                    seen_urls.add(cand.url)
                    evaluation = evaluate_candidate(cand, profile, threshold=self.confidence_threshold)
                    if evaluation.accepted:
                        accepted_evals.append(evaluation)
                    else:
                        rejected_evals.append(evaluation)
                        if len(result.rejection_notes) < 8:
                            reason = '; '.join(evaluation.rejected_reasons) or f'Confidence {evaluation.confidence:.2f} < {self.confidence_threshold:.2f}'
                            result.rejection_notes.append(f'{cand.source_domain or cand.url[:40]}: {reason}')
                if len(accepted_evals) >= target_count:
                    break
        except (ConfigurationError, RateLimitError):
            raise
        except ImageSearchError as exc:
            result.status = 'failed'
            result.failure_reason = str(exc)
            result.requires_manual_review = True
            self._record_failure(product, profile.primary_query, result, dry_run=dry_run)
            return result

        accepted_evals.sort(key=lambda e: (e.is_verified, e.confidence, e.scores.get('domain', 0)), reverse=True)
        result.candidates_accepted = len(accepted_evals)
        result.candidates_rejected = len(rejected_evals)

        if accepted_evals:
            top_slice = accepted_evals[:target_count]
            result.max_confidence = round(max(e.confidence for e in top_slice), 3)
            result.avg_confidence = round(sum(e.confidence for e in top_slice) / len(top_slice), 3)
        elif rejected_evals:
            result.max_confidence = round(max(e.confidence for e in rejected_evals), 3)

        # Protect existing verified images from being replaced by lower-confidence results.
        if (
            force
            and product.image_verified
            and product.image_confidence is not None
            and (result.avg_confidence is None or result.avg_confidence < product.image_confidence)
        ):
            result.status = 'skipped'
            result.failure_reason = (
                f'Retained existing verified image (existing {product.image_confidence:.2f} '
                f'> candidate {result.avg_confidence or 0:.2f}).'
            )
            self._write_log(product, profile.primary_query, result, dry_run=dry_run)
            return result

        # No accepted high-confidence matches — do NOT silently assign weak/random images.
        if not accepted_evals:
            result.status = 'low_confidence'
            result.requires_manual_review = True
            result.failure_reason = (
                f'No candidate met confidence threshold {self.confidence_threshold:.2f} '
                f'(highest seen: {result.max_confidence or 0:.2f}).'
            )
            if not dry_run:
                self._update_status_only(
                    product,
                    status=Product.IMAGE_STATUS_LOW_CONFIDENCE,
                    query=profile.primary_query,
                    error=result.failure_reason,
                    confidence=result.max_confidence,
                )
            self._write_log(product, profile.primary_query, result, dry_run=dry_run)
            return result

        # Dry run: evaluate and report without downloading or altering product records.
        if dry_run:
            chosen = accepted_evals[:target_count]
            result.status = 'dry_run'
            result.selected_urls = [e.candidate.url for e in chosen]
            result.requires_manual_review = len(chosen) < self.min_images
            self._write_log(product, profile.primary_query, result, dry_run=True)
            return result

        # Download, validate, deduplicate (perceptual hash), optimize & save to MEDIA_ROOT.
        rel_dir = get_product_media_dir(product)
        existing_hashes: set[str] = set()
        existing_source_urls: set[str] = set()
        if not force:
            for existing_img in product.images.filter(is_automated=True, is_valid=True):
                if existing_img.perceptual_hash:
                    existing_hashes.add(existing_img.perceptual_hash)
                if existing_img.source_url:
                    existing_source_urls.add(existing_img.source_url)

        saved_items: list[tuple[MatchEvaluation, ProcessedImage]] = []
        download_errors: list[str] = []

        for ev in accepted_evals:
            if len(saved_items) >= target_count:
                break
            if ev.candidate.url in existing_source_urls:
                continue
            slot = len(saved_items) + 1
            stem = 'main' if slot == 1 else f'image-{slot}'
            try:
                processed = download_and_process_image(
                    ev.candidate.url,
                    rel_dir=rel_dir,
                    stem=stem,
                    existing_hashes=existing_hashes,
                    make_thumbnail=(slot == 1),
                )
                existing_hashes.add(processed.perceptual_hash)
                existing_source_urls.add(ev.candidate.url)
                saved_items.append((ev, processed))
            except ImageProcessingError as exc:
                download_errors.append(f'{ev.candidate.source_domain or "url"}: {exc}')
                continue

        if not saved_items:
            result.status = 'failed'
            result.requires_manual_review = True
            result.failure_reason = '; '.join(download_errors[:4]) or 'All candidate downloads failed.'
            self._record_failure(product, profile.primary_query, result, dry_run=False)
            return result

        # Transaction-safe DB update using existing Product ID (never modifies prices, stock, etc.).
        saved_confs = [ev.confidence for ev, _ in saved_items]
        result.images_downloaded = len(saved_items)
        result.selected_urls = [ev.candidate.url for ev, _ in saved_items]
        result.local_paths = [proc.media_path for _, proc in saved_items]
        result.avg_confidence = round(sum(saved_confs) / len(saved_confs), 3)
        result.max_confidence = round(max(saved_confs), 3)
        all_verified = all(ev.is_verified for ev, _ in saved_items)

        if len(saved_items) >= self.min_images and all_verified:
            new_status = Product.IMAGE_STATUS_PROCESSED
            result.status = 'processed'
            result.requires_manual_review = False
        elif len(saved_items) >= 1:
            new_status = Product.IMAGE_STATUS_PARTIAL
            result.status = 'partial'
            result.requires_manual_review = len(saved_items) < self.min_images or not all_verified
            if download_errors:
                result.failure_reason = f'Partial download ({len(saved_items)}/{target_count}). ' + '; '.join(download_errors[:2])
        else:
            new_status = Product.IMAGE_STATUS_FAILED
            result.status = 'failed'
            result.requires_manual_review = True

        now = timezone.now()
        old_files_to_clean: list[str] = []

        with transaction.atomic():
            if force:
                for old_img in product.images.filter(is_automated=True):
                    if old_img.media_path and old_img.media_path not in result.local_paths:
                        old_files_to_clean.append(old_img.media_path)
                    if old_img.thumbnail_path:
                        old_files_to_clean.append(old_img.thumbnail_path)
                product.images.all().delete()
            else:
                # Replace legacy placeholder gallery records only once verified automated images exist.
                product.images.filter(is_automated=False).delete()

            main_ev, main_proc = saved_items[0]
            for idx, (ev, proc) in enumerate(saved_items, start=1):
                ProductImage.objects.update_or_create(
                    product=product,
                    source_url=ev.candidate.url,
                    defaults={
                        'image_path': product.image_path,
                        'media_path': proc.media_path,
                        'thumbnail_path': proc.thumbnail_path,
                        'alt_text': f'{product.name} - View {idx}'[:140],
                        'source_domain': ev.candidate.source_domain[:160],
                        'confidence_score': ev.confidence,
                        'perceptual_hash': proc.perceptual_hash,
                        'width': proc.width,
                        'height': proc.height,
                        'file_size': proc.file_size,
                        'is_primary': (idx == 1),
                        'is_automated': True,
                        'is_valid': True,
                        'sort_order': idx,
                    },
                )

            product.main_image_file = main_proc.media_path
            product.thumbnail_file = main_proc.thumbnail_path
            product.image_status = new_status
            product.image_confidence = result.avg_confidence
            product.image_search_query = profile.primary_query[:320]
            product.image_last_updated = now
            product.image_last_error = result.failure_reason
            product.image_verified = all_verified and result.avg_confidence >= self.confidence_threshold
            product.save(
                update_fields=[
                    'main_image_file',
                    'thumbnail_file',
                    'image_status',
                    'image_confidence',
                    'image_search_query',
                    'image_last_updated',
                    'image_last_error',
                    'image_verified',
                ]
            )

        for old_path in old_files_to_clean:
            safe_cleanup_file(old_path)

        self._write_log(product, profile.primary_query, result, dry_run=False)
        return result

    def _update_status_only(
        self,
        product: Product,
        status: str,
        query: str,
        error: str,
        confidence: float | None = None,
    ) -> None:
        """Update status metadata without altering existing valid product images."""
        product.image_status = status
        product.image_search_query = query[:320]
        product.image_last_updated = timezone.now()
        product.image_last_error = error
        if not product.image_verified:
            product.image_confidence = confidence
        product.save(
            update_fields=[
                'image_status',
                'image_search_query',
                'image_last_updated',
                'image_last_error',
                'image_confidence',
            ]
        )

    def _record_failure(self, product: Product, query: str, result: ProductProcessResult, dry_run: bool) -> None:
        if not dry_run:
            # Never wipe existing verified images on failure!
            if not product.image_verified:
                self._update_status_only(
                    product,
                    status=Product.IMAGE_STATUS_FAILED,
                    query=query,
                    error=result.failure_reason,
                    confidence=result.max_confidence,
                )
        self._write_log(product, query, result, dry_run=dry_run)

    def _write_log(self, product: Product, query: str, result: ProductProcessResult, dry_run: bool) -> None:
        ImageAutomationLog.objects.create(
            product=product,
            search_query=query[:320],
            provider=self.provider.name,
            status=result.status,
            candidates_found=result.candidates_found,
            candidates_rejected=result.candidates_rejected,
            images_downloaded=result.images_downloaded,
            avg_confidence=result.avg_confidence,
            max_confidence=result.max_confidence,
            selected_urls=result.selected_urls,
            local_paths=result.local_paths,
            error_message=result.failure_reason,
            is_dry_run=dry_run,
        )


def remove_invalid_gallery_images(product: Product) -> int:
    """Remove ProductImage records marked invalid or pointing to missing local media files."""
    removed = 0
    media_root = Path(settings.MEDIA_ROOT)
    for img in list(product.images.all()):
        is_missing_media = bool(img.media_path) and not (media_root / img.media_path).is_file()
        if (not img.is_valid) or is_missing_media:
            if img.media_path:
                safe_cleanup_file(img.media_path)
            if img.thumbnail_path:
                safe_cleanup_file(img.thumbnail_path)
            img.delete()
            removed += 1
    return removed


def generate_reports(results: Iterable[ProductProcessResult], output_dir: Path | None = None) -> tuple[Path, Path, dict]:
    """Write CSV and JSON automation reports and return paths + summary counts."""
    report_dir = Path(output_dir or getattr(settings, 'IMAGE_REPORTS_DIR', Path(settings.BASE_DIR) / 'reports'))
    report_dir.mkdir(parents=True, exist_ok=True)
    result_list = list(results)

    summary = {
        'generated_at': timezone.now().isoformat(),
        'total_products': len(result_list),
        'successfully_processed': sum(1 for r in result_list if r.status == 'processed'),
        'partially_processed': sum(1 for r in result_list if r.status == 'partial'),
        'failed': sum(1 for r in result_list if r.status in {'failed', 'low_confidence'}),
        'skipped': sum(1 for r in result_list if r.status == 'skipped'),
        'dry_run': sum(1 for r in result_list if r.status == 'dry_run'),
        'images_downloaded': sum(r.images_downloaded for r in result_list),
        'products_requiring_manual_review': sum(1 for r in result_list if r.requires_manual_review),
    }

    csv_path = report_dir / 'product_image_automation_report.csv'
    fieldnames = [
        'product_id',
        'product_name',
        'sku',
        'search_query',
        'status',
        'candidates_found',
        'candidates_accepted',
        'candidates_rejected',
        'images_downloaded',
        'avg_confidence',
        'max_confidence',
        'selected_image_urls',
        'local_image_paths',
        'failure_reason',
        'requires_manual_review',
    ]
    with csv_path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in result_list:
            writer.writerow(r.to_report_row())

    json_path = report_dir / 'product_image_automation_report.json'
    with json_path.open('w', encoding='utf-8') as f:
        json.dump(
            {
                'summary': summary,
                'results': [r.to_report_row() for r in result_list],
            },
            f,
            indent=2,
            ensure_ascii=False,
        )

    return csv_path, json_path, summary
