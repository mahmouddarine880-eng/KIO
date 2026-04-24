from django.contrib import admin
from django.urls import path, include
from rest_framework import permissions
from drf_yasg.views import get_schema_view
from drf_yasg import openapi

from users.views import CustomLoginView, CustomTokenRefreshView

schema_view = get_schema_view(
    openapi.Info(
        title="AI Recruitment System API",
        default_version='v1',
        description="الكتالوج التفاعلي لـ APIs مشروع التخرج - Backend",
        contact=openapi.Contact(email="admin@reqsys.local"),
    ),
    public=True,
    permission_classes=(permissions.AllowAny,),
)

urlpatterns = [
    path('admin/', admin.site.urls),

    # App routers
    path('api/users/', include('users.urls')),
    path('api/projects/', include('projects.urls')),
    path('api/submissions/', include('submissions.urls')),

    # Root-level token endpoints (kept for backward compatibility, same custom views)
    path('api/token/', CustomLoginView.as_view(), name='token_obtain_pair'),
    path('api/token/refresh/', CustomTokenRefreshView.as_view(), name='token_refresh'),

    # Swagger docs
    path('swagger/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
]
