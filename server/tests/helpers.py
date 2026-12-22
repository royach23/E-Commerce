"""Shared test harness backed by ephemeral Testcontainers (Postgres, Redis, MinIO).

Spins up throwaway PostgreSQL, Redis, and MinIO containers once per test process
and configures environment variables BEFORE importing ``app.main`` so the dev
database, dev Redis, and dev MinIO are never contacted.

Auth0 token verification is mocked (external SaaS), while real FastAPI auth
dependencies, role checks, cookies, SQLAlchemy/Postgres, Redis, and MinIO S3
all execute end-to-end.
"""

from __future__ import annotations

import atexit
import os
import time
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import redis as redis_lib
import requests
from botocore.exceptions import ClientError
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy import text
from testcontainers.core.container import DockerContainer
from testcontainers.postgres import PostgresContainer
from testcontainers.redis import RedisContainer


# ---------------------------------------------------------------------------
# 1. Start ephemeral Testcontainers once per test session (before app import)
# ---------------------------------------------------------------------------
def _wait_for_redis(host: str, port: int, timeout: float = 30.0) -> redis_lib.StrictRedis:
    client = redis_lib.StrictRedis(host=host, port=port, db=0, decode_responses=True)
    deadline = time.time() + timeout
    last_err: Optional[Exception] = None
    while time.time() < deadline:
        try:
            if client.ping():
                return client
        except Exception as exc:
            last_err = exc
            time.sleep(0.2)
    raise RuntimeError(f"Redis testcontainer at {host}:{port} not ready: {last_err}")


def _wait_for_minio(url: str, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    last_err: Optional[Exception] = None
    while time.time() < deadline:
        try:
            resp = requests.get(f"{url}/minio/health/live", timeout=2)
            if resp.status_code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.25)
    raise RuntimeError(f"MinIO testcontainer at {url} not ready: {last_err}")


_started_containers: List[Any] = []


def _cleanup_containers() -> None:
    for container in reversed(_started_containers):
        try:
            container.stop()
        except Exception:
            pass
    _started_containers.clear()


atexit.register(_cleanup_containers)

# PostgreSQL (matches docker-compose image)
_pg_container = PostgresContainer("postgres:15-alpine", driver="psycopg2")
_pg_container.start()
_started_containers.append(_pg_container)
_pg_url = _pg_container.get_connection_url()

# Redis (matches docker-compose image)
_redis_container = RedisContainer("redis:alpine")
_redis_container.start()
_started_containers.append(_redis_container)
_redis_host = _redis_container.get_container_host_ip()
_redis_port = int(_redis_container.get_exposed_port(6379))
_test_redis_client = _wait_for_redis(_redis_host, _redis_port)

# MinIO (matches docker-compose image)
_minio_container = (
    DockerContainer("cgr.dev/chainguard/minio:latest")
    .with_env("MINIO_ROOT_USER", "minioadmin")
    .with_env("MINIO_ROOT_PASSWORD", "minioadmin")
    .with_command('server /data --console-address ":9001"')
    .with_exposed_ports(9000)
)
_minio_container.start()
_started_containers.append(_minio_container)
_minio_host = _minio_container.get_container_host_ip()
_minio_port = int(_minio_container.get_exposed_port(9000))
_minio_url = f"http://{_minio_host}:{_minio_port}"
_wait_for_minio(_minio_url)

# Configure environment BEFORE importing app (load_dotenv does not override set vars)
os.environ["SQLALCHEMY_DATABASE_URL"] = _pg_url
os.environ["REDIS_HOST"] = _redis_host
os.environ["S3_BUCKET_NAME"] = "test-product-photos"
os.environ["AWS_REGION"] = "us-east-1"
os.environ["AWS_ACCESS_KEY_ID"] = "minioadmin"
os.environ["AWS_SECRET_ACCESS_KEY"] = "minioadmin"
os.environ["S3_ENDPOINT_URL"] = _minio_url
os.environ["S3_PUBLIC_URL"] = _minio_url

# Patch redis.StrictRedis during import so app/utils/redis.py binds to the
# ephemeral Redis container's random port rather than hardcoded port 6379.
with patch.object(redis_lib, "StrictRedis", return_value=_test_redis_client):
    from app.main import app  # noqa: E402
    from app.enums.category import Category  # noqa: E402
    from app.enums.orderStatus import OrderStatus  # noqa: E402
    from app.enums.size import Size  # noqa: E402
    from app.models.product import Product  # noqa: E402
    from app.models.transaction import Transaction  # noqa: E402
    from app.models.transactionProduct import TransactionProduct  # noqa: E402
    from app.models.user import User  # noqa: E402
    from app.utils import auth0, redis as redis_utils, s3 as s3_utils  # noqa: E402
    from app.utils.database import SessionLocal, engine as db_engine  # noqa: E402

# Ensure the test bucket exists in the ephemeral MinIO container
s3_utils.ensure_bucket_exists()

# Guard against accidental outbound Auth0 JWKS fetches
patch.object(
    auth0,
    "get_jwks",
    side_effect=AssertionError("Auth0 JWKS must not be contacted in tests"),
).start()


# ---------------------------------------------------------------------------
# 2. Standard test tokens and ORM factories
# ---------------------------------------------------------------------------
USER_TOKEN = "valid-user-token"
OTHER_USER_TOKEN = "valid-other-user-token"
ADMIN_TOKEN = "valid-admin-token"
NO_SUB_TOKEN = "token-without-sub"
MINIMAL_USER_TOKEN = "minimal-user-token"

DEFAULT_TOKENS: Dict[str, Dict[str, Any]] = {
    USER_TOKEN: {
        "sub": "auth0|user-1",
        "email": "alice@example.com",
        "given_name": "Alice",
        "family_name": "Smith",
        "nickname": "alice",
        "https://ecommerce.com/roles": [],
    },
    OTHER_USER_TOKEN: {
        "sub": "auth0|user-2",
        "email": "bob@example.com",
        "given_name": "Bob",
        "family_name": "Jones",
        "nickname": "bob",
        "https://ecommerce.com/roles": [],
    },
    ADMIN_TOKEN: {
        "sub": "auth0|admin-1",
        "email": "admin@example.com",
        "given_name": "Admin",
        "family_name": "User",
        "nickname": "admin",
        "https://ecommerce.com/roles": ["admin"],
    },
    NO_SUB_TOKEN: {
        "email": "nosub@example.com",
    },
    MINIMAL_USER_TOKEN: {
        "sub": "auth0|minimal-1",
    },
}


def make_user(
    user_id: str = "auth0|user-1",
    username: Optional[str] = "alice",
    first_name: Optional[str] = "Alice",
    last_name: Optional[str] = "Smith",
    address: Optional[str] = "123 Sock St",
    phone_number: Optional[str] = "050-1234567",
) -> User:
    return User(
        user_id=user_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        address=address,
        phone_number=phone_number,
    )


def make_product(
    product_id: Optional[int] = 1,
    name: str = "Cozy Wool Socks",
    description: str = "Warm merino wool socks",
    price: float = 19.99,
    in_stock: bool = True,
    category: Category = Category.WINTER,
    sizes: Optional[List[Size]] = None,
    image: str = "products/cozy-wool.jpg",
    tags: Optional[List[str]] = None,
) -> Product:
    kwargs: Dict[str, Any] = dict(
        name=name,
        description=description,
        price=price,
        in_stock=in_stock,
        category=category,
        sizes=sizes if sizes is not None else [Size.SMALL, Size.MEDIUM],
        image=image,
        tags=tags if tags is not None else [],
    )
    if product_id is not None:
        kwargs["product_id"] = product_id
    return Product(**kwargs)


def make_transaction(
    transaction_id: Optional[int] = 1,
    user_id: str = "auth0|user-1",
    total_price: float = 39.98,
    purchase_time: str = "2026-12-20T10:00:00+02:00",
    order_status: OrderStatus = OrderStatus.PENDING,
    address: Optional[str] = "123 Sock St",
) -> Transaction:
    kwargs: Dict[str, Any] = dict(
        user_id=user_id,
        total_price=total_price,
        purchase_time=purchase_time,
        order_status=order_status,
        address=address,
    )
    if transaction_id is not None:
        kwargs["transaction_id"] = transaction_id
    return Transaction(**kwargs)


def make_transaction_product(
    transaction_id: int = 1,
    product_id: int = 1,
    quantity: int = 2,
    size: Size = Size.MEDIUM,
) -> TransactionProduct:
    return TransactionProduct(
        transaction_id=transaction_id,
        product_id=product_id,
        quantity=quantity,
        size=size,
    )


# ---------------------------------------------------------------------------
# 3. Base TestCase with per-test DB/Redis/MinIO cleanup and Auth0 token mock
# ---------------------------------------------------------------------------
class BaseRouteTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.redis = redis_utils.redis_client
        self.tokens: Dict[str, Dict[str, Any]] = {
            k: dict(v) for k, v in DEFAULT_TOKENS.items()
        }

        # Clean Postgres tables & reset identity sequences
        with db_engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE TABLE transaction_products, transactions, products, users "
                    "RESTART IDENTITY CASCADE"
                )
            )

        # Clean Redis
        self.redis.flushdb()

        # Clean MinIO bucket
        self._clear_s3_bucket()

        # Mock Auth0 token verification (real is_admin_user / extract_user_roles still run)
        def _fake_verify_token(token: Optional[str]) -> dict:
            if not token:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Missing authentication token",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            if token not in self.tokens:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired token",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return dict(self.tokens[token])

        self._auth_patch = patch.object(auth0, "verify_token", side_effect=_fake_verify_token)
        self._auth_patch.start()

        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        self._auth_patch.stop()

    # -- Auth helpers -------------------------------------------------------
    def set_auth_cookie(self, token: str) -> None:
        self.client.cookies.set(auth0.AUTH_COOKIE_NAME, token)

    def clear_auth_cookie(self) -> None:
        self.client.cookies.clear()

    # -- Postgres helpers ---------------------------------------------------
    def seed(self, *objs: Any) -> None:
        """Persist ORM objects into the ephemeral Postgres container."""
        session = SessionLocal()
        try:
            for obj in objs:
                session.add(obj)
                session.flush()
            session.commit()
            # Keep Postgres serial sequences in sync when explicit IDs were seeded
            session.execute(
                text(
                    "SELECT setval(pg_get_serial_sequence('products', 'product_id'), "
                    "COALESCE((SELECT MAX(product_id) FROM products), 1), "
                    "EXISTS (SELECT 1 FROM products))"
                )
            )
            session.execute(
                text(
                    "SELECT setval(pg_get_serial_sequence('transactions', 'transaction_id'), "
                    "COALESCE((SELECT MAX(transaction_id) FROM transactions), 1), "
                    "EXISTS (SELECT 1 FROM transactions))"
                )
            )
            session.commit()
        finally:
            session.close()

    def all_rows(self, model: type) -> List[Any]:
        session = SessionLocal()
        try:
            rows = session.query(model).all()
            session.expunge_all()
            return rows
        finally:
            session.close()

    # -- MinIO S3 helpers ---------------------------------------------------
    def _clear_s3_bucket(self) -> None:
        resp = s3_utils.s3_client.list_objects_v2(Bucket=s3_utils.S3_BUCKET)
        contents = resp.get("Contents", [])
        if contents:
            s3_utils.s3_client.delete_objects(
                Bucket=s3_utils.S3_BUCKET,
                Delete={"Objects": [{"Key": obj["Key"]} for obj in contents]},
            )

    def upload_s3_object(
        self,
        key: str,
        body: bytes = b"fake-image-bytes",
        content_type: str = "image/jpeg",
    ) -> None:
        s3_utils.s3_client.put_object(
            Bucket=s3_utils.S3_BUCKET,
            Key=key.lstrip("/"),
            Body=body,
            ContentType=content_type,
        )

    def s3_object_exists(self, key: str) -> bool:
        try:
            s3_utils.s3_client.head_object(Bucket=s3_utils.S3_BUCKET, Key=key.lstrip("/"))
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def assert_presigned_get_url(self, url: str, expected_key: str) -> None:
        expected_prefix = f"{s3_utils.S3_PUBLIC_URL}/{s3_utils.S3_BUCKET}/{expected_key.lstrip('/')}"
        self.assertTrue(
            url.startswith(expected_prefix),
            f"Expected presigned URL starting with '{expected_prefix}', got '{url}'",
        )
        self.assertIn("X-Amz-Signature=", url)
