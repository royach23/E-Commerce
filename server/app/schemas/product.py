from typing import List, Optional
from pydantic import BaseModel, Field
from ..enums.category import Category
from ..enums.size import Size

class ProductCreate(BaseModel):
    name: str
    description: str
    price: float
    in_stock: bool = True
    category: Category
    sizes: List[Size]
    image: str
    tags: List[str] = Field(default_factory=list)

class ProductUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    price: Optional[float] = None
    in_stock: Optional[bool] = None
    category: Optional[Category] = None
    sizes: Optional[List[Size]] = None
    image: Optional[str] = None
    tags: Optional[List[str]] = None

class Products(BaseModel):
    product_id: Optional[int] = None
    name: str
    description: str
    price: float
    in_stock: bool
    category: Category
    sizes: List[Size]
    image: str
    tags: List[str] = Field(default_factory=list)


class RecommendedProduct(Products):
    match_score: float = 0.0
    reasons: List[str] = Field(default_factory=list)


class PresignedUploadRequest(BaseModel):
    content_type: str


class PresignedUploadResponse(BaseModel):
    upload_url: str
    key: str