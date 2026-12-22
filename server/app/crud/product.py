from ..models.product import Product
from ..recommender import invalidate_recommendation_caches
from fastapi import HTTPException, status, Response
from ..utils import redis, s3 as s3_utils
import json
import logging

logger = logging.getLogger(__name__)

def get_from_cache(key):
    try:
        if redis.redis_client:
            data = redis.redis_client.get(key)
            return json.loads(data) if data else None
    except Exception as e:
        logger.error(f"Redis error during get: {e}")
    return None

def set_to_cache(key, value, expiry=60):
    try:
        if redis.redis_client:
            redis.redis_client.setex(key, expiry, json.dumps(value))
    except Exception as e:
        logger.error(f"Redis error during set: {e}")

def invalidate_product_caches():
    try:
        if redis.redis_client:
            redis.redis_client.delete("all_products")
    except Exception as e:
        logger.error(f"Redis error during delete: {e}")
    invalidate_recommendation_caches()

def _with_presigned_image(data: dict):
    return Product.from_dict({**data, "image": s3_utils.generate_presigned_get_url(data.get("image"))})

def _delete_unused_image(image_key: str, db):
    try:
        if image_key and db.query(Product).filter(Product.image == image_key).count() == 0:
            s3_utils.delete_object(image_key)
    except Exception as e:
        logger.warning(f"Failed to delete S3 image '{image_key}': {e}")

async def getAllProducts(db):
    cached_products = get_from_cache("all_products")
    if cached_products:
        return [_with_presigned_image(product) for product in cached_products]
    
    products = db.query(Product).all()
    if not products:
        raise HTTPException(status_code=404, detail="no products")
    
    products_data = [product.to_dict() for product in products]
    set_to_cache("all_products", products_data)
    return [_with_presigned_image(product) for product in products_data]

async def searchProducts(search_term, db):
    cached_products = get_from_cache(f"search:{search_term}")
    if cached_products:
        return [_with_presigned_image(product) for product in cached_products]
    
    products = db.query(Product).filter(Product.name.ilike(f"%{search_term}%")).all()
    if not products:
        raise HTTPException(status_code=404, detail="Product not found.")
    
    products_data = [product.to_dict() for product in products]
    set_to_cache(f"search:{search_term}", products_data)
    return [_with_presigned_image(product) for product in products_data]

async def getProductById(product_id: int, db):
    product = db.query(Product).filter(Product.product_id == product_id).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Product with id {product_id} not found")
    return _with_presigned_image(product.to_dict())

async def createProduct(product, db):
    product_data = product.model_dump(exclude_unset=True) if hasattr(product, 'model_dump') else dict(product)
    # Ensure auto-incrementing ID is not overridden by None
    if "product_id" in product_data and product_data["product_id"] is None:
        del product_data["product_id"]
    try:
        product_data["image"] = s3_utils.normalize_image_for_storage(product_data.get("image"))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    new_product = Product(**product_data)
    db.add(new_product)
    db.commit()
    db.refresh(new_product)
    invalidate_product_caches()
    return _with_presigned_image(new_product.to_dict())

async def deleteProduct(product_id: int, db):
    product_query = db.query(Product).filter(Product.product_id == product_id)
    product_result = product_query.first()
    if product_result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product with such id does not exist")
    
    old_image = product_result.image
    try:
        product_query.delete(synchronize_session=False)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.warning(f"Could not delete product {product_id} due to database constraint: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Cannot delete product because it is part of existing customer order history. Please mark it as Out of Stock instead."
        )
    
    _delete_unused_image(old_image, db)
    invalidate_product_caches()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

async def update(product_id: int, product, db):
    query = db.query(Product).filter(Product.product_id == product_id)
    existing = query.first()
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f'Product with id {product_id} does not exist')
    
    old_image = existing.image
    update_data = product.model_dump(exclude_unset=True) if hasattr(product, 'model_dump') else dict(product)
    update_data.pop("product_id", None)
    if "image" in update_data and update_data["image"] is not None:
        try:
            update_data["image"] = s3_utils.normalize_image_for_storage(update_data["image"])
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    
    for key, value in update_data.items():
        setattr(existing, key, value)
        
    db.commit()
    db.refresh(existing)
    if "image" in update_data and old_image and old_image != existing.image:
        _delete_unused_image(old_image, db)
    invalidate_product_caches()
    return _with_presigned_image(existing.to_dict())