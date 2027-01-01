from django.urls import path,include
from api.views import *
from rest_framework.routers import DefaultRouter
from .services import replanish_stock
from . import signals
from billing.views import CreateChargeView
from api.views.product import ProductViewSet




router = DefaultRouter()
router.register(r"book",ProductViewSet)
router.register(r"order",OrderViewSet,"order")
router.register(r"review",ReviewViewSet,"review")
router.register(r"author",AuthorViewSet,"author")
router.register(r"genre",GenreViewSet,"genre")
router.register(r"flashsale",FlashSaleViewSet,"flashsale")
router.register(r"library",LibraryViewSet,"library")


urlpatterns = [
    path("v1/",include(router.urls)),
    path('v1/auth/',include("sms_auth.urls")),
    path('v1/admin/replanish_stock/<int:book_id>/<int:amount>/',replanish_stock,name="replanish_stock"),
    path('v1/reading/ping/',ReadingPingView.as_view(),name="reading-ping"),
    path('v1/reading/stats/',ReadingStatsView.as_view(),name="reading-stats"),
    path('v1/reading/sync/',ReadingSyncView.as_view(),name="reading-sync"),
    path('v1/billing/',CreateChargeView.as_view(),name="pay"),
    path('v1/book/<int:pk>/download_pdf/', ProductViewSet.as_view({'get': 'download_pdf'}), name='book-download-pdf'),
]