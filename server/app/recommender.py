"""Content-Based Sock Recommender (PostgreSQL + Redis + scikit-learn).

Scores socks using:
  1. TF-IDF + Cosine Similarity over product tags (weighted by purchase recency & quantity)
  2. Log-Price Gaussian Kernel (price bell curve centered on the user's usual spend)
  3. Popularity fallback for guests / users with no purchase history
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from .enums.orderStatus import OrderStatus
from .models.product import Product
from .models.transaction import Transaction
from .models.transactionProduct import TransactionProduct
from .utils import redis as redis_utils, s3 as s3_utils
from .utils.logger import logger

MODEL_CACHE_KEY = "rec:model:v1"
USER_CACHE_PREFIX = "rec:user:"
MODEL_TTL, USER_TTL = 900, 300
DECAY_LAMBDA = math.log(2.0) / 90.0  # 90-day half-life


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _redis_get(key: str) -> Optional[Any]:
    try:
        raw = redis_utils.redis_client.get(key) if redis_utils.redis_client else None
        return json.loads(raw) if raw else None
    except Exception as exc:
        logger.warning(f"Redis get failed for '{key}': {exc}")
        return None


def _redis_set(key: str, value: Any, ttl: int) -> None:
    try:
        if redis_utils.redis_client:
            redis_utils.redis_client.setex(key, ttl, json.dumps(value))
    except Exception as exc:
        logger.warning(f"Redis set failed for '{key}': {exc}")


def invalidate_recommendation_caches(user_id: Optional[str] = None, invalidate_model: bool = True) -> None:
    try:
        client = redis_utils.redis_client
        if not client:
            return
        keys: List[str] = []
        if invalidate_model:
            keys.append(MODEL_CACHE_KEY)
            keys.extend(client.scan_iter(match=f"{USER_CACHE_PREFIX}*"))
        elif user_id:
            keys.extend([f"{USER_CACHE_PREFIX}{user_id}", f"{USER_CACHE_PREFIX}guest"])
        if keys:
            client.delete(*set(keys))
    except Exception as exc:
        logger.warning(f"Redis invalidation error: {exc}")


# ---------------------------------------------------------------------------
# TF-IDF Model Builder (Cached in Redis)
# ---------------------------------------------------------------------------

def build_model_state(db: Session) -> Dict[str, Any]:
    rows: List[Product] = db.query(Product).order_by(Product.product_id).all()
    if not rows:
        return {"empty": True}

    products = [p.to_dict() for p in rows]
    pid_to_idx = {p["product_id"]: i for i, p in enumerate(products)}

    docs = [
        " ".join(
            [t.strip().lower() for t in p["tags"] if t and t.strip()]
            + [f"cat:{p['category'].lower()}"]
        )
        for p in products
    ]
    vectorizer = TfidfVectorizer(lowercase=True, token_pattern=r"[^\s]+")
    tfidf_mat = vectorizer.fit_transform(docs).toarray()

    # Aggregate purchase counts in SQL for guest / cold-start fallback
    pop = np.zeros(len(products), dtype=float)
    pop_rows = (
        db.query(TransactionProduct.product_id, func.sum(TransactionProduct.quantity))
        .join(Transaction, Transaction.transaction_id == TransactionProduct.transaction_id)
        .filter(Transaction.order_status != OrderStatus.CANCELED)
        .group_by(TransactionProduct.product_id)
        .all()
    )
    for pid, qty_sum in pop_rows:
        idx = pid_to_idx.get(pid)
        if idx is not None and qty_sum:
            pop[idx] = float(qty_sum)

    return {
        "empty": False,
        "products": products,
        "vocab": vectorizer.get_feature_names_out().tolist(),
        "tfidf": np.round(tfidf_mat, 5).tolist(),
        "popularity": pop.tolist(),
    }


def _get_or_build_model(db: Session) -> Dict[str, Any]:
    cached = _redis_get(MODEL_CACHE_KEY)
    if cached and not cached.get("empty"):
        return cached
    state = build_model_state(db)
    if not state.get("empty"):
        _redis_set(MODEL_CACHE_KEY, state, MODEL_TTL)
    return state


def _get_ranked_catalog(
    user_id: Optional[str],
    db: Session,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Compute (or fetch from Redis) the full ranked catalog for a user (in-stock first)."""
    cache_key = f"{USER_CACHE_PREFIX}{user_id or 'guest'}"
    cached = _redis_get(cache_key)
    if cached is not None:
        return cached

    model = _get_or_build_model(db)
    if model.get("empty"):
        return []

    now = now or datetime.now(timezone.utc)
    products = model["products"]
    pid_to_idx = {p["product_id"]: i for i, p in enumerate(products)}
    tfidf = np.asarray(model["tfidf"], dtype=float)
    log_prices = np.log(np.maximum(1.0, [p["price"] for p in products]))

    user_vec = np.zeros(len(products), dtype=float)
    lp_pairs: List[tuple] = []
    if user_id:
        txs = (
            db.query(Transaction)
            .filter(Transaction.user_id == user_id, Transaction.order_status != OrderStatus.CANCELED)
            .options(joinedload(Transaction.transaction_products))
            .all()
        )
        for tx in txs:
            age_days = max(0.0, (now - _as_utc(tx.purchase_time)).total_seconds() / 86400.0)
            decay = math.exp(-DECAY_LAMBDA * age_days)
            for tp in tx.transaction_products or []:
                idx = pid_to_idx.get(tp.product_id)
                if idx is None:
                    continue
                w = (1.0 + math.log(max(1, tp.quantity))) * decay
                user_vec[idx] += w
                lp_pairs.append((float(log_prices[idx]), w))

    has_history = bool(np.any(user_vec > 0))
    profile = np.zeros(tfidf.shape[1], dtype=float)

    if has_history:
        # 1. TF-IDF Cosine Similarity
        raw_profile = user_vec @ tfidf
        norm = float(np.linalg.norm(raw_profile))
        profile = raw_profile / norm if norm > 1e-12 else raw_profile
        tag_sim = tfidf @ profile

        # 2. Log-Price Bell Curve (Gaussian kernel around user's usual spend)
        total_w = sum(w for _, w in lp_pairs) or 1.0
        mu_p = sum(lp * w for lp, w in lp_pairs) / total_w
        sigma_p = math.sqrt(sum(w * (lp - mu_p) ** 2 for lp, w in lp_pairs) / total_w + 0.16)
        price_sim = np.exp(-((log_prices - mu_p) ** 2) / (2.0 * sigma_p * sigma_p))

        scores = 0.80 * tag_sim + 0.20 * price_sim
    else:
        pop = np.asarray(model["popularity"], dtype=float)
        scores = pop / float(pop.max()) if pop.max() > 0 else np.full(len(products), 0.5)

    # In-stock items ranked first, followed by out-of-stock items
    ordered = sorted(
        range(len(products)),
        key=lambda i: (not products[i]["in_stock"], -float(scores[i]), i),
    )

    vocab = model["vocab"]
    ranked: List[Dict[str, Any]] = []
    for i in ordered:
        reasons: List[str] = []
        if has_history:
            overlap = profile * tfidf[i]
            top_tags = [
                vocab[j].replace("-", " ").title()
                for j in np.argsort(overlap)[::-1]
                if overlap[j] > 0 and not vocab[j].startswith("cat:")
            ][:2]
            if top_tags:
                reasons.append(f"Matches your taste for {' & '.join(top_tags)}")
        if not reasons:
            reasons.append(f"Popular {products[i]['category']} pick")

        ranked.append({
            **products[i],
            "match_score": round(float(scores[i]) * 100.0, 1),
            "reasons": reasons,
        })

    _redis_set(cache_key, ranked, USER_TTL)
    return ranked


# ---------------------------------------------------------------------------
# Public Recommendation Entrypoints
# ---------------------------------------------------------------------------

def recommend_for_user(
    user_id: Optional[str],
    db: Session,
    limit: Optional[int] = 10,
    include_out_of_stock: bool = False,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    ranked = _get_ranked_catalog(user_id, db, now=now)
    items = ranked if include_out_of_stock else [p for p in ranked if p["in_stock"]]
    if limit is not None:
        items = items[:limit]
    return [{**item, "image": s3_utils.generate_presigned_get_url(item.get("image"))} for item in items]


def recommend_ids_for_user(
    user_id: Optional[str],
    db: Session,
    include_out_of_stock: bool = True,
) -> List[int]:
    ranked = _get_ranked_catalog(user_id, db)
    items = ranked if include_out_of_stock else [p for p in ranked if p["in_stock"]]
    return [item["product_id"] for item in items]
