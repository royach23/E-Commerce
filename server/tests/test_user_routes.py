import unittest
from urllib.parse import quote

from tests.helpers import (
    ADMIN_TOKEN,
    MINIMAL_USER_TOKEN,
    NO_SUB_TOKEN,
    USER_TOKEN,
    BaseRouteTestCase,
    Transaction,
    TransactionProduct,
    User,
    auth0,
    make_product,
    make_transaction,
    make_transaction_product,
    make_user,
)


class TestGetUserTransactionsRoute(BaseRouteTestCase):
    def test_returns_200_with_user_transactions_and_presigned_product_images(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_user(user_id="auth0|user-2"),
            make_product(product_id=10, image="products/sock1.jpg"),
            make_transaction(
                transaction_id=1,
                user_id="auth0|user-1",
                purchase_time="2026-12-19T10:00:00+02:00",
            ),
            make_transaction(
                transaction_id=2,
                user_id="auth0|user-1",
                purchase_time="2026-12-20T10:00:00+02:00",
            ),
            make_transaction(transaction_id=3, user_id="auth0|user-2"),
            make_transaction_product(transaction_id=1, product_id=10),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/user/auth0|user-1/transactions")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual([tx["transaction_id"] for tx in body], [2, 1])
        presigned_img = body[1]["transaction_products"][0]["product"]["image"]
        self.assert_presigned_get_url(presigned_img, "products/sock1.jpg")

    def test_returns_200_for_url_encoded_user_id(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_transaction(transaction_id=5, user_id="auth0|user-1"),
        )
        self.set_auth_cookie(USER_TOKEN)

        encoded_id = quote("auth0|user-1", safe="")
        res = self.client.get(f"/user/{encoded_id}/transactions")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 1)
        self.assertEqual(res.json()[0]["transaction_id"], 5)

    def test_returns_200_with_empty_list_when_user_has_no_transactions(self):
        self.seed(make_user(user_id="auth0|user-1"))
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/user/auth0|user-1/transactions")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), [])

    def test_returns_403_when_requesting_another_users_transactions(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.get("/user/auth0|user-2/transactions")

        self.assertEqual(res.status_code, 403)

    def test_returns_401_when_unauthenticated_or_invalid_token(self):
        res_no_auth = self.client.get("/user/auth0|user-1/transactions")
        self.assertEqual(res_no_auth.status_code, 401)

        self.set_auth_cookie("invalid-token")
        res_bad_auth = self.client.get("/user/auth0|user-1/transactions")
        self.assertEqual(res_bad_auth.status_code, 401)


class TestSyncUserRoute(BaseRouteTestCase):
    def test_bearer_token_creates_new_user_and_sets_httponly_cookie(self):
        res = self.client.post(
            "/user/sync",
            headers={"Authorization": f"Bearer {USER_TOKEN}"},
        )

        self.assertEqual(res.status_code, 200)
        user_payload = res.json()["user"]
        self.assertEqual(user_payload["user_id"], "auth0|user-1")
        self.assertEqual(user_payload["email"], "alice@example.com")
        self.assertEqual(user_payload["first_name"], "Alice")
        self.assertEqual(user_payload["last_name"], "Smith")
        self.assertEqual(user_payload["username"], "alice")
        self.assertFalse(user_payload["is_admin"])
        self.assertEqual(user_payload["roles"], [])

        set_cookie = res.headers.get("set-cookie", "")
        self.assertIn(f"{auth0.AUTH_COOKIE_NAME}={USER_TOKEN}", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertEqual(len(self.all_rows(User)), 1)

    def test_falls_back_to_auth_cookie_when_authorization_header_is_absent(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post("/user/sync")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user"]["user_id"], "auth0|user-1")

    def test_backfills_only_missing_fields_for_existing_user(self):
        self.seed(
            make_user(
                user_id="auth0|user-1",
                username="custom_nick",
                first_name="",
                last_name=None,
                address="42 Main Ave",
                phone_number="050-9999999",
            )
        )

        res = self.client.post(
            "/user/sync",
            headers={"Authorization": f"Bearer {USER_TOKEN}"},
        )

        self.assertEqual(res.status_code, 200)
        user_payload = res.json()["user"]
        self.assertEqual(user_payload["username"], "custom_nick")
        self.assertEqual(user_payload["first_name"], "Alice")
        self.assertEqual(user_payload["last_name"], "Smith")
        self.assertEqual(user_payload["address"], "42 Main Ave")
        self.assertEqual(user_payload["phone_number"], "050-9999999")
        self.assertEqual(len(self.all_rows(User)), 1)

    def test_falls_back_to_request_body_profile_data_when_claims_omit_them(self):
        res = self.client.post(
            "/user/sync",
            headers={"Authorization": f"Bearer {MINIMAL_USER_TOKEN}"},
            json={
                "email": "fallback@example.com",
                "first_name": "Fallback",
                "last_name": "Person",
                "username": "fb_user",
            },
        )

        self.assertEqual(res.status_code, 200)
        user_payload = res.json()["user"]
        self.assertEqual(user_payload["user_id"], "auth0|minimal-1")
        self.assertEqual(user_payload["email"], "fallback@example.com")
        self.assertEqual(user_payload["first_name"], "Fallback")
        self.assertEqual(user_payload["last_name"], "Person")
        self.assertEqual(user_payload["username"], "fb_user")

    def test_populates_is_admin_and_roles_for_admin_claims(self):
        res = self.client.post(
            "/user/sync",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
        )

        self.assertEqual(res.status_code, 200)
        user_payload = res.json()["user"]
        self.assertTrue(user_payload["is_admin"])
        self.assertEqual(user_payload["roles"], ["admin"])

    def test_returns_401_when_missing_or_invalid_token(self):
        res_missing = self.client.post("/user/sync")
        self.assertEqual(res_missing.status_code, 401)

        res_invalid = self.client.post(
            "/user/sync",
            headers={"Authorization": "Bearer bogus-token"},
        )
        self.assertEqual(res_invalid.status_code, 401)

    def test_returns_401_when_verified_token_missing_sub(self):
        res = self.client.post(
            "/user/sync",
            headers={"Authorization": f"Bearer {NO_SUB_TOKEN}"},
        )

        self.assertEqual(res.status_code, 401)


class TestLogoutUserRoute(BaseRouteTestCase):
    def test_returns_200_and_clears_auth_cookie(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post("/user/logout")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"status": "ok"})
        set_cookie = res.headers.get("set-cookie", "")
        self.assertIn(f'{auth0.AUTH_COOKIE_NAME}=""', set_cookie)
        self.assertIn("Max-Age=0", set_cookie)


class TestVerifyUserRoute(BaseRouteTestCase):
    def test_returns_200_with_verified_synced_user_details(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.post("/user/verify")

        self.assertEqual(res.status_code, 200)
        user_payload = res.json()["user"]
        self.assertEqual(user_payload["user_id"], "auth0|user-1")
        self.assertEqual(user_payload["email"], "alice@example.com")
        self.assertEqual(len(self.all_rows(User)), 1)

    def test_accepts_optional_profile_payload_as_fallback(self):
        self.set_auth_cookie(MINIMAL_USER_TOKEN)

        res = self.client.post(
            "/user/verify",
            json={
                "email": "min@example.com",
                "first_name": "Mini",
                "last_name": "Mal",
                "username": "minimal",
            },
        )

        self.assertEqual(res.status_code, 200)
        user_payload = res.json()["user"]
        self.assertEqual(user_payload["email"], "min@example.com")
        self.assertEqual(user_payload["first_name"], "Mini")
        self.assertEqual(user_payload["username"], "minimal")

    def test_returns_401_when_unauthenticated_or_invalid_token(self):
        self.assertEqual(self.client.post("/user/verify").status_code, 401)

        self.set_auth_cookie("bad-token")
        self.assertEqual(self.client.post("/user/verify").status_code, 401)


class TestDeleteUserRoute(BaseRouteTestCase):
    def test_returns_204_and_deletes_user_transactions_and_transaction_products(self):
        self.seed(
            make_user(user_id="auth0|user-1"),
            make_user(user_id="auth0|user-2"),
            make_product(product_id=1),
            make_transaction(transaction_id=10, user_id="auth0|user-1"),
            make_transaction(transaction_id=11, user_id="auth0|user-2"),
            make_transaction_product(transaction_id=10, product_id=1),
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.delete("/user/auth0|user-1")

        self.assertEqual(res.status_code, 204)
        self.assertEqual([u.user_id for u in self.all_rows(User)], ["auth0|user-2"])
        self.assertEqual([t.transaction_id for t in self.all_rows(Transaction)], [11])
        self.assertEqual(self.all_rows(TransactionProduct), [])

    def test_supports_url_encoded_user_id(self):
        self.seed(make_user(user_id="auth0|user-1"))
        self.set_auth_cookie(USER_TOKEN)

        encoded_id = quote("auth0|user-1", safe="")
        res = self.client.delete(f"/user/{encoded_id}")

        self.assertEqual(res.status_code, 204)
        self.assertEqual(self.all_rows(User), [])

    def test_returns_204_idempotently_when_user_does_not_exist(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.delete("/user/auth0|nonexistent")

        self.assertEqual(res.status_code, 204)

    def test_returns_403_when_trying_to_delete_another_user(self):
        self.seed(make_user(user_id="auth0|user-2"))
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.delete("/user/auth0|user-2")

        self.assertEqual(res.status_code, 403)
        self.assertEqual(len(self.all_rows(User)), 1)

    def test_returns_401_when_unauthenticated(self):
        self.seed(make_user(user_id="auth0|user-1"))

        res = self.client.delete("/user/auth0|user-1")

        self.assertEqual(res.status_code, 401)
        self.assertEqual(len(self.all_rows(User)), 1)


class TestUpdateUserRoute(BaseRouteTestCase):
    def test_returns_200_and_updates_only_provided_fields(self):
        self.seed(
            make_user(
                user_id="auth0|user-1",
                username="alice",
                first_name="Alice",
                last_name="Smith",
                address="Old Addr",
                phone_number="050-0000000",
            )
        )
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.put(
            "/user/auth0|user-1",
            json={"first_name": "Alicia", "address": "New Addr"},
        )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["first_name"], "Alicia")
        self.assertEqual(body["address"], "New Addr")
        # Omitted fields remain unchanged
        self.assertEqual(body["last_name"], "Smith")
        self.assertEqual(body["username"], "alice")
        self.assertEqual(body["phone_number"], "050-0000000")
        self.assertEqual(body["email"], "alice@example.com")

    def test_supports_url_encoded_user_id(self):
        self.seed(make_user(user_id="auth0|user-1"))
        self.set_auth_cookie(USER_TOKEN)

        encoded_id = quote("auth0|user-1", safe="")
        res = self.client.put(
            f"/user/{encoded_id}",
            json={"phone_number": "052-5555555"},
        )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["phone_number"], "052-5555555")

    def test_returns_404_when_user_does_not_exist(self):
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.put("/user/auth0|missing", json={"first_name": "Nope"})

        self.assertEqual(res.status_code, 404)

    def test_returns_403_when_trying_to_update_another_user(self):
        self.seed(make_user(user_id="auth0|user-2", first_name="Bob"))
        self.set_auth_cookie(USER_TOKEN)

        res = self.client.put("/user/auth0|user-2", json={"first_name": "Hacked"})

        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.all_rows(User)[0].first_name, "Bob")

    def test_returns_401_when_unauthenticated(self):
        self.seed(make_user(user_id="auth0|user-1"))

        res = self.client.put("/user/auth0|user-1", json={"first_name": "NoAuth"})

        self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
