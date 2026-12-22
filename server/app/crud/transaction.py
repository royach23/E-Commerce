from ..enums.orderStatus import OrderStatus
from ..models.transaction import Transaction
from ..models.transactionProduct import TransactionProduct
from ..utils import s3 as s3_utils
from fastapi import HTTPException, status, Response
from sqlalchemy.orm import joinedload
from datetime import datetime
import pytz

from ..models.user import User
from ..recommender import invalidate_recommendation_caches

def presign_transaction_products(transaction_products, db):
    seen = set()
    for tp in transaction_products or []:
        p = tp.product
        if p and id(p) not in seen:
            seen.add(id(p))
            if p in db:
                db.expunge(p)
            p.image = s3_utils.generate_presigned_get_url(p.image)

async def getTransaction(transaction_id: int, db):
    transaction = db.query(Transaction).filter(Transaction.transaction_id == transaction_id).options(
        joinedload(Transaction.transaction_products).joinedload(TransactionProduct.product)
    )
    result = transaction.first()
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail=f'Transaction with id {transaction_id} does not exist'
        )
    return result

async def getUserTransactions(user_id: str, db):
    transactions = db.query(Transaction).filter(Transaction.user_id == user_id).options(
        joinedload(Transaction.transaction_products).joinedload(TransactionProduct.product)
    ).order_by(Transaction.purchase_time.desc()).all()
    presign_transaction_products([tp for tx in transactions for tp in tx.transaction_products], db)
    return transactions

async def createTransaction(transaction, db):
    user = db.query(User).filter(User.user_id == transaction.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with id {transaction.user_id} does not exist"
        )
    shipping_address = getattr(transaction, 'address', None) or user.address
    if not ((user.first_name or user.username) and user.phone_number and shipping_address):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incomplete user profile. Please provide your name, phone number, and address before placing an order."
        )

    tx_data = transaction.model_dump() if hasattr(transaction, 'model_dump') else dict(transaction)
    tx_data['address'] = shipping_address

    new_transaction = Transaction(**tx_data, order_status=OrderStatus.PENDING.value)
    new_transaction.purchase_time = datetime.now(pytz.timezone('Israel')).isoformat()
    db.add(new_transaction)
    db.commit()
    db.refresh(new_transaction)
    invalidate_recommendation_caches(user_id=new_transaction.user_id, invalidate_model=False)
    return new_transaction

async def deleteTransaction(transaction_id: int, db):
    delete_transaction = db.query(Transaction).filter(Transaction.transaction_id == transaction_id)
    delete_transaction_result = delete_transaction.first()
    if delete_transaction_result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail=f"Transaction with id {transaction_id} does not exist"
        )
    owner_id = delete_transaction_result.user_id
    delete_transaction.delete(synchronize_session=False)
    db.commit()
    invalidate_recommendation_caches(user_id=owner_id, invalidate_model=False)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

async def update(transaction_id: int, transaction, db):
    query = db.query(Transaction).filter(Transaction.transaction_id == transaction_id)
    existing = query.first()
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail=f'Transaction with id {transaction_id} does not exist'
        )
    update_data = transaction.model_dump() if hasattr(transaction, 'model_dump') else dict(transaction)
    query.update(update_data, synchronize_session=False)
    db.commit()
    invalidate_recommendation_caches(user_id=existing.user_id, invalidate_model=False)
    return query.first()

async def getAllTransactions(db):
    transactions = db.query(Transaction).options(
        joinedload(Transaction.transaction_products).joinedload(TransactionProduct.product)
    ).order_by(Transaction.purchase_time.desc()).all()
    presign_transaction_products([tp for tx in transactions for tp in tx.transaction_products], db)
    return transactions

async def updateTransactionStatus(transaction_id: int, order_status: OrderStatus, db):
    transaction = await getTransaction(transaction_id, db)
    transaction.order_status = order_status
    db.commit()
    db.refresh(transaction)
    invalidate_recommendation_caches(user_id=transaction.user_id, invalidate_model=False)
    presign_transaction_products(transaction.transaction_products, db)
    return transaction