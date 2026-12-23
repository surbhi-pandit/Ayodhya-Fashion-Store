"""Product-specific search query builder and match-profile extractor."""

from dataclasses import dataclass, field
import re

from .config import COLOR_KEYWORDS, GENERIC_BRAND_NAMES

NOISE_TOKENS = {
    'and', 'the', 'for', 'with', 'from', 'pack', 'set', 'kit', 'edition',
    'series', 'new', 'pro', 'plus', 'ultra', 'max', 'mini', 'inch', 'star',
    'official', 'online', 'buy', 'india', 'model', 'amp',
}

MODEL_REGEX = re.compile(
    r'\b(?:[A-Za-z]{1,6}[- ]?\d{1,4}[A-Za-z0-9+]*|\d{1,3}(?:gb|tb|l|w|kg|mm|ton|ml)|m[1-5](?:\s+pro|\s+max)?|i[3579]|rtx\s?\d{4})\b',
    re.IGNORECASE,
)


@dataclass
class ProductQueryProfile:
    """Structured search query and token profile extracted from a Product."""

    product_id: int
    sku: str
    name: str
    brand: str
    category_slug: str
    category_name: str
    sub_category: str
    primary_query: str
    fallback_queries: list[str] = field(default_factory=list)
    model_tokens: list[str] = field(default_factory=list)
    variant_tokens: list[str] = field(default_factory=list)
    color_tokens: list[str] = field(default_factory=list)
    category_tokens: list[str] = field(default_factory=list)
    is_private_label: bool = False


def _clean_text(value: str) -> str:
    return re.sub(r'\s+', ' ', (value or '').strip())


def _extract_colors(text: str) -> list[str]:
    low = text.lower()
    found = []
    # Match longest phrases first so "natural titanium" wins over "titanium".
    for color in sorted(COLOR_KEYWORDS, key=len, reverse=True):
        if re.search(rf'\b{re.escape(color)}\b', low):
            if not any(color in existing for existing in found):
                found.append(color)
    return found


def _extract_variants(name: str, specs: dict, variant_labels: list[str]) -> list[str]:
    combined = ' '.join([name, ' '.join(str(v) for v in (specs or {}).values()), ' '.join(variant_labels)])
    tokens = []
    for match in re.finditer(
        r'\b(\d{2,4}\s?(?:gb|tb)|\d+(?:\.\d+)?\s?(?:l|kg|ton|mm|w|ml|")|\d{1,2}(?:th|st|nd|rd)\s+gen|rtx\s?\d{4}|m[1-5](?:\s+pro|\s+max)?|i[3579]|5g|4k|amoled|oled|qled)\b',
        combined,
        re.IGNORECASE,
    ):
        norm = re.sub(r'\s+', '', match.group(1).lower())
        if norm not in tokens:
            tokens.append(norm)
    return tokens[:8]


def _extract_model_tokens(name: str, brand: str) -> list[str]:
    cleaned = name
    if brand and brand.lower() not in GENERIC_BRAND_NAMES:
        cleaned = re.sub(rf'\b{re.escape(brand)}\b', '', cleaned, flags=re.IGNORECASE)
    # Remove parenthesized variant block when building core model tokens.
    core = re.sub(r'\([^)]*\)', ' ', cleaned)
    # Handle combo/bundle titles by focusing on the primary product before "&" or "+".
    core = re.split(r'\s+[&+]\s+', core)[0]
    raw_tokens = re.findall(r'[a-zA-Z0-9][a-zA-Z0-9.\-"]*', core)
    tokens = []
    for tok in raw_tokens:
        t = tok.strip('.-"').lower()
        if len(t) < 2:
            continue
        if t in {'and', 'the', 'for', 'with', 'inch', 'edition', 'star', 'pack', 'set', 'kit'}:
            continue
        if t not in tokens:
            tokens.append(t)
    return tokens[:8]


def _extract_category_tokens(category_name: str, sub_category: str, keywords: str) -> list[str]:
    tokens = set()
    for source in (category_name, sub_category):
        for tok in re.findall(r'[a-zA-Z]{3,}', (source or '').lower()):
            if tok not in {'and', 'the', 'for', 'accessories', 'lifestyle', 'home', 'others'}:
                tokens.add(tok)
                if tok.endswith('s') and len(tok) > 4:
                    tokens.add(tok[:-1])
    for tok in re.findall(r'[a-zA-Z]{3,}', (keywords or '').lower()):
        if tok not in {'and', 'the', 'for', 'buy', 'best', 'online', 'india'}:
            tokens.add(tok)
    return sorted(tokens)[:18]


def build_product_query(product) -> ProductQueryProfile:
    """Build deterministic, product-specific search queries and validation tokens."""
    brand_name = _clean_text(product.brand.name if getattr(product, 'brand', None) else '')
    is_private_label = (not brand_name) or (brand_name.lower() in GENERIC_BRAND_NAMES)
    category_slug = product.category.slug if getattr(product, 'category', None) else ''
    category_name = product.category.name if getattr(product, 'category', None) else ''
    sub_category = _clean_text(getattr(product, 'sub_category', ''))
    specs = getattr(product, 'specifications', None) or {}
    keywords = _clean_text(getattr(product, 'search_keywords', ''))

    variant_labels = []
    if hasattr(product, 'variants'):
        try:
            for v in product.variants.all()[:3]:
                lbl = ' '.join(p for p in (v.color_name, v.size_or_storage) if p)
                if lbl:
                    variant_labels.append(lbl)
        except Exception:
            pass

    # Focus primary search query on the main item (avoids confusing bundle suffixes).
    clean_name = _clean_text(product.name)
    # Remove redundant brand prefix if name already begins with brand.
    name_for_query = clean_name
    if brand_name and not is_private_label and not clean_name.lower().startswith(brand_name.lower()):
        name_for_query = f'{brand_name} {clean_name}'

    # Pull any explicit model number from specifications if present.
    spec_model = ''
    for key in ('Model', 'Model Number', 'SKU', 'Processor', 'Storage', 'Color', 'Colour'):
        if key in specs and key in ('Model', 'Model Number'):
            spec_model = _clean_text(str(specs[key]))
            break

    colors = _extract_colors(' '.join([clean_name, ' '.join(variant_labels), str(specs.get('Color', '')), str(specs.get('Colour', ''))]))
    variants = _extract_variants(clean_name, specs, variant_labels)
    model_tokens = _extract_model_tokens(clean_name, brand_name)
    category_tokens = _extract_category_tokens(category_name, sub_category, keywords)

    # Construct primary query (e.g. "Samsung Galaxy S25 Ultra 5G (256GB) official product images").
    base_parts = []
    if is_private_label:
        # Omit internal private-label name ("Ayodhya Studio") so search returns real product photos.
        base_parts.append(clean_name)
        if sub_category and sub_category.lower() not in clean_name.lower():
            base_parts.append(sub_category)
    else:
        base_parts.append(name_for_query)
        if spec_model and spec_model.lower() not in name_for_query.lower():
            base_parts.append(spec_model)

    if colors and not any(c in clean_name.lower() for c in colors):
        base_parts.append(colors[0])

    # Keep query crisp and readable.
    base_query = _clean_text(' '.join(base_parts)).replace('(', '').replace(')', '')
    primary_query = f'{base_query} official product images'

    fallback_queries = []
    # Fallback 1: primary model without bundle suffix + clean white background.
    head_name = _clean_text(re.split(r'\s+[&+]\s+', name_for_query if not is_private_label else clean_name)[0])
    head_name_no_paren = _clean_text(re.sub(r'\([^)]*\)', '', head_name))
    fb1 = f'{head_name_no_paren} product photo white background'
    if fb1.lower() != primary_query.lower():
        fallback_queries.append(fb1)

    # Fallback 2: include SKU only if it looks like a real manufacturer model code, else category + head.
    sku_clean = _clean_text(product.sku)
    if sku_clean and not sku_clean.upper().startswith('AF-'):
        fallback_queries.append(f'{brand_name} {sku_clean} product image'.strip())
    elif sub_category:
        fb2 = f'{head_name_no_paren} {sub_category} studio photo'
        if fb2.lower() not in {primary_query.lower(), fb1.lower()}:
            fallback_queries.append(fb2)

    return ProductQueryProfile(
        product_id=product.id,
        sku=sku_clean,
        name=clean_name,
        brand=brand_name,
        category_slug=category_slug,
        category_name=category_name,
        sub_category=sub_category,
        primary_query=primary_query,
        fallback_queries=fallback_queries,
        model_tokens=model_tokens,
        variant_tokens=variants,
        color_tokens=colors,
        category_tokens=category_tokens,
        is_private_label=is_private_label,
    )
