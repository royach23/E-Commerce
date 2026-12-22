import os
import uuid
from typing import Optional
from urllib.parse import unquote, urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()

S3_BUCKET = os.getenv("S3_BUCKET_NAME", "product-photos")
S3_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_ACCESS_KEY = os.getenv("AWS_ACCESS_KEY_ID", "minioadmin")
S3_SECRET_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "minioadmin")
S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL", "http://minio:9000").rstrip("/")
S3_PUBLIC_URL = os.getenv("S3_PUBLIC_URL", "http://localhost:9000").rstrip("/")

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

_CFG = Config(signature_version="s3v4", s3={"addressing_style": "path"})
_AUTH = dict(aws_access_key_id=S3_ACCESS_KEY, aws_secret_access_key=S3_SECRET_KEY, region_name=S3_REGION, config=_CFG)

s3_client = boto3.client("s3", endpoint_url=S3_ENDPOINT_URL, **_AUTH)
presign_client = boto3.client("s3", endpoint_url=S3_PUBLIC_URL, **_AUTH)


def ensure_bucket_exists() -> None:
    try:
        s3_client.create_bucket(Bucket=S3_BUCKET)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            raise


def extract_key_from_url(url: str) -> Optional[str]:
    prefix = f"{S3_PUBLIC_URL}/{S3_BUCKET}/"
    if url.startswith(prefix):
        return unquote(urlparse(url).path).removeprefix(f"/{S3_BUCKET}/")
    return None


def normalize_image_for_storage(image_value: Optional[str]) -> str:
    cleaned = (image_value or "").strip()
    if not cleaned:
        raise ValueError("Product photo is required.")
    if cleaned.startswith(("http://", "https://")):
        key = extract_key_from_url(cleaned)
        if not key:
            raise ValueError("External image URLs are not allowed. Please upload or paste a product photo.")
        return key
    return cleaned.lstrip("/")


def generate_presigned_get_url(image_key: Optional[str]) -> str:
    if not image_key:
        return ""
    return presign_client.generate_presigned_url(
        "get_object",
        Params={"Bucket": S3_BUCKET, "Key": image_key.lstrip("/")},
        ExpiresIn=3600,
    )


def generate_presigned_put_url(content_type: str) -> dict:
    ext = ALLOWED_IMAGE_TYPES.get(content_type.strip().lower())
    if not ext:
        raise ValueError(f"Unsupported image type '{content_type}'. Allowed: JPEG, PNG, WebP, GIF.")

    key = f"products/{uuid.uuid4().hex}{ext}"
    upload_url = presign_client.generate_presigned_url(
        "put_object",
        Params={"Bucket": S3_BUCKET, "Key": key, "ContentType": content_type.strip().lower()},
        ExpiresIn=300,
    )
    return {"upload_url": upload_url, "key": key}


def delete_object(image_key: Optional[str]) -> None:
    if image_key and not image_key.startswith(("http://", "https://")):
        s3_client.delete_object(Bucket=S3_BUCKET, Key=image_key.lstrip("/"))
