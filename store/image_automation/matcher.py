"""Product-image candidate matching, scoring, and strict validation."""

from dataclasses import dataclass, field
import re
from urllib.parse import urlparse

from django.conf import settings

from .config import (
    AUTHORIZED_RETAILER_DOMAINS,
    BLOCKED_DOMAINS,
    OFFICIAL_MANUFACTURER_DOMAINS,
    REJECT_TITLE_KEYWORDS,
)
from .providers import ImageSearchCandidate
from .query_builder import ProductQueryProfile


@dataclass
class MatchEvaluation:
    """Detailed validation result and confidence score for one candidate image."""

    candidate: ImageSearchCandidate
    confidence: float
    accepted: bool
    is_verified: bool
    scores: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    rejected_reasons: list[str] = field(default_factory=list)


def _domain_matches(host: str, domain_list: tuple[str, ...]) -> bool:
    host = (host or '').lower().removeprefix('www.')
    return any(host == d or host.endswith(f'.{d}') for d in domain_list)


def _url_host(url: str) -> str:
    try:
        return (urlparse(url).hostname or '').lower().removeprefix('www.')
    except Exception:
        return ''


def _text_has_token(text: str, token: str) -> bool:
    if not token:
        return False
    low_tok = token.lower().strip()
    if len(low_tok) <= 3 and low_tok.isalnum():
        return re.search(rf'\b{re.escape(low_tok)}\b', text) is not None
    return low_tok in text


def evaluate_candidate(
    candidate: ImageSearchCandidate,
    profile: ProductQueryProfile,
    threshold: float | None = None,
) -> MatchEvaluation:
    """Score a candidate image across brand, model, variant, color, category, resolution & domain."""
    if threshold is None:
        threshold = float(getattr(settings, 'IMAGE_CONFIDENCE_THRESHOLD', 0.85))

    min_w = int(getattr(settings, 'IMAGE_MIN_WIDTH', 400))
    min_h = int(getattr(settings, 'IMAGE_MIN_HEIGHT', 400))

    rejected: list[str] = []
    reasons: list[str] = []
    scores: dict[str, float] = {}

    url_lower = (candidate.url or '').lower()
    source_lower = (candidate.source_url or '').lower()
    title_lower = (candidate.title or '').lower()
    combined = f'{title_lower} {source_lower} {url_lower}'
    source_host = candidate.source_domain or _url_host(candidate.source_url or candidate.url)
    image_host = _url_host(candidate.url)

    # Hard rejection: unsupported SVG/GIF/ICO or data URIs.
    clean_path = urlparse(candidate.url or '').path.lower()
    if not candidate.url.startswith(('http://', 'https://')):
        rejected.append('Invalid URL scheme')
    if clean_path.endswith(('.svg', '.gif', '.ico', '.bmp')):
        rejected.append(f'Unsupported image extension: {clean_path.rsplit(".", 1)[-1]}')

    # Hard rejection: blocked stock, watermark, meme, or social domains.
    if _domain_matches(source_host, BLOCKED_DOMAINS) or _domain_matches(image_host, BLOCKED_DOMAINS):
        rejected.append(f'Blocked stock/watermark domain: {source_host or image_host}')

    # Hard rejection: collage/watermark/unrelated accessory keywords.
    for bad in REJECT_TITLE_KEYWORDS:
        if bad in title_lower or bad in clean_path:
            # Allow phone cases/chargers if the product itself IS a charger/case kit.
            if bad in {'phone case for', 'case cover for'} and any(
                k in profile.name.lower() for k in ('case', 'charger', 'cable', 'power bank')
            ):
                continue
            rejected.append(f'Rejected keyword "{bad.strip()}"')
            break

    # Hard rejection: clearly undersized thumbnails (when dimensions are provided).
    if candidate.width and candidate.height:
        if candidate.width < min_w or candidate.height < min_h:
            rejected.append(f'Resolution too low ({candidate.width}x{candidate.height} < {min_w}x{min_h})')
        else:
            ratio = max(candidate.width, candidate.height) / max(1, min(candidate.width, candidate.height))
            if ratio > 2.6:
                rejected.append(f'Extreme aspect ratio ({ratio:.2f}:1) suggests banner/collage')

    # 1. Brand Match (weight: 0.22)
    if profile.is_private_label or not profile.brand:
        brand_score = 0.85
        reasons.append('Private-label product (brand check waived)')
    else:
        brand_key = profile.brand.lower()
        official_domains = OFFICIAL_MANUFACTURER_DOMAINS.get(brand_key, ())
        if _text_has_token(title_lower, brand_key) or _text_has_token(source_lower, brand_key):
            brand_score = 1.0
            reasons.append(f'Brand match: {profile.brand}')
        elif official_domains and (
            _domain_matches(source_host, official_domains) or _domain_matches(image_host, official_domains)
        ):
            brand_score = 1.0
            reasons.append(f'Official brand domain match: {source_host}')
        else:
            brand_score = 0.0
            rejected.append(f'Missing brand match ({profile.brand})')
    scores['brand'] = round(brand_score, 3)

    # 2. Exact Model Match (weight: 0.30)
    if profile.model_tokens:
        matched_model = [t for t in profile.model_tokens if _text_has_token(combined, t)]
        model_ratio = len(matched_model) / len(profile.model_tokens)
        # Numeric model tokens (e.g., "s25", "17", "15", "a56", "g16", "43", "55", "324l") are critical.
        numeric_tokens = [t for t in profile.model_tokens if any(ch.isdigit() for ch in t)]
        missing_numeric = [t for t in numeric_tokens if t not in matched_model]
        if missing_numeric:
            model_ratio *= 0.45
            rejected.append(f'Missing model number token(s): {", ".join(missing_numeric)}')
        elif matched_model:
            reasons.append(f'Model match: {", ".join(matched_model)}')
        scores['model'] = round(model_ratio, 3)
    else:
        scores['model'] = 0.75

    # 3. Variant Match (weight: 0.12)
    if profile.variant_tokens:
        matched_var = [t for t in profile.variant_tokens if _text_has_token(combined.replace(' ', ''), t)]
        # If no variant token appears in metadata, give partial neutral score rather than hard failing.
        var_score = 1.0 if matched_var else 0.55
        if matched_var:
            reasons.append(f'Variant match: {", ".join(matched_var)}')
        scores['variant'] = round(var_score, 3)
    else:
        scores['variant'] = 0.85

    # 4. Color Match (weight: 0.08)
    if profile.color_tokens:
        matched_colors = [c for c in profile.color_tokens if c in combined]
        if matched_colors:
            color_score = 1.0
            reasons.append(f'Color match: {", ".join(matched_colors)}')
        else:
            color_score = 0.50
        scores['color'] = round(color_score, 3)
    else:
        scores['color'] = 0.85

    # 5. Category Consistency (weight: 0.10)
    if profile.category_tokens:
        matched_cat = [t for t in profile.category_tokens if _text_has_token(combined, t)]
        if matched_cat:
            cat_score = 1.0
            reasons.append(f'Category match: {", ".join(matched_cat[:3])}')
        else:
            # Model + brand match already implies category for specific hardware.
            cat_score = 0.70 if scores['model'] >= 0.8 and scores['brand'] >= 1.0 else 0.35
        scores['category'] = round(cat_score, 3)
    else:
        scores['category'] = 0.80

    # 6. Resolution & Quality (weight: 0.10)
    if candidate.width >= 1000 and candidate.height >= 1000:
        res_score = 1.0
        reasons.append(f'High resolution ({candidate.width}x{candidate.height})')
    elif candidate.width >= 700 and candidate.height >= 700:
        res_score = 0.90
        reasons.append(f'Good resolution ({candidate.width}x{candidate.height})')
    elif candidate.width >= min_w and candidate.height >= min_h:
        res_score = 0.72
    elif candidate.width == 0 and candidate.height == 0:
        # Unknown until download; conservative neutral score.
        res_score = 0.65
    else:
        res_score = 0.0
    scores['resolution'] = round(res_score, 3)

    # 7. Domain Authority (weight: 0.08)
    brand_key = profile.brand.lower() if profile.brand else ''
    official_domains = OFFICIAL_MANUFACTURER_DOMAINS.get(brand_key, ())
    if official_domains and (
        _domain_matches(source_host, official_domains) or _domain_matches(image_host, official_domains)
    ):
        domain_score = 1.0
        reasons.append(f'Official manufacturer source ({source_host or image_host})')
    elif _domain_matches(source_host, AUTHORIZED_RETAILER_DOMAINS) or _domain_matches(
        image_host, AUTHORIZED_RETAILER_DOMAINS
    ):
        domain_score = 0.92
        reasons.append(f'Authorized retailer source ({source_host or image_host})')
    elif not rejected:
        domain_score = 0.55
    else:
        domain_score = 0.0
    scores['domain'] = round(domain_score, 3)

    # Weighted aggregate confidence
    weights = {
        'brand': 0.22,
        'model': 0.30,
        'variant': 0.12,
        'color': 0.08,
        'category': 0.10,
        'resolution': 0.10,
        'domain': 0.08,
    }
    raw_conf = sum(scores[k] * w for k, w in weights.items())

    # Never allow weak keyword matches or hard-rejected candidates to pass.
    if rejected:
        confidence = round(min(raw_conf, 0.45), 3)
        accepted = False
        is_verified = False
    else:
        confidence = round(max(0.0, min(1.0, raw_conf)), 3)
        accepted = confidence >= threshold
        # Verified requires passing threshold plus solid brand & model match.
        is_verified = accepted and scores['brand'] >= 0.85 and scores['model'] >= 0.75

    return MatchEvaluation(
        candidate=candidate,
        confidence=confidence,
        accepted=accepted,
        is_verified=is_verified,
        scores=scores,
        reasons=reasons,
        rejected_reasons=rejected,
    )
