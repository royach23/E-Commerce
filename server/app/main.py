from fastapi import FastAPI
from .routers import user_router, product_router, transaction_router, recommendation_router
from .middlewares.errorHandler import ErrorHandlerMiddleware
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(ErrorHandlerMiddleware)

app.include_router(user_router)
app.include_router(product_router)
app.include_router(transaction_router)
app.include_router(recommendation_router)
