import unittest

from tests.helpers import (
    ADMIN_TOKEN,
    OTHER_USER_TOKEN,
    USER_TOKEN,
    BaseRouteTestCase,
    OrderStatus,
    Size,
    Transaction,
    TransactionProduct,
    make_product,
    make_transaction,
    make_transaction_product,
    make_user,
)


class TestGetAllTransactionsRoute(BaseRouteTestCase):
    def test_returns_200_with_all_transactions_and_presigned_images_for_admin(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_user(user_id="auth0|user-2"),
            make_product(product_id=1, image="products/tx-img.jpg"),
            make_transaction(
                transaction_id=1,
                user_id="auth0|user-1",
                purchase_time="2026-12-19T10:00:00+02:00",
            ),
            make_transaction(
                transaction_id=2,
                user_id="auth0|user-2",
                purchase_time="2026-12-20T10:00:00+02:00",
            ),
            make_transaction_product(transaction_id=1, product_id=1),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.get("/transactions")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual([t["transaction_id"] for t in body], [2, 1])
        self.assert_presigned_get_url(
            body[1]["transaction_products"][0]["product"]["image"],
            "products/tx-img.jpg",
        )

    def test_returns_200_with_empty_list_when_no_transactions_exist(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.get("/transactions")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), [])

    def test_returns_403_for_non_admin_user(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/transactions")

        self.assertEqual(res.status_code, 403)

    def test_returns_401_when_unauthenticated(self):
        res = self.client.get("/transactions")

        self.assertEqual(res.status_code, 401)


class TestGetTransactionRoute(BaseRouteTestCase):
    def test_returns_200_with_transaction_and_presigned_images_for_owner(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, image="products/sock.jpg"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=1),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/transaction/10")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["transaction_id"], 10)
        self.assert_presigned_get_url(
            body["transaction_products"][0]["product"]["image"],
            "products/sock.jpg",
        )

    def test_returns_200_when_admin_accesses_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.get("/transaction/10")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["transaction_id"], 10)

    def test_returns_403_when_non_admin_accesses_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(OTHER_USER_TOKEN)

        res = self.client.get("/transaction/10")

        self.assertEqual(res.status_code, 403)

    def test_returns_404_when_transaction_does_not_exist(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/transaction/999")

        self.assertEqual(res.status_code, 404)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )

        res = self.client.get("/transaction/10")

        self.assertEqual(res.status_code, 401)


class TestGetTransactionProductsRoute(BaseRouteTestCase):
    def test_returns_200_with_products_and_presigned_images_for_owner(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=3, image="products/p3.png"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=3, quantity=2, size=Size.LARGE),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/transaction/10/products")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["product_id"], 3)
        self.assert_presigned_get_url(body[0]["product"]["image"], "products/p3.png")

    def test_returns_200_when_admin_accesses_another_users_transaction_products(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=3, image="products/p3.png"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=3),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.get("/transaction/10/products")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 1)

    def test_returns_403_when_non_admin_accesses_another_users_transaction_products(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(OTHER_USER_TOKEN)

        res = self.client.get("/transaction/10/products")

        self.assertEqual(res.status_code, 403)

    def test_returns_404_when_transaction_does_not_exist(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/transaction/999/products")

        self.assertEqual(res.status_code, 404)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )

        res = self.client.get("/transaction/10/products")

        self.assertEqual(res.status_code, 401)


class TestGetTransactionProductByIdRoute(BaseRouteTestCase):
    def test_returns_200_with_specific_transaction_product_and_presigned_image_for_owner(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=4, image="products/p4.jpg"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=4, quantity=3, size=Size.SMALL),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/transaction/10/product/4")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["product_id"], 4)
        self.assertEqual(body["quantity"], 3)
        self.assert_presigned_get_url(body["product"]["image"], "products/p4.jpg")

    def test_returns_200_when_accessed_by_admin(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=4, image="products/p4.jpg"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=4),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.get("/transaction/10/product/4")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["product_id"], 4)

    def test_returns_404_when_transaction_or_product_in_transaction_does_not_exist(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        # Missing transaction
        self.assertEqual(self.client.get("/transaction/999/product/4").status_code, 404)
        # Existing transaction, missing product entry
        self.assertEqual(self.client.get("/transaction/10/product/4").status_code, 404)

    def test_returns_403_when_non_admin_accesses_another_users_transaction_product(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(OTHER_USER_TOKEN)

        res = self.client.get("/transaction/10/product/4")

        self.assertEqual(res.status_code, 403)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )

        res = self.client.get("/transaction/10/product/4")

        self.assertEqual(res.status_code, 401)


class TestCreateTransactionRoute(BaseRouteTestCase):
    def test_returns_200_creates_pending_transaction_using_users_saved_address(self):
        self.seed(
            make_user(
                user_id="auth0|user-1",
                first_name="Alice",
                phone_number="050-1112222",
                address="10 Saved St",
            )
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction",
            json={"user_id": "auth0|user-1", "total_price": 49.99},
        )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["user_id"], "auth0|user-1")
        self.assertEqual(body["total_price"], 49.99)
        self.assertEqual(body["address"], "10 Saved St")
        self.assertEqual(body["order_status"], OrderStatus.PENDING.value)
        self.assertEqual(len(self.all_rows(Transaction)), 1)

    def test_uses_payload_address_when_provided_even_if_user_has_no_saved_address(self):
        self.seed(
            make_user(
                user_id="auth0|user-1",
                first_name="Alice",
                phone_number="050-1112222",
                address=None,
            )
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction",
            json={
                "user_id": "auth0|user-1",
                "total_price": 29.50,
                "address": "99 Checkout Blvd",
            },
        )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["address"], "99 Checkout Blvd")

    def test_overrides_payload_user_id_with_authenticated_callers_sub(self):
        self.seed(
            make_user(user_id="auth0|user-1", address="10 Saved St", phone_number="050-1112222"),
            make_user(user_id="auth0|user-2", address="20 Other St", phone_number="050-2223333"),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction",
            json={"user_id": "auth0|user-2", "total_price": 15.0},
        )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user_id"], "auth0|user-1")
        self.assertEqual(self.all_rows(Transaction)[0].user_id, "auth0|user-1")

    def test_returns_400_when_user_profile_is_incomplete(self):
        self.seed(
            make_user(
                user_id="auth0|user-1",
                first_name="Alice",
                phone_number=None,
                address="10 Saved St",
            )
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction",
            json={"user_id": "auth0|user-1", "total_price": 20.0},
        )

        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.all_rows(Transaction), [])

    def test_returns_404_when_authenticated_user_does_not_exist_in_db(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction",
            json={"user_id": "auth0|user-1", "total_price": 20.0},
        )

        self.assertEqual(res.status_code, 404)

    def test_returns_422_when_required_fields_are_missing_or_invalid(self):
        self.seed(make_user(user_id="auth0|user-1"))
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post("/transaction", json={"user_id": "auth0|user-1"})

        self.assertEqual(res.status_code, 422)

    def test_returns_401_when_unauthenticated(self):
        res = self.client.post(
            "/transaction",
            json={"user_id": "auth0|user-1", "total_price": 20.0},
        )

        self.assertEqual(res.status_code, 401)


class TestCreateTransactionProductRoute(BaseRouteTestCase):
    def test_returns_200_and_adds_product_to_transaction_for_owner(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction/10/product",
            json={"product_id": 5, "quantity": 2, "size": "M"},
        )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["transaction_id"], 10)
        self.assertEqual(body["product_id"], 5)
        self.assertEqual(body["quantity"], 2)
        self.assertEqual(body["size"], "M")
        self.assertEqual(len(self.all_rows(TransactionProduct)), 1)

    def test_returns_200_when_admin_adds_product_to_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.post(
            "/transaction/10/product",
            json={"product_id": 5, "quantity": 1, "size": "L"},
        )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["product_id"], 5)

    def test_returns_409_on_duplicate_entry_integrity_error(self):
        # Seed an existing (10, 5, S) composite key so real Postgres raises IntegrityError
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=5, quantity=1, size=Size.SMALL),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction/10/product",
            json={"product_id": 5, "quantity": 1, "size": "S"},
        )

        self.assertEqual(res.status_code, 409)

    def test_returns_403_when_non_admin_adds_product_to_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(OTHER_USER_TOKEN)

        res = self.client.post(
            "/transaction/10/product",
            json={"product_id": 5, "quantity": 1, "size": "S"},
        )

        self.assertEqual(res.status_code, 403)

    def test_returns_404_when_transaction_does_not_exist(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post(
            "/transaction/999/product",
            json={"product_id": 5, "quantity": 1, "size": "S"},
        )

        self.assertEqual(res.status_code, 404)

    def test_returns_422_when_size_is_invalid_or_fields_missing(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        res_bad_size = self.client.post(
            "/transaction/10/product",
            json={"product_id": 5, "quantity": 1, "size": "HUGE"},
        )
        self.assertEqual(res_bad_size.status_code, 422)

        res_missing = self.client.post("/transaction/10/product", json={"product_id": 5})
        self.assertEqual(res_missing.status_code, 422)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )

        res = self.client.post(
            "/transaction/10/product",
            json={"product_id": 5, "quantity": 1, "size": "M"},
        )

        self.assertEqual(res.status_code, 401)


class TestDeleteTransactionRoute(BaseRouteTestCase):
    def test_returns_204_and_deletes_transaction_for_owner(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.delete("/transaction/10")

        self.assertEqual(res.status_code, 204)
        self.assertEqual(self.all_rows(Transaction), [])

    def test_returns_204_when_admin_deletes_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.delete("/transaction/10")

        self.assertEqual(res.status_code, 204)
        self.assertEqual(self.all_rows(Transaction), [])

    def test_returns_403_when_non_admin_deletes_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(OTHER_USER_TOKEN)

        res = self.client.delete("/transaction/10")

        self.assertEqual(res.status_code, 403)
        self.assertEqual(len(self.all_rows(Transaction)), 1)

    def test_returns_404_when_transaction_does_not_exist(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.delete("/transaction/999")

        self.assertEqual(res.status_code, 404)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )

        res = self.client.delete("/transaction/10")

        self.assertEqual(res.status_code, 401)


class TestDeleteTransactionProductRoute(BaseRouteTestCase):
    def test_returns_204_and_removes_product_from_transaction_for_owner(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=5),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.delete("/transaction/10/product/5")

        self.assertEqual(res.status_code, 204)
        self.assertEqual(self.all_rows(TransactionProduct), [])

    def test_returns_204_when_admin_removes_product_from_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=5),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.delete("/transaction/10/product/5")

        self.assertEqual(res.status_code, 204)
        self.assertEqual(self.all_rows(TransactionProduct), [])

    def test_returns_404_when_transaction_or_product_entry_does_not_exist(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        self.assertEqual(self.client.delete("/transaction/999/product/5").status_code, 404)
        self.assertEqual(self.client.delete("/transaction/10/product/5").status_code, 404)

    def test_returns_403_when_non_admin_removes_product_from_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=5),
        )
        self.set_auth_cookie(OTHER_USER_TOKEN)

        res = self.client.delete("/transaction/10/product/5")

        self.assertEqual(res.status_code, 403)
        self.assertEqual(len(self.all_rows(TransactionProduct)), 1)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=5),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction_product(transaction_id=10, product_id=5),
        )

        res = self.client.delete("/transaction/10/product/5")

        self.assertEqual(res.status_code, 401)


class TestUpdateTransactionRoute(BaseRouteTestCase):
    def _update_payload(self, **overrides):
        payload = {
            "user_id": "auth0|user-1",
            "total_price": 75.0,
            "order_status": "COMPLETED",
            "address": "Updated St 4",
        }
        payload.update(overrides)
        return payload

    def test_returns_200_and_updates_transaction_for_owner(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1", total_price=30.0),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.put("/transaction/10", json=self._update_payload())

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["total_price"], 75.0)
        self.assertEqual(body["order_status"], "COMPLETED")
        self.assertEqual(body["address"], "Updated St 4")

    def test_returns_200_when_admin_updates_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1", total_price=30.0),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put("/transaction/10", json=self._update_payload(total_price=99.0))

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["total_price"], 99.0)

    def test_returns_403_when_non_admin_updates_another_users_transaction(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1", total_price=30.0),
        )
        self.set_auth_cookie(OTHER_USER_TOKEN)

        res = self.client.put("/transaction/10", json=self._update_payload())

        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.all_rows(Transaction)[0].total_price, 30.0)

    def test_returns_404_when_transaction_does_not_exist(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.put("/transaction/999", json=self._update_payload())

        self.assertEqual(res.status_code, 404)

    def test_returns_422_when_order_status_is_invalid_or_fields_missing(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        res_bad_status = self.client.put(
            "/transaction/10",
            json=self._update_payload(order_status="SHIPPED"),
        )
        self.assertEqual(res_bad_status.status_code, 422)

        res_missing = self.client.put("/transaction/10", json={"user_id": "auth0|user-1"})
        self.assertEqual(res_missing.status_code, 422)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )

        res = self.client.put("/transaction/10", json=self._update_payload())

        self.assertEqual(res.status_code, 401)


class TestUpdateTransactionStatusRoute(BaseRouteTestCase):
    def test_returns_200_updates_order_status_and_presigns_images_as_admin(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_product(product_id=1, image="products/status.jpg"),
            make_transaction(
                transaction_id=10,
                user_id="auth0|user-1",
                order_status=OrderStatus.PENDING,
            ),
            make_transaction_product(transaction_id=10, product_id=1),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put("/transaction/10/status", json={"order_status": "COMPLETED"})

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["order_status"], "COMPLETED")
        self.assert_presigned_get_url(
            body["transaction_products"][0]["product"]["image"],
            "products/status.jpg",
        )

    def test_returns_404_when_transaction_does_not_exist(self):
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put("/transaction/999/status", json={"order_status": "CANCELED"})

        self.assertEqual(res.status_code, 404)

    def test_returns_422_when_order_status_is_invalid(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(ADMIN_TOKEN)

        res = self.client.put("/transaction/10/status", json={"order_status": "INVALID"})

        self.assertEqual(res.status_code, 422)

    def test_returns_403_for_non_admin_user(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.put("/transaction/10/status", json={"order_status": "COMPLETED"})

        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.all_rows(Transaction)[0].order_status, OrderStatus.PENDING)

    def test_returns_401_when_unauthenticated(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
        )

        res = self.client.put("/transaction/10/status", json={"order_status": "COMPLETED"})

        self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
