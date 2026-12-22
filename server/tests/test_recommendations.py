import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

# IMPORTANT: tests.helpers MUST be imported before any `app.*` or `scripts.*` module
# so ephemeral Testcontainers env vars are set before SQLAlchemy/Redis/S3 initialize.
from tests.helpers import (
    ADMIN_TOKEN,
    OTHER_USER_TOKEN,
    USER_TOKEN,
    BaseRouteTestCase,
    Category,
    OrderStatus,
    SessionLocal,
    Size,
    make_product,
    make_transaction,
    make_transaction_product,
    make_user,
    redis_utils,
)
from app.recommender import (
    MODEL_CACHE_KEY,
    USER_CACHE_PREFIX,
    build_model_state,
    recommend_for_user,
)
from scripts.populate_data import IMAGE_SOURCES, SEED_PRODUCTS


class TestSeedCatalogIntegrity(unittest.TestCase):
    def test_seed_catalog_has_150_unique_accurately_tagged_socks(self):
        self.assertEqual(len(SEED_PRODUCTS), 150)

        names = [p[0] for p in SEED_PRODUCTS]
        self.assertEqual(len(set(names)), 150, "Every seeded sock must have a unique name")

        by_cat = {}
        for name, desc, price, in_stock, cat, sizes, img_key, tags in SEED_PRODUCTS:
            by_cat[cat] = by_cat.get(cat, 0) + 1
            self.assertGreater(price, 0)
            self.assertTrue(sizes, f"{name} must have sizes")
            self.assertIn(img_key, IMAGE_SOURCES, f"{name} uses unknown image key {img_key}")
            self.assertGreaterEqual(len(tags), 6, f"{name} must have at least 6 tags")
            self.assertEqual(len(tags), len(set(tags)), f"{name} has duplicate tags: {tags}")

        for cat in Category:
            self.assertGreaterEqual(by_cat.get(cat, 0), 35, f"Category {cat} should be well-represented")


class TestRecommenderEngine(BaseRouteTestCase):
    def _run_with_db(self, fn):
        db = SessionLocal()
        try:
            return fn(db)
        finally:
            db.close()

    def test_empty_catalog_returns_empty_results(self):
        state = self._run_with_db(build_model_state)
        self.assertTrue(state["empty"])
        self.assertEqual(self._run_with_db(lambda db: recommend_for_user(None, db, limit=5)), [])

    def test_tfidf_weights_rare_tags_higher_than_common_tags(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, name="Bought Sock", price=20.0, category=Category.CASUAL, tags=["cotton", "cashmere"]),
            make_product(product_id=2, name="Rare Match", price=20.0, category=Category.CASUAL, tags=["cashmere", "ribbed"]),
            make_product(product_id=3, name="Common Match", price=20.0, category=Category.CASUAL, tags=["cotton", "striped"]),
            make_product(product_id=4, name="Cotton Filler A", price=20.0, category=Category.CASUAL, tags=["cotton", "solid"]),
            make_product(product_id=5, name="Cotton Filler B", price=20.0, category=Category.CASUAL, tags=["cotton", "ankle"]),
            make_product(product_id=6, name="Cotton Filler C", price=20.0, category=Category.CASUAL, tags=["cotton", "crew"]),
            make_transaction(transaction_id=1, user_id="auth0|user-1", total_price=20.0, order_status=OrderStatus.COMPLETED),
            make_transaction_product(transaction_id=1, product_id=1, quantity=1, size=Size.MEDIUM),
        )

        recs = self._run_with_db(lambda db: recommend_for_user("auth0|user-1", db, limit=6))
        scores = {r["product_id"]: r["match_score"] for r in recs}

        self.assertGreater(scores[2], scores[3], "Rare tag 'cashmere' must outscore common tag 'cotton'")
        rare_rec = next(r for r in recs if r["product_id"] == 2)
        self.assertIn("Cashmere", rare_rec["reasons"][0])

    def test_price_bell_curve_prefers_socks_near_user_spend(self):
        shared_tags = ["merino-wool", "crew", "hiking", "cushioned"]
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, name="Bought $15", price=15.0, category=Category.SPORTS, tags=shared_tags),
            make_product(product_id=2, name="Near $16", price=16.0, category=Category.SPORTS, tags=shared_tags),
            make_product(product_id=3, name="Mid $28", price=28.0, category=Category.SPORTS, tags=shared_tags),
            make_product(product_id=4, name="Luxury $60", price=60.0, category=Category.SPORTS, tags=shared_tags),
            make_transaction(transaction_id=1, user_id="auth0|user-1", total_price=15.0, order_status=OrderStatus.COMPLETED),
            make_transaction_product(transaction_id=1, product_id=1, quantity=1, size=Size.LARGE),
        )

        recs = self._run_with_db(lambda db: recommend_for_user("auth0|user-1", db, limit=4))
        scores = {r["product_id"]: r["match_score"] for r in recs}

        self.assertGreater(scores[2], scores[3])
        self.assertGreater(scores[3], scores[4])

    def test_recency_decay_prioritizes_recent_purchases_over_old_ones(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, name="Old Winter", price=20.0, category=Category.WINTER, tags=["alpaca", "thermal", "ski-snow", "winter"]),
            make_product(product_id=2, name="Recent Sports", price=20.0, category=Category.SPORTS, tags=["nylon-blend", "running", "anti-blister", "summer"]),
            make_product(product_id=3, name="Candidate Winter", price=20.0, category=Category.WINTER, tags=["alpaca", "thermal", "ski-snow", "winter"]),
            make_product(product_id=4, name="Candidate Sports", price=20.0, category=Category.SPORTS, tags=["nylon-blend", "running", "anti-blister", "summer"]),
            make_transaction(
                transaction_id=1,
                user_id="auth0|user-1",
                total_price=20.0,
                purchase_time=(now - timedelta(days=300)).isoformat(),
                order_status=OrderStatus.COMPLETED,
            ),
            make_transaction_product(transaction_id=1, product_id=1, quantity=1, size=Size.MEDIUM),
            make_transaction(
                transaction_id=2,
                user_id="auth0|user-1",
                total_price=20.0,
                purchase_time=(now - timedelta(days=1)).isoformat(),
                order_status=OrderStatus.COMPLETED,
            ),
            make_transaction_product(transaction_id=2, product_id=2, quantity=1, size=Size.MEDIUM),
        )

        recs = self._run_with_db(lambda db: recommend_for_user("auth0|user-1", db, limit=4, now=now))
        scores = {r["product_id"]: r["match_score"] for r in recs}

        self.assertGreater(scores[4], scores[3], "Recent Sports order must outweigh 300-day-old Winter order")

    def test_quantity_weighting_favors_higher_quantity_purchases(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, name="Bought Formal", price=20.0, category=Category.FORMAL, tags=["silk-blend", "black-tie", "office", "over-the-calf"]),
            make_product(product_id=2, name="Bought Casual", price=20.0, category=Category.CASUAL, tags=["linen", "novelty", "everyday", "no-show"]),
            make_product(product_id=3, name="Candidate Formal", price=20.0, category=Category.FORMAL, tags=["silk-blend", "black-tie", "office", "over-the-calf"]),
            make_product(product_id=4, name="Candidate Casual", price=20.0, category=Category.CASUAL, tags=["linen", "novelty", "everyday", "no-show"]),
            make_transaction(transaction_id=1, user_id="auth0|user-1", total_price=120.0, purchase_time=now.isoformat(), order_status=OrderStatus.COMPLETED),
            make_transaction_product(transaction_id=1, product_id=1, quantity=5, size=Size.MEDIUM),
            make_transaction_product(transaction_id=1, product_id=2, quantity=1, size=Size.MEDIUM),
        )

        recs = self._run_with_db(lambda db: recommend_for_user("auth0|user-1", db, limit=4, now=now))
        scores = {r["product_id"]: r["match_score"] for r in recs}

        self.assertGreater(scores[3], scores[4], "5 pairs of Formal must outweigh 1 pair of Casual")

    def test_canceled_orders_are_ignored_for_personalization_and_popularity(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_user(user_id="auth0|user-2", username="bob"),
            make_product(product_id=1, name="Canceled Winter", price=30.0, category=Category.WINTER, tags=["cashmere", "winter", "thermal"]),
            make_product(product_id=2, name="Completed Sports", price=15.0, category=Category.SPORTS, tags=["nylon-blend", "running", "summer"]),
            make_transaction(transaction_id=1, user_id="auth0|user-1", total_price=300.0, order_status=OrderStatus.CANCELED),
            make_transaction_product(transaction_id=1, product_id=1, quantity=10, size=Size.MEDIUM),
            make_transaction(transaction_id=2, user_id="auth0|user-2", total_price=30.0, order_status=OrderStatus.COMPLETED),
            make_transaction_product(transaction_id=2, product_id=2, quantity=2, size=Size.MEDIUM),
        )

        alice_recs = self._run_with_db(lambda db: recommend_for_user("auth0|user-1", db, limit=2))
        self.assertEqual(alice_recs[0]["product_id"], 2)
        self.assertEqual(alice_recs[0]["reasons"], ["Popular Sports pick"])

        guest_recs = self._run_with_db(lambda db: recommend_for_user(None, db, limit=2))
        self.assertEqual(guest_recs[0]["product_id"], 2)

    def test_guest_popularity_ranks_by_total_purchased_quantity(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, name="Low Sales", price=10.0, category=Category.CASUAL, tags=["cotton"]),
            make_product(product_id=2, name="Top Seller", price=12.0, category=Category.SPORTS, tags=["running"]),
            make_product(product_id=3, name="Mid Seller", price=14.0, category=Category.FORMAL, tags=["office"]),
            make_transaction(transaction_id=1, user_id="auth0|user-1", total_price=100.0, order_status=OrderStatus.COMPLETED),
            make_transaction_product(transaction_id=1, product_id=1, quantity=1, size=Size.MEDIUM),
            make_transaction_product(transaction_id=1, product_id=2, quantity=8, size=Size.MEDIUM),
            make_transaction_product(transaction_id=1, product_id=3, quantity=3, size=Size.MEDIUM),
        )

        recs = self._run_with_db(lambda db: recommend_for_user(None, db, limit=3))
        self.assertEqual([r["product_id"] for r in recs], [2, 3, 1])
        self.assertEqual(recs[0]["match_score"], 100.0)

    def test_gracefully_falls_back_to_postgres_when_redis_is_unavailable(self):
        self.seed(
            make_product(product_id=1, name="Cotton Crew", price=10.0, category=Category.CASUAL, tags=["cotton", "crew"]),
            make_product(product_id=2, name="Wool Crew", price=20.0, category=Category.WINTER, tags=["merino-wool", "winter"]),
        )

        with patch.object(redis_utils, "redis_client", None):
            recs = self._run_with_db(lambda db: recommend_for_user(None, db, limit=2))

        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["match_score"], 50.0)


class TestRecommendationsRoutes(BaseRouteTestCase):
    def _seed_diverse_catalog(self):
        self.seed(
            make_product(
                product_id=1,
                name="Marathon Anti-Blister Ankle",
                price=16.0,
                in_stock=True,
                category=Category.SPORTS,
                sizes=[Size.MEDIUM, Size.LARGE],
                image="products/p1.jpg",
                tags=["nylon-blend", "ankle", "solid", "black", "running", "anti-blister", "moisture-wicking", "summer"],
            ),
            make_product(
                product_id=2,
                name="Sprint Race No-Show",
                price=15.0,
                in_stock=True,
                category=Category.SPORTS,
                sizes=[Size.MEDIUM, Size.LARGE],
                image="products/p2.jpg",
                tags=["nylon-blend", "no-show", "colorblock", "bright-bold", "running", "anti-blister", "moisture-wicking", "summer"],
            ),
            make_product(
                product_id=3,
                name="Trail Merino Running Crew",
                price=19.0,
                in_stock=True,
                category=Category.SPORTS,
                sizes=[Size.LARGE, Size.EXTRA_LARGE],
                image="products/p3.jpg",
                tags=["merino-wool", "crew", "heathered", "navy", "running", "moisture-wicking", "arch-support", "all-season"],
            ),
            make_product(
                product_id=4,
                name="Fireside Luxury Cashmere Crew",
                price=42.0,
                in_stock=True,
                category=Category.WINTER,
                sizes=[Size.SMALL],
                image="products/p4.jpg",
                tags=["cashmere", "crew", "ribbed", "pastel", "lounging", "thermal", "winter"],
            ),
            make_product(
                product_id=5,
                name="Black-Tie Silk Tuxedo OTC",
                price=36.0,
                in_stock=True,
                category=Category.FORMAL,
                sizes=[Size.SMALL, Size.MEDIUM],
                image="products/p5.jpg",
                tags=["silk-blend", "over-the-calf", "solid", "black", "black-tie", "seamless-toe", "all-season"],
            ),
            make_product(
                product_id=6,
                name="Out of Stock Runner",
                price=14.0,
                in_stock=False,
                category=Category.SPORTS,
                sizes=[Size.LARGE],
                image="products/p6.jpg",
                tags=["nylon-blend", "ankle", "running", "moisture-wicking", "anti-blister", "summer"],
            ),
        )

    def test_guest_gets_in_stock_recommendations_and_caches_single_key(self):
        self._seed_diverse_catalog()

        res = self.client.get("/recommendations/me?limit=4")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 4)
        for item in body:
            self.assertTrue(item["in_stock"])
            self.assertGreater(item["match_score"], 0)
            self.assertTrue(item["reasons"])
            self.assert_presigned_get_url(item["image"], f"products/p{item['product_id']}.jpg")

        self.assertIsNotNone(self.redis.get(MODEL_CACHE_KEY))
        self.assertIsNotNone(self.redis.get(f"{USER_CACHE_PREFIX}guest"))

    def test_invalid_auth_cookie_falls_back_gracefully_to_guest(self):
        self._seed_diverse_catalog()
        self.set_auth_cookie("not-a-valid-token")

        res = self.client.get("/recommendations/me?limit=3")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 3)

    def test_include_out_of_stock_and_ids_endpoint_share_same_ranking(self):
        self._seed_diverse_catalog()

        full_res = self.client.get("/recommendations/me?include_out_of_stock=true")
        ids_res = self.client.get("/recommendations/me/ids")

        self.assertEqual(full_res.status_code, 200)
        self.assertEqual(ids_res.status_code, 200)
        full_ids = [item["product_id"] for item in full_res.json()]
        self.assertEqual(len(full_ids), 6)
        self.assertEqual(full_ids[-1], 6)
        self.assertEqual(ids_res.json(), full_ids)

        in_stock_ids_res = self.client.get("/recommendations/me/ids?include_out_of_stock=false")
        self.assertEqual(in_stock_ids_res.status_code, 200)
        self.assertNotIn(6, in_stock_ids_res.json())

    def test_personalized_ranking_uses_tfidf_tags_and_price_bell_curve(self):
        self._seed_diverse_catalog()
        now = datetime.now(timezone.utc)

        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(
                transaction_id=1,
                user_id="auth0|user-1",
                total_price=32.0,
                purchase_time=(now - timedelta(days=5)).isoformat(),
                order_status=OrderStatus.COMPLETED,
            ),
            make_transaction_product(transaction_id=1, product_id=1, quantity=2, size=Size.LARGE),
        )

        self.set_auth_cookie(USER_TOKEN)
        res = self.client.get("/recommendations/me?limit=5")

        self.assertEqual(res.status_code, 200)
        ranked_ids = [item["product_id"] for item in res.json()]

        self.assertEqual(set(ranked_ids[:3]), {1, 2, 3})
        self.assertLess(ranked_ids.index(2), ranked_ids.index(4))
        self.assertLess(ranked_ids.index(3), ranked_ids.index(5))

    def test_serves_from_single_redis_user_cache_and_presigns_image_urls(self):
        cached_item = {
            **make_product(product_id=9, name="Cached Pick", image="products/cached.jpg", tags=["cotton"]).to_dict(),
            "match_score": 88.5,
            "reasons": ["Matches your taste for Cotton"],
        }
        self.redis.setex(f"{USER_CACHE_PREFIX}guest", 300, json.dumps([cached_item]))

        res = self.client.get("/recommendations/me?limit=1")
        ids_res = self.client.get("/recommendations/me/ids")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["name"], "Cached Pick")
        self.assertEqual(body[0]["match_score"], 88.5)
        self.assert_presigned_get_url(body[0]["image"], "products/cached.jpg")
        self.assertEqual(ids_res.json(), [9])

    def test_scoped_cache_invalidation_for_transactions_and_full_invalidation_for_products(self):
        self._seed_diverse_catalog()
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_user(user_id="auth0|user-2", username="bob"),
        )

        # Warm caches for both Alice and Bob
        self.set_auth_cookie(USER_TOKEN)
        self.assertEqual(self.client.get("/recommendations/me?limit=3").status_code, 200)
        self.set_auth_cookie(OTHER_USER_TOKEN)
        self.assertEqual(self.client.get("/recommendations/me?limit=3").status_code, 200)

        self.assertIsNotNone(self.redis.get(MODEL_CACHE_KEY))
        self.assertIsNotNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-1"))
        self.assertIsNotNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-2"))

        # 1. Alice places an order -> invalidates Alice's cache only; TF-IDF model & Bob's cache stay warm!
        self.set_auth_cookie(USER_TOKEN)
        tx_res = self.client.post("/transaction", json={"user_id": "auth0|user-1", "total_price": 16.0})
        self.assertEqual(tx_res.status_code, 200)
        tx_id = tx_res.json()["transaction_id"]
        self.assertIsNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-1"))
        self.assertIsNotNone(self.redis.get(MODEL_CACHE_KEY))
        self.assertIsNotNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-2"))

        # 2. Alice adds a line item -> again invalidates only Alice's cache
        self.client.get("/recommendations/me?limit=3")
        tp_res = self.client.post(f"/transaction/{tx_id}/product", json={"product_id": 4, "quantity": 1, "size": "S"})
        self.assertEqual(tp_res.status_code, 200)
        self.assertIsNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-1"))
        self.assertIsNotNone(self.redis.get(MODEL_CACHE_KEY))
        self.assertIsNotNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-2"))

        # 3. Admin updates product tags -> invalidates TF-IDF model AND all user caches
        self.client.get("/recommendations/me?limit=3")
        self.set_auth_cookie(ADMIN_TOKEN)
        upd_res = self.client.put("/product/1", json={"tags": ["cotton", "crew", "everyday"]})
        self.assertEqual(upd_res.status_code, 200)
        self.assertIsNone(self.redis.get(MODEL_CACHE_KEY))
        self.assertIsNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-1"))
        self.assertIsNone(self.redis.get(f"{USER_CACHE_PREFIX}auth0|user-2"))

        # 4. Admin deletes product -> invalidates model cache
        self.client.get("/recommendations/me?limit=3")
        del_res = self.client.delete("/product/6")
        self.assertEqual(del_res.status_code, 204)
        self.assertIsNone(self.redis.get(MODEL_CACHE_KEY))

    def test_query_param_validation_on_recommendations_routes(self):
        self._seed_diverse_catalog()
        self.assertEqual(self.client.get("/recommendations/me?limit=0").status_code, 422)
        self.assertEqual(self.client.get("/recommendations/me?limit=999").status_code, 422)

    def test_different_users_receive_distinct_personalized_rankings(self):
        self._seed_diverse_catalog()
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_user(user_id="auth0|user-2", username="bob"),
            make_transaction(transaction_id=1, user_id="auth0|user-1", total_price=16.0, order_status=OrderStatus.COMPLETED),
            make_transaction_product(transaction_id=1, product_id=1, quantity=1, size=Size.LARGE),
            make_transaction(transaction_id=2, user_id="auth0|user-2", total_price=42.0, order_status=OrderStatus.COMPLETED),
            make_transaction_product(transaction_id=2, product_id=4, quantity=1, size=Size.SMALL),
        )

        self.set_auth_cookie(USER_TOKEN)
        alice_top = self.client.get("/recommendations/me?limit=2").json()[0]["product_id"]

        self.set_auth_cookie(OTHER_USER_TOKEN)
        bob_top = self.client.get("/recommendations/me?limit=2").json()[0]["product_id"]

        self.assertIn(alice_top, (1, 2))
        self.assertEqual(bob_top, 4)


if __name__ == "__main__":
    unittest.main()
