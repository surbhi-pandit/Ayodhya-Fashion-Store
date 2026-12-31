from collections import Counter
import math
import re

from django.db.models import Avg, Count, Q

from .models import OrderItem, Product

STOP_WORDS = {
    'a', 'an', 'and', 'are', 'as', 'at', 'be', 'by', 'for', 'from', 'has',
    'in', 'is', 'it', 'its', 'of', 'on', 'or', 'that', 'the', 'to', 'with',
    'your', 'our', 'this', 'into', 'every', 'all', 'set', 'pack',
}

# Domain synonym expansion so natural-language AI Finder prompts match richly
INTENT_SYNONYMS = {
    'phone': ['mobile', 'smartphone', '5g', 'charger', 'earbuds', 'case'],
    'mobile': ['phone', 'smartphone', '5g', 'wireless', 'portable'],
    'laptop': ['computer', 'ultrabook', 'desk', 'workspace', 'keyboard', 'stand', 'sleeve'],
    'computer': ['laptop', 'ultrabook', 'monitor', 'keyboard', 'desk'],
    'office': ['desk', 'laptop', 'shirt', 'watch', 'tote', 'bag', 'lamp', 'clock'],
    'work': ['laptop', 'desk', 'lamp', 'clock', 'shirt', 'bag', 'coffee', 'carafe'],
    'music': ['audio', 'headphones', 'soundbar', 'speaker', 'wireless', 'anc'],
    'movie': ['tv', 'oled', 'soundbar', 'home', 'cinema', 'speaker'],
    'home': ['living', 'kitchen', 'ceramic', 'lamp', 'planter', 'throw', 'air', 'purifier'],
    'kitchen': ['coffee', 'carafe', 'tumbler', 'espresso', 'appliance', 'kettle', 'pet'],
    'pet': ['dog', 'cat', 'bowl', 'ceramic', 'feeder', 'pets'],
    'skin': ['serum', 'beauty', 'cleanser', 'vitamin', 'botanical', 'glow', 'face'],
    'beauty': ['serum', 'skincare', 'botanical', 'glow', 'grooming'],
    'health': ['fitness', 'matcha', 'tea', 'organic', 'yoga', 'flask', 'purifier', 'vitamin'],
    'gym': ['fitness', 'yoga', 'duffel', 'bottle', 'flask', 'sports', 'workout'],
    'travel': ['luggage', 'bag', 'weekender', 'duffel', 'tote', 'suitcase', 'headphones'],
    'gift': ['set', 'combo', 'luxury', 'lamp', 'watch', 'perfume', 'throw', 'blocks'],
    'kid': ['kids', 'baby', 'toy', 'wooden', 'montessori', 'cotton', 'child'],
    'baby': ['kids', 'organic', 'soft', 'cotton', 'toy', 'gentle'],
    'fashion': ['shirt', 'dress', 'jacket', 'mens', 'womens', 'apparel', 'tote', 'watch'],
    'men': ['mens', 'overshirt', 'jacket', 'watch', 'sneakers', 'grooming'],
    'women': ['womens', 'dress', 'handbag', 'scarf', 'serum', 'tote'],
}


def _tokenize(text: str) -> list[str]:
    words = re.findall(r'[a-z0-9]+', (text or '').lower())
    return [w for w in words if len(w) > 1 and w not in STOP_WORDS]


def _product_tokens(product: Product) -> list[str]:
    combined = ' '.join([
        product.name,
        product.name,  # Boost title weight
        product.category.name,
        product.sub_category,
        product.sub_category,
        product.search_keywords,
        product.subtitle,
        product.description,
        product.materials,
        product.badge,
    ])
    return _tokenize(combined)


def _compute_tfidf_vectors(products: list[Product]) -> dict[int, dict[str, float]]:
    docs = {p.id: _product_tokens(p) for p in products}
    n_docs = max(len(products), 1)
    df = Counter()
    for tokens in docs.values():
        df.update(set(tokens))

    vectors: dict[int, dict[str, float]] = {}
    for pid, tokens in docs.items():
        tf = Counter(tokens)
        total = max(len(tokens), 1)
        vec = {}
        for term, count in tf.items():
            idf = math.log((n_docs + 1) / (df[term] + 1)) + 1.0
            vec[term] = (count / total) * idf
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors[pid] = {k: v / norm for k, v in vec.items()}
    return vectors


def _cosine_sim(v1: dict[str, float], v2: dict[str, float]) -> float:
    if len(v1) > len(v2):
        v1, v2 = v2, v1
    return sum(val * v2.get(term, 0.0) for term, val in v1.items())


def _co_purchased_counts(seed_ids: list[int]) -> Counter:
    if not seed_ids:
        return Counter()
    order_ids = list(
        OrderItem.objects.filter(product_id__in=seed_ids)
        .values_list('order_id', flat=True)
        .distinct()
    )
    if not order_ids:
        return Counter()
    co_items = (
        OrderItem.objects.filter(order_id__in=order_ids)
        .exclude(product_id__in=seed_ids)
        .exclude(product_id__isnull=True)
        .values_list('product_id', flat=True)
    )
    return Counter(co_items)


def get_related_ai_recommendations(product: Product, limit: int = 4) -> list[dict]:
    """Recommend products using TF-IDF similarity, co-purchase graph, and category synergy."""
    candidates = list(
        Product.objects.filter(is_active=True, stock__gt=0)
        .select_related('category', 'brand', 'seller')
        .annotate(avg_rating=Avg('reviews__rating'), rev_count=Count('reviews'))
    )
    if len(candidates) <= 1:
        return []

    vectors = _compute_tfidf_vectors(candidates)
    target_vec = vectors.get(product.id, {})
    co_counts = _co_purchased_counts([product.id])
    max_co = max(co_counts.values(), default=1)

    scored = []
    for cand in candidates:
        if cand.id == product.id:
            continue
        sim = _cosine_sim(target_vec, vectors.get(cand.id, {}))
        co_score = co_counts.get(cand.id, 0) / max_co if co_counts.get(cand.id) else 0.0
        cat_bonus = 0.12 if cand.category_id == product.category_id else 0.04
        price_ratio = min(float(cand.price), float(product.price)) / max(float(cand.price), float(product.price), 1.0)
        rating_bonus = ((cand.avg_rating or 4.5) / 5.0) * 0.08

        score = (sim * 0.58) + (co_score * 0.22) + cat_bonus + (price_ratio * 0.08) + rating_bonus

        if co_score > 0:
            reason = 'Frequently bought together'
        elif cand.category_id == product.category_id:
            reason = f'Similar in {cand.category.name}'
        else:
            reason = 'AI cross-category pairing'

        match_pct = min(98, max(72, int(68 + score * 45)))
        scored.append({'product': cand, 'score': score, 'match_pct': match_pct, 'reason': reason})

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:limit]


def get_personalized_recommendations(request, cart_product_ids: list[int] | None = None, limit: int = 4) -> list[dict]:
    """Build personalized AI recommendations from viewed history, cart items, and user orders."""
    viewed_ids = [int(x) for x in request.session.get('viewed_products', []) if str(x).isdigit()]
    cart_ids = list(cart_product_ids or [])

    order_product_ids: list[int] = []
    if request.user.is_authenticated:
        order_product_ids = list(
            OrderItem.objects.filter(order__user=request.user, product_id__isnull=False)
            .values_list('product_id', flat=True)[:10]
        )

    seed_ids = list(dict.fromkeys(cart_ids + viewed_ids + order_product_ids))

    candidates = list(
        Product.objects.filter(is_active=True, stock__gt=0)
        .select_related('category', 'brand', 'seller')
        .annotate(
            avg_rating=Avg('reviews__rating'),
            rev_count=Count('reviews', distinct=True),
            order_cnt=Count('order_items', distinct=True),
        )
    )
    if not candidates:
        return []

    if not seed_ids:
        # Cold-start AI curation: high-rated featured & diverse department picks
        ranked = sorted(
            candidates,
            key=lambda p: ((1 if p.is_featured else 0), p.avg_rating or 4.6, p.order_cnt),
            reverse=True,
        )
        seen_cats = set()
        diverse = []
        for p in ranked:
            if p.category_id not in seen_cats:
                diverse.append({
                    'product': p,
                    'match_pct': 94 - len(diverse) * 2,
                    'reason': f'Top-rated in {p.category.name}',
                })
                seen_cats.add(p.category_id)
            if len(diverse) >= limit:
                break
        return diverse

    vectors = _compute_tfidf_vectors(candidates)
    co_counts = _co_purchased_counts(seed_ids)
    max_co = max(co_counts.values(), default=1)
    product_by_id = {p.id: p for p in candidates}
    seed_categories = {product_by_id[sid].category_id for sid in seed_ids if sid in product_by_id}

    exclude_ids = set(cart_ids)
    scored = []
    for cand in candidates:
        if cand.id in exclude_ids:
            continue
        cand_vec = vectors.get(cand.id, {})
        sims = [_cosine_sim(cand_vec, vectors.get(sid, {})) for sid in seed_ids if sid in vectors]
        best_sim = max(sims, default=0.0)
        co_score = co_counts.get(cand.id, 0) / max_co if co_counts.get(cand.id) else 0.0
        cat_match = 0.16 if cand.category_id in seed_categories else 0.0
        pop_bonus = min(0.10, (cand.order_cnt or 0) * 0.02) + ((cand.avg_rating or 4.5) / 5.0) * 0.08
        score = (best_sim * 0.55) + (co_score * 0.25) + cat_match + pop_bonus

        if cand.id in co_counts:
            reason = 'Pairs with items in your activity'
        elif cand.category_id in seed_categories:
            reason = f'Based on your interest in {cand.category.name}'
        else:
            reason = 'AI Smart Match for your profile'

        match_pct = min(99, max(74, int(70 + score * 42)))
        scored.append({'product': cand, 'score': score, 'match_pct': match_pct, 'reason': reason})

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:limit]


def get_cart_companion_recommendations(cart_product_ids: list[int], amount_to_free_shipping: float = 0.0, limit: int = 4) -> list[dict]:
    """Recommend complementary items for the cart, prioritizing free-shipping unlocks."""
    candidates = list(
        Product.objects.filter(is_active=True, stock__gt=0)
        .exclude(id__in=cart_product_ids)
        .select_related('category', 'brand', 'seller')
        .annotate(avg_rating=Avg('reviews__rating'), rev_count=Count('reviews'))
    )
    if not candidates:
        return []

    all_products = list(Product.objects.filter(is_active=True).select_related('category', 'brand'))
    vectors = _compute_tfidf_vectors(all_products)
    co_counts = _co_purchased_counts(cart_product_ids)
    max_co = max(co_counts.values(), default=1)

    scored = []
    for cand in candidates:
        cand_vec = vectors.get(cand.id, {})
        best_sim = max((_cosine_sim(cand_vec, vectors.get(cid, {})) for cid in cart_product_ids), default=0.0)
        co_score = co_counts.get(cand.id, 0) / max_co if co_counts.get(cand.id) else 0.0
        shipping_boost = 0.0
        reason = 'AI Bag Companion'
        if amount_to_free_shipping > 0 and float(cand.price) >= amount_to_free_shipping and float(cand.price) <= amount_to_free_shipping * 2.5:
            shipping_boost = 0.28
            reason = 'Unlocks complimentary shipping'
        elif co_score > 0:
            reason = 'Often added alongside your bag'
        elif best_sim > 0.15:
            reason = f'Complements your {cand.category.name} pick'

        score = (best_sim * 0.45) + (co_score * 0.25) + shipping_boost + (0.08 if cand.is_featured else 0.0)
        scored.append({
            'product': cand,
            'score': score,
            'match_pct': min(98, max(76, int(72 + score * 40))),
            'reason': reason,
        })

    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:limit]


def ai_intent_recommend(prompt: str, category_slug: str = '', limit: int = 6) -> dict:
    """Parse a natural-language shopping request (including budget) and return ranked AI matches."""
    clean_prompt = (prompt or '').strip()
    tokens = _tokenize(clean_prompt)

    # Extract natural budget like "under 5000", "below ₹10,000", "within 3000"
    max_budget = None
    budget_match = re.search(
        r'(?:under|below|within|less than|upto|up to|max)\s*(?:rs\.?|inr|₹)?\s*([\d,]+)',
        clean_prompt.lower(),
    )
    if budget_match:
        try:
            max_budget = float(budget_match.group(1).replace(',', ''))
        except ValueError:
            max_budget = None

    # Expand query tokens with domain synonyms
    expanded = set(tokens)
    for tok in tokens:
        expanded.update(INTENT_SYNONYMS.get(tok, []))

    qs = Product.objects.filter(is_active=True, stock__gt=0).select_related('category', 'brand', 'seller')
    if category_slug:
        qs = qs.filter(category__slug=category_slug)

    products = list(qs.annotate(avg_rating=Avg('reviews__rating'), rev_count=Count('reviews')))
    if not products:
        return {'results': [], 'max_budget': max_budget, 'expanded_terms': sorted(expanded)}

    scored = []
    for p in products:
        if max_budget is not None and float(p.price) > max_budget:
            continue

        p_tokens = set(_product_tokens(p))
        direct_hits = set(tokens) & p_tokens
        synonym_hits = expanded & p_tokens
        cat_tokens = set(_tokenize(p.category.name))
        cat_hits = expanded & cat_tokens

        raw_overlap = (len(direct_hits) * 2.2) + (len(synonym_hits) * 1.0) + (len(cat_hits) * 1.5)
        if tokens and raw_overlap == 0:
            continue

        rating_boost = (p.avg_rating or 4.5) / 10.0
        score = raw_overlap + rating_boost + (0.2 if p.is_featured else 0.0)
        matched_keywords = sorted(direct_hits or synonym_hits)[:3]

        if matched_keywords:
            reason = f"Matches {', '.join(matched_keywords)}"
        else:
            reason = f"Featured in {p.category.name}"
        if max_budget is not None:
            reason += f" & within ₹{int(max_budget):,}"

        match_pct = min(99, max(75, int(74 + min(raw_overlap, 6) * 4)))
        scored.append({
            'product': p,
            'score': score,
            'match_pct': match_pct,
            'reason': reason,
        })

    # Fallback if strict query had zero keyword hits but budget or general browse exists
    if not scored and max_budget is not None:
        for p in products:
            if float(p.price) <= max_budget:
                scored.append({
                    'product': p,
                    'score': float(p.price) / max(max_budget, 1.0),
                    'match_pct': 82,
                    'reason': f"Within your ₹{int(max_budget):,} budget",
                })

    scored.sort(key=lambda x: x['score'], reverse=True)
    return {
        'results': scored[:limit],
        'max_budget': max_budget,
        'expanded_terms': sorted(expanded),
    }
