import json
import unittest

import requests

from tests.helpers import (
    ADMIN_TOKEN,
    USER_TOKEN,
    BaseRouteTestCase,
    Category,
    Product,
    Size,
    make_product,
    make_transaction,
    make_transaction_product,
    make_user,
    s3_utils,
)


class TestPresignedUploadRoute(BaseRouteTestCase):
    def test_returns_200_with_working_presigned_upload_url_and_key_as_admin(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.post(
            "/product/presigned-upload",
            json={"content_type": "image/png"},
        )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["key"].startswith("products/"))
        self.assertTrue(body["key"].endswith(".png"))
        self.assertIn(body["key"], body["upload_url"])
        self.assertIn("X-Amz-Signature=", body["upload_url"])

        # Verify the presigned URL actually uploads to the ephemeral MinIO container
        put_res = requests.put(
            body["upload_url"],
            data=b"\x89PNG\r\n\x1a\nfake-png",
            headers={"Content-Type": "image/png"},
            timeout=5,
        )
        self.assertEqual(put_res.status_code, 200)
        self.assertTrue(self.s3_object_exists(body["key"]))

    def test_returns_400_for_unsupported_content_type(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.post(
            "/product/presigned-upload",
            json={"content_type": "application/pdf"},
        )

        self.assertEqual(res.status_code, 400)

    def test_returns_422_when_content_type_is_missing(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.post("/product/presigned-upload", json={})

        self.assertEqual(res.status_code, 422)

    def test_returns_403_for_authenticated_non_admin_user(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/product/presigned-upload",
            json={"content_type": "image/jpeg"},
        )

        self.assertEqual(res.status_code, 403)

    def test_returns_401_when_unauthenticated(self):
        res = self.client.post(
            "/product/presigned-upload",
            json={"content_type": "image/jpeg"},
        )

        self.assertEqual(res.status_code, 401)


class TestGetAllProductsRoute(BaseRouteTestCase):
    def test_returns_200_from_db_on_cache_miss_and_populates_redis_cache(self):
        self.seed(
            make_product(product_id=1, name="Wool Socks", image="products/p1.jpg"),
            make_product(product_id=2, name="Sport Socks", category=Category.SPORTS, image="products/p2.png"),
        )

        res = self.client.get("/products")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 2)
        self.assert_presigned_get_url(body[0]["image"], "products/p1.jpg")

        raw_cached = self.redis.get("all_products")
        self.assertIsNotNone(raw_cached)
        cached = json.loads(raw_cached)
        self.assertEqual(len(cached), 2)
        self.assertEqual(cached[0]["image"], "products/p1.jpg")

    def test_returns_200_from_redis_cache_on_cache_hit_without_querying_db(self):
        # Postgres products table is intentionally empty; Redis has the cached item
        cached_item = make_product(product_id=9, name="Cached Socks", image="products/cached.png").to_dict()
        self.redis.setex("all_products", 60, json.dumps([cached_item]))

        res = self.client.get("/products")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["name"], "Cached Socks")
        self.assert_presigned_get_url(body[0]["image"], "products/cached.png")

    def test_returns_404_when_no_products_exist(self):
        res = self.client.get("/products")

        self.assertEqual(res.status_code, 404)


class TestGetProductByIdRoute(BaseRouteTestCase):
    def test_returns_200_with_product_and_presigned_image_url(self):
        self.seed(
            make_product(product_id=7, name="Formal Socks", category=Category.FORMAL, image="products/formal.jpg")
        )

        res = self.client.get("/product/7")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["product_id"], 7)
        self.assertEqual(body["name"], "Formal Socks")
        self.assert_presigned_get_url(body["image"], "products/formal.jpg")

    def test_returns_404_when_product_does_not_exist(self):
        res = self.client.get("/product/999")

        self.assertEqual(res.status_code, 404)

    def test_returns_422_when_product_id_is_not_an_integer(self):
        res = self.client.get("/product/not-an-int")

        self.assertEqual(res.status_code, 422)


class TestSearchProductsRoute(BaseRouteTestCase):
    def test_returns_200_with_matching_products_and_populates_search_cache(self):
        self.seed(
            make_product(product_id=1, name="Cozy Wool Socks", image="products/wool.jpg"),
            make_product(product_id=2, name="Cotton Ankle Socks", image="products/cotton.jpg"),
        )

        res = self.client.get("/product/search/wool")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["name"], "Cozy Wool Socks")
        self.assert_presigned_get_url(body[0]["image"], "products/wool.jpg")
        self.assertIsNotNone(self.redis.get("search:wool"))

    def test_returns_200_from_cache_on_cache_hit_without_querying_db(self):
        # Postgres products table is intentionally empty; Redis has the cached search result
        cached_item = make_product(product_id=3, name="Cached Wool", image="products/cw.jpg").to_dict()
        self.redis.setex("search:wool", 60, json.dumps([cached_item]))

        res = self.client.get("/product/search/wool")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()[0]["name"], "Cached Wool")
        self.assert_presigned_get_url(res.json()[0]["image"], "products/cw.jpg")

    def test_returns_404_when_no_products_match_search_term(self):
        self.seed(make_product(product_id=1, name="Cotton Socks"))

        res = self.client.get("/product/search/silk")

        self.assertEqual(res.status_code, 404)


class TestCreateProductRoute(BaseRouteTestCase):
    def _valid_payload(self, **overrides):
        payload = {
            "name": "Striped Casual Socks",
            "description": "Soft cotton striped socks",
            "price": 14.5,
            "in_stock": True,
            "category": "Casual",
            "sizes": ["S", "M", "L"],
            "image": "/products/striped.png",
        }
        payload.update(overrides)
        return payload

    def test_returns_201_normalizes_image_invalidates_cache_and_presigns_url(self):
        self.redis.setex("all_products", 60, "[]")
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.post("/product", json=self._valid_payload())

        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertEqual(body["product_id"], 1)
        self.assertEqual(body["name"], "Striped Casual Socks")
        self.assert_presigned_get_url(body["image"], "products/striped.png")

        # Stored key has leading slash stripped and Redis cache was invalidated
        stored = self.all_rows(Product)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].image, "products/striped.png")
        self.assertEqual(stored[0].tags, [])
        self.assertIsNone(self.redis.get("all_products"))

    def test_returns_201_persists_and_returns_tags(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.post(
            "/product",
            json=self._valid_payload(tags=["cotton", "striped", "everyday"]),
        )

        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["tags"], ["cotton", "striped", "everyday"])
        self.assertEqual(self.all_rows(Product)[0].tags, ["cotton", "striped", "everyday"])

    def test_returns_400_when_image_is_empty_or_external_url(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res_empty = self.client.post("/product", json=self._valid_payload(image="   "))
        self.assertEqual(res_empty.status_code, 400)

        res_ext = self.client.post(
            "/product",
            json=self._valid_payload(image="https://external-site.com/img.png"),
        )
        self.assertEqual(res_ext.status_code, 400)

    def test_returns_422_when_required_fields_missing_or_enum_invalid(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res_missing = self.client.post("/product", json={"name": "Incomplete"})
        self.assertEqual(res_missing.status_code, 422)

        res_bad_enum = self.client.post(
            "/product",
            json=self._valid_payload(category="InvalidCategory"),
        )
        self.assertEqual(res_bad_enum.status_code, 422)

        res_bad_size = self.client.post(
            "/product",
            json=self._valid_payload(sizes=["XXL"]),
        )
        self.assertEqual(res_bad_size.status_code, 422)

    def test_returns_403_for_non_admin_user(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post("/product", json=self._valid_payload())

        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.all_rows(Product), [])

    def test_returns_401_when_unauthenticated(self):
        res = self.client.post("/product", json=self._valid_payload())

        self.assertEqual(res.status_code, 401)


class TestDeleteProductRoute(BaseRouteTestCase):
    def test_returns_204_deletes_product_removes_unused_s3_image_and_invalidates_cache(self):
        self.upload_s3_object("products/unique.jpg")
        self.seed(make_product(product_id=1, image="products/unique.jpg"))
        self.redis.setex("all_products", 60, "[]")
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.delete("/product/1")

        self.assertEqual(res.status_code, 204)
        self.assertEqual(self.all_rows(Product), [])
        self.assertFalse(self.s3_object_exists("products/unique.jpg"))
        self.assertIsNone(self.redis.get("all_products"))

    def test_does_not_delete_s3_image_when_another_product_still_references_it(self):
        self.upload_s3_object("products/shared.jpg")
        self.seed(
            make_product(product_id=1, image="products/shared.jpg"),
            make_product(product_id=2, image="products/shared.jpg"),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.delete("/product/1")

        self.assertEqual(res.status_code, 204)
        self.assertEqual([p.product_id for p in self.all_rows(Product)], [2])
        self.assertTrue(self.s3_object_exists("products/shared.jpg"))

    def test_returns_404_when_product_does_not_exist(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.delete("/product/404")

        self.assertEqual(res.status_code, 404)

    def test_returns_400_when_db_constraint_blocks_deletion(self):
        # Seed a real order referencing product 1 so Postgres enforces the FK constraint
        self.upload_s3_object("products/ordered.jpg")
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, image="products/ordered.jpg"),
            make_transaction(transaction_id=1, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=1, product_id=1),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.delete("/product/1")

        self.assertEqual(res.status_code, 400)
        self.assertEqual(len(self.all_rows(Product)), 1)
        self.assertTrue(self.s3_object_exists("products/ordered.jpg"))

    def test_returns_403_for_non_admin_user(self):
        self.seed(make_product(product_id=1))
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.delete("/product/1")

        self.assertEqual(res.status_code, 403)
        self.assertEqual(len(self.all_rows(Product)), 1)

    def test_returns_401_when_unauthenticated(self):
        self.seed(make_product(product_id=1))

        res = self.client.delete("/product/1")

        self.assertEqual(res.status_code, 401)


class TestUpdateProductRoute(BaseRouteTestCase):
    def test_returns_200_updates_provided_fields_invalidates_cache_and_presigns_url(self):
        self.upload_s3_object("products/keep.jpg")
        self.seed(
            make_product(
                product_id=1,
                name="Old Name",
                description="Old Desc",
                price=10.0,
                in_stock=True,
                category=Category.CASUAL,
                sizes=[Size.SMALL],
                image="products/keep.jpg",
                tags=["cotton", "crew"],
            )
        )
        self.redis.setex("all_products", 60, "[]")
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put(
            "/product/1",
            json={"name": "New Name", "price": 25.0, "in_stock": False},
        )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["name"], "New Name")
        self.assertEqual(body["price"], 25.0)
        self.assertFalse(body["in_stock"])
        # Omitted fields preserved
        self.assertEqual(body["description"], "Old Desc")
        self.assertEqual(body["category"], "Casual")
        self.assertEqual(body["tags"], ["cotton", "crew"])
        self.assert_presigned_get_url(body["image"], "products/keep.jpg")
        self.assertTrue(self.s3_object_exists("products/keep.jpg"))
        self.assertIsNone(self.redis.get("all_products"))

    def test_updates_and_clears_tags_as_admin(self):
        self.seed(make_product(product_id=1, tags=["cotton", "crew"]))
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put("/product/1", json={"tags": ["merino-wool", "hiking", "thermal"]})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["tags"], ["merino-wool", "hiking", "thermal"])
        self.assertEqual(self.all_rows(Product)[0].tags, ["merino-wool", "hiking", "thermal"])

        clear_res = self.client.put("/product/1", json={"tags": []})
        self.assertEqual(clear_res.status_code, 200)
        self.assertEqual(clear_res.json()["tags"], [])
        self.assertEqual(self.all_rows(Product)[0].tags, [])

    def test_replaces_image_normalizes_key_and_deletes_old_unused_s3_image(self):
        self.upload_s3_object("products/old.jpg")
        self.upload_s3_object("products/new.png", content_type="image/png")
        self.seed(make_product(product_id=1, image="products/old.jpg"))
        self.set_auth_cookie(ADMIN_TOKEN)

        new_public_url = f"{s3_utils.S3_PUBLIC_URL}/{s3_utils.S3_BUCKET}/products/new.png?X-Amz-Signature=abc"
        res = self.client.put("/product/1", json={"image": new_public_url})

        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.all_rows(Product)[0].image, "products/new.png")
        self.assertFalse(self.s3_object_exists("products/old.jpg"))
        self.assertTrue(self.s3_object_exists("products/new.png"))

    def test_returns_400_when_new_image_is_empty_or_external_url(self):
        self.seed(make_product(product_id=1, image="products/old.jpg"))
        self.set_auth_cookie(ADMIN_TOKEN)

        res_empty = self.client.put("/product/1", json={"image": "  "})
        self.assertEqual(res_empty.status_code, 400)

        res_ext = self.client.put("/product/1", json={"image": "https://other.example/x.png"})
        self.assertEqual(res_ext.status_code, 400)

    def test_returns_404_when_product_does_not_exist(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put("/product/999", json={"name": "Missing"})

        self.assertEqual(res.status_code, 404)

    def test_returns_422_when_payload_fields_or_enum_values_are_invalid(self):
        self.seed(make_product(product_id=1))
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put("/product/1", json={"category": "NotACategory"})

        self.assertEqual(res.status_code, 422)

    def test_returns_403_for_non_admin_user(self):
        self.seed(make_product(product_id=1, name="Original"))
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.put("/product/1", json={"name": "Changed"})

        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.all_rows(Product)[0].name, "Original")

    def test_returns_401_when_unauthenticated(self):
        self.seed(make_product(product_id=1))

        res = self.client.put("/product/1", json={"name": "NoAuth"})

        self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
