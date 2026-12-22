from ..models.transaction import Transaction
from ..models.transactionProduct import TransactionProduct
from ..recommender import invalidate_recommendation_caches
from .transaction import presign_transaction_products
from fastapi import HTTPException, status, Response
from sqlalchemy.orm import joinedload

async def getTransactionProducts(transaction_id: int, db):
    transactionProducts = db.query(TransactionProduct).filter(TransactionProduct.transaction_id == transaction_id).options(joinedload(TransactionProduct.product)).all()
    if transactionProducts == None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f'no products for transaction with id: {id}')
    presign_transaction_products(transactionProducts, db)
    return transactionProducts

async def getTransactionProductById(transaction_id: int, product_id: int, db):
    transactionProduct = db.query(TransactionProduct).filter(TransactionProduct.transaction_id == transaction_id).filter(TransactionProduct.product_id == product_id).options(joinedload(TransactionProduct.product)).first()
    if transactionProduct == None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f'product or transaction with such id does not exist')
    presign_transaction_products([transactionProduct], db)
    return transactionProduct

async def createTransactionProduct(transactionProduct, db):
    new_transaction_product = TransactionProduct(**transactionProduct.model_dump())
    db.add(new_transaction_product)
    db.commit()
    db.refresh(new_transaction_product)
    owner = db.query(Transaction.user_id).filter(Transaction.transaction_id == new_transaction_product.transaction_id).first()
    if owner:
        invalidate_recommendation_caches(user_id=owner[0], invalidate_model=False)
    return new_transaction_product

async def deleteTransactionProduct(transaction_id: int, product_id: int, db):
    delete_transaction_product = db.query(TransactionProduct).filter(TransactionProduct.transaction_id == transaction_id).filter(TransactionProduct.product_id == product_id)
    delete_transaction_product_result = delete_transaction_product.first()
    if delete_transaction_product_result == None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"product or transaction with such id does not exist")
    else:
        owner = db.query(Transaction.user_id).filter(Transaction.transaction_id == transaction_id).first()
        delete_transaction_product.delete(synchronize_session=False)
        db.commit()
        if owner:
            invalidate_recommendation_caches(user_id=owner[0], invalidate_model=False)
    return Response(status_code=status.HTTP_204_NO_CONTENT)