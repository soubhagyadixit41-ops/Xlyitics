from fastapi import APIRouter

from app.api.routes import analytics, auth, chat, datasets, health, jobs, pages

api_router = APIRouter()
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(auth.router)
api_router.include_router(jobs.router)
api_router.include_router(pages.router, tags=["Pages"])
api_router.include_router(datasets.router, tags=["Datasets"])
api_router.include_router(analytics.router, tags=["Analytics"])
api_router.include_router(chat.router, tags=["Chat"])
