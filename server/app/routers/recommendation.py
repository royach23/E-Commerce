from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.utils.database import get_db

from ..crud import user as userCrud
from ..recommender import recommend_for_user, recommend_ids_for_user
from ..schemas.product import RecommendedProduct

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


def _optional_user_id(request: Request) -> Optional[str]:
    try:
        return userCrud.get_current_user(request)["sub"]
    except HTTPException:
        return None


@router.get("/me", response_model=List[RecommendedProduct])
async def get_personalized_recommendations(
    limit: Optional[int] = Query(default=None, ge=1, le=500),
    include_out_of_stock: bool = Query(default=False),
    user_id: Optional[str] = Depends(_optional_user_id),
    db: Session = Depends(get_db),
):
    return recommend_for_user(
        user_id=user_id,
        db=db,
        limit=limit,
        include_out_of_stock=include_out_of_stock,
    )


@router.get("/me/ids", response_model=List[int])
async def get_personalized_recommendation_ids(
    include_out_of_stock: bool = Query(default=True),
    user_id: Optional[str] = Depends(_optional_user_id),
    db: Session = Depends(get_db),
):
    return recommend_ids_for_user(
        user_id=user_id,
        db=db,
        include_out_of_stock=include_out_of_stock,
    )
