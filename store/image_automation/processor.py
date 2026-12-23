"""Image download, validation, perceptual hashing, resizing, WebP conversion & storage."""

from dataclasses import dataclass
from io import BytesIO
import logging
from pathlib import Path
import re
import time

from django.conf import settings
from django.utils.text import slugify
from PIL import Image, ImageOps, UnidentifiedImageError
import requests

from .config import ALLOWED_IMAGE_FORMATS, CATEGORY_FOLDER_MAP

logger = logging.getLogger(__name__)

USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/124.0.0.0 Safari/537.36 KovaStoreImageBot/1.0'
)


class ImageProcessingError(Exception):
    """Raised when an image cannot be downloaded, validated, or converted."""


@dataclass
class ProcessedImage:
    """Metadata describing a validated, optimized image stored inside MEDIA_ROOT."""

    media_path: str
    thumbnail_path: str
    width: int
    height: int
    file_size: int
    perceptual_hash: str
    source_url: str
    format_saved: str = 'WEBP'


def safe_filename(raw: str, fallback: str = 'product') -> str:
    """Produce a filesystem-safe lowercase filename stem."""
    cleaned = slugify((raw or '').replace('_', '-'))
    cleaned = re.sub(r'-+', '-', cleaned).strip('-')
    return cleaned[:80] or fallback


def get_category_folder(category_slug: str) -> str:
    """Map Django Category slug to the structured media/products/<folder>/ directory name."""
    if category_slug in CATEGORY_FOLDER_MAP:
        return CATEGORY_FOLDER_MAP[category_slug]
    return safe_filename(category_slug, 'accessories')


def get_product_media_dir(product) -> Path:
    """Return the relative path under MEDIA_ROOT: products/<category>/<sku-or-slug>/."""
    cat_folder = get_category_folder(product.category.slug if product.category_id else 'accessories')
    identifier = safe_filename(product.sku or product.slug, f'product-{product.id}')
    return Path('products') / cat_folder / identifier


def compute_dhash(image: Image.Image, hash_size: int = 8) -> str:
    """Compute a 64-bit perceptual difference hash (dHash) using Pillow only."""
    grayscale = image.convert('L').resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(grayscale.getdata())
    diff_bits = 0
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            diff_bits = (diff_bits << 1) | int(pixels[row_start + col] > pixels[row_start + col + 1])
    return f'{diff_bits:0{(hash_size * hash_size) // 4}x}'


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Compute bitwise Hamming distance between two hex perceptual hashes."""
    if not hash_a or not hash_b or len(hash_a) != len(hash_b):
        return 999
    return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()


def is_duplicate_hash(candidate_hash: str, existing_hashes: set[str] | list[str], max_distance: int = 6) -> bool:
    """Return True if candidate_hash matches any existing hash within perceptual threshold."""
    if not candidate_hash:
        return False
    for existing in existing_hashes:
        if hamming_distance(candidate_hash, existing) <= max_distance:
            return True
    return False


def validate_and_open_image(raw_bytes: bytes) -> tuple[Image.Image, str]:
    """Validate file size, magic bytes/format, and dimensions, returning an EXIF-oriented Image."""
    max_bytes = int(getattr(settings, 'IMAGE_MAX_FILE_BYTES', 10 * 1024 * 1024))
    min_w = int(getattr(settings, 'IMAGE_MIN_WIDTH', 400))
    min_h = int(getattr(settings, 'IMAGE_MIN_HEIGHT', 400))

    if not raw_bytes:
        raise ImageProcessingError('Downloaded file is empty.')
    if len(raw_bytes) > max_bytes:
        raise ImageProcessingError(f'File exceeds maximum allowed size ({len(raw_bytes)} > {max_bytes} bytes).')

    try:
        with Image.open(BytesIO(raw_bytes)) as probe:
            img_format = (probe.format or '').upper()
            probe.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise ImageProcessingError(f'Invalid or corrupted image file: {exc}') from exc

    if img_format not in ALLOWED_IMAGE_FORMATS:
        raise ImageProcessingError(f'Unsupported image format: {img_format or "unknown"}.')

    with Image.open(BytesIO(raw_bytes)) as img:
        img = ImageOps.exif_transpose(img)
        img.load()
        width, height = img.size
        if width < min_w or height < min_h:
            raise ImageProcessingError(f'Image resolution too low ({width}x{height}; minimum {min_w}x{min_h}).')
        ratio = max(width, height) / max(1, min(width, height))
        if ratio > 2.6:
            raise ImageProcessingError(f'Aspect ratio {ratio:.2f}:1 rejected as banner/collage.')
        # Preserve transparency for RGBA/LA/P PNG/WebP, otherwise convert to RGB.
        if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
            normalized = img.convert('RGBA')
        else:
            normalized = img.convert('RGB')
        return normalized, img_format


def _resize_to_bounds(img: Image.Image, max_w: int, max_h: int) -> Image.Image:
    if img.width <= max_w and img.height <= max_h:
        return img.copy()
    copy = img.copy()
    copy.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    return copy


def download_image_bytes(
    url: str,
    timeout: int | None = None,
    max_retries: int = 3,
    backoff_base: float = 1.4,
) -> bytes:
    """Safely stream-download an image with size cap, timeout, and exponential backoff."""
    timeout = int(timeout or getattr(settings, 'IMAGE_DOWNLOAD_TIMEOUT', 20))
    max_bytes = int(getattr(settings, 'IMAGE_MAX_FILE_BYTES', 10 * 1024 * 1024))
    headers = {'User-Agent': USER_AGENT, 'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8'}

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            with requests.get(url, headers=headers, timeout=timeout, stream=True) as resp:
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                    time.sleep(backoff_base ** attempt)
                    continue
                resp.raise_for_status()
                content_type = (resp.headers.get('Content-Type') or '').lower()
                if content_type and not content_type.startswith(('image/', 'application/octet-stream')):
                    raise ImageProcessingError(f'Non-image Content-Type returned: {content_type}')
                if 'svg' in content_type:
                    raise ImageProcessingError('SVG responses are not accepted for product photography.')
                content_len = resp.headers.get('Content-Length')
                if content_len and content_len.isdigit() and int(content_len) > max_bytes:
                    raise ImageProcessingError(f'Content-Length exceeds limit ({content_len} > {max_bytes}).')

                chunks = []
                total = 0
                for chunk in resp.iter_content(chunk_size=32768):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise ImageProcessingError(f'Stream exceeded maximum allowed size ({max_bytes} bytes).')
                    chunks.append(chunk)
                return b''.join(chunks)
        except ImageProcessingError:
            raise
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(backoff_base ** attempt)
                continue
            raise ImageProcessingError(f'Download failed after {max_retries} attempts: {exc}') from exc
        except requests.RequestException as exc:
            raise ImageProcessingError(f'HTTP error downloading image: {exc}') from exc

    raise ImageProcessingError(f'Download failed: {last_err}')


def process_and_save_image(
    img: Image.Image,
    rel_dir: Path,
    stem: str,
    source_url: str,
    make_thumbnail: bool = False,
) -> ProcessedImage:
    """Resize, convert to WebP, optionally create thumbnail, and save inside MEDIA_ROOT."""
    media_root = Path(settings.MEDIA_ROOT).resolve()
    target_dir = (media_root / rel_dir).resolve()
    if not str(target_dir).startswith(str(media_root)):
        raise ImageProcessingError('Unsafe target directory outside MEDIA_ROOT.')
    target_dir.mkdir(parents=True, exist_ok=True)

    max_w = int(getattr(settings, 'IMAGE_MAX_WIDTH', 1400))
    max_h = int(getattr(settings, 'IMAGE_MAX_HEIGHT', 1400))
    thumb_size = int(getattr(settings, 'IMAGE_THUMB_SIZE', 480))

    resized = _resize_to_bounds(img, max_w, max_h)
    phash = compute_dhash(resized)

    filename = f'{safe_filename(stem)}.webp'
    full_path = target_dir / filename
    tmp_path = target_dir / f'.{filename}.tmp'
    resized.save(tmp_path, format='WEBP', quality=85, method=6)
    tmp_path.replace(full_path)

    rel_media_path = (rel_dir / filename).as_posix()
    rel_thumb_path = ''

    if make_thumbnail:
        thumb_img = _resize_to_bounds(resized, thumb_size, thumb_size)
        thumb_name = f'{safe_filename(stem)}-thumb.webp'
        thumb_full = target_dir / thumb_name
        thumb_tmp = target_dir / f'.{thumb_name}.tmp'
        thumb_img.save(thumb_tmp, format='WEBP', quality=82, method=6)
        thumb_tmp.replace(thumb_full)
        rel_thumb_path = (rel_dir / thumb_name).as_posix()

    file_size = full_path.stat().st_size
    return ProcessedImage(
        media_path=rel_media_path,
        thumbnail_path=rel_thumb_path,
        width=resized.width,
        height=resized.height,
        file_size=file_size,
        perceptual_hash=phash,
        source_url=source_url,
        format_saved='WEBP',
    )


def download_and_process_image(
    url: str,
    rel_dir: Path,
    stem: str,
    existing_hashes: set[str] | None = None,
    make_thumbnail: bool = False,
    timeout: int | None = None,
) -> ProcessedImage:
    """Download, validate, check perceptual duplicate, optimize to WebP, and save."""
    raw = download_image_bytes(url, timeout=timeout)
    img, _ = validate_and_open_image(raw)
    phash = compute_dhash(img)
    if existing_hashes and is_duplicate_hash(phash, existing_hashes):
        raise ImageProcessingError(f'Duplicate image detected (perceptual hash {phash}).')
    return process_and_save_image(img, rel_dir, stem, source_url=url, make_thumbnail=make_thumbnail)


def safe_cleanup_file(rel_media_path: str) -> bool:
    """Delete a file ONLY if it resolves strictly inside MEDIA_ROOT/products/."""
    if not rel_media_path:
        return False
    try:
        products_root = (Path(settings.MEDIA_ROOT) / 'products').resolve()
        candidate = (Path(settings.MEDIA_ROOT) / rel_media_path).resolve()
        if str(candidate).startswith(str(products_root)) and candidate.is_file():
            candidate.unlink()
            return True
    except OSError as exc:
        logger.warning('Could not delete file %s: %s', rel_media_path, exc)
    return False
