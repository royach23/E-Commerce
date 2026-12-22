import logging
import time

import requests

from app.enums.category import Category
from app.enums.size import Size
from app.models import product, transaction, transactionProduct, user  # noqa: F401
from app.models.product import Product
from app.utils import redis as redis_utils, s3 as s3_utils
from app.utils.database import Base, SessionLocal, engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("populate_data")

ALL_SIZES = [Size.SMALL, Size.MEDIUM, Size.LARGE, Size.EXTRA_LARGE]
STD_SIZES = [Size.SMALL, Size.MEDIUM, Size.LARGE]
CDN = "https://cdn.shopify.com/s/files/1/0650/8629/2227/files"

# (name, description, price, in_stock, category, sizes, image_key, source_url)
SEED_PRODUCTS = [
    ("Casual Cotton Socks", "Comfortable cotton socks for everyday wear.", 9.99, True, Category.CASUAL, ALL_SIZES, "products/casual-cotton-socks.jpg", f"{CDN}/Bergen-2.jpg?v=1760382293"),
    ("Winter Wool Socks", "Warm and cozy wool socks for cold weather.", 14.99, True, Category.WINTER, ALL_SIZES, "products/winter-wool-socks.jpg", f"{CDN}/Bjorn-1.jpg?v=1760382314"),
    ("Formal Dress Socks", "Elegant dress socks for formal occasions.", 12.99, True, Category.FORMAL, STD_SIZES, "products/formal-dress-socks.jpg", f"{CDN}/NS_-_Dress_-_Black_-_3_-_Product_Photo.jpg?v=1761811216"),
    ("Athletic Performance Socks", "Moisture-wicking socks for sports and exercise.", 16.99, True, Category.SPORTS, ALL_SIZES, "products/athletic-performance-socks.jpg", f"{CDN}/UPD_-_NS_-_Hiking_-_Black_-_Single_-_Product_Photo.jpg?v=1761999149"),
    ("Casual Linen Socks", "Lightweight and breathable socks for warm weather.", 12.99, True, Category.CASUAL, ALL_SIZES, "products/casual-linen-socks.jpg", f"{CDN}/Ida-1.jpg?v=1760382341"),
    ("Winter Cashmere Socks", "Luxuriously soft and warm socks for ultimate comfort.", 29.99, True, Category.WINTER, STD_SIZES, "products/winter-cashmere-socks.jpg", f"{CDN}/Sofia-1.jpg?v=1760382376"),
    ("Formal Knee-High Socks", "Professional and elegant socks for formal attire.", 15.99, False, Category.FORMAL, STD_SIZES, "products/formal-knee-high-socks.jpg", f"{CDN}/CHARCOALKHEMB-All_Photoshop_1.jpg?v=1733474582"),
    ("Sports Crew Socks", "Supportive and comfortable crew-length socks for various sports.", 14.99, True, Category.SPORTS, ALL_SIZES, "products/sports-crew-socks.jpg", f"{CDN}/NS_-_Hiking_-_Blue_-_Single_-_Product_Photo.jpg?v=1761999231"),
    ("Casual Loafer Socks", "Low-cut socks perfect for loafers and boat shoes.", 8.99, True, Category.CASUAL, STD_SIZES, "products/casual-loafer-socks.jpg", f"{CDN}/NS_-_Hiking_-_Low_Cut_-_Grey_-_Single_-_Product_Photo.jpg?v=1761999196"),
    ("Winter Thermal Tights", "Warm and insulating tights for extreme cold weather.", 19.99, False, Category.WINTER, STD_SIZES, "products/winter-thermal-tights.jpg", f"{CDN}/CHARCOAL_OTK_-_All_Photoshop_1.jpg?v=1733474622"),
    ("Formal Argyle Socks", "Classic and stylish argyle socks for formal occasions.", 17.99, True, Category.FORMAL, STD_SIZES, "products/formal-argyle-socks.jpg", f"{CDN}/NS_-_Dress_-_Earth_Patterns_-_Product_Photo.jpg?v=1761999053"),
    ("Sports Ankle Socks", "Low-cut socks ideal for running and other athletic activities.", 9.99, False, Category.SPORTS, ALL_SIZES, "products/sports-ankle-socks.jpg", f"{CDN}/NS_-_Hiking_-_Low_Cut_-_Black_-_Single_-_Product_Photo.jpg?v=1761999166"),
]


def wait_for_minio() -> None:
    for _ in range(30):
        try:
            s3_utils.s3_client.list_buckets()
            return
        except Exception:
            time.sleep(2)
    raise RuntimeError("MinIO did not become ready in time.")


def populate() -> None:
    Base.metadata.create_all(bind=engine)
    wait_for_minio()
    s3_utils.ensure_bucket_exists()

    existing_keys = {
        obj["Key"]
        for obj in s3_utils.s3_client.list_objects_v2(Bucket=s3_utils.S3_BUCKET).get("Contents", [])
    }

    db = SessionLocal()
    try:
        for name, desc, price, in_stock, category, sizes, key, source_url in SEED_PRODUCTS:
            if key not in existing_keys:
                resp = requests.get(source_url, timeout=20)
                resp.raise_for_status()
                s3_utils.s3_client.put_object(
                    Bucket=s3_utils.S3_BUCKET,
                    Key=key,
                    Body=resp.content,
                    ContentType=resp.headers.get("Content-Type", "image/jpeg").split(";")[0],
                )
                logger.info(f"Uploaded '{key}'")

            rows = db.query(Product).filter(Product.name == name).all()
            if not rows:
                db.add(Product(name=name, description=desc, price=price, in_stock=in_stock, category=category, sizes=sizes, image=key))
            else:
                for row in rows:
                    row.image = key

        db.commit()
    finally:
        db.close()

    if redis_utils.redis_client:
        redis_utils.redis_client.delete("all_products")

    logger.info("Populate complete.")


if __name__ == "__main__":
    populate()
