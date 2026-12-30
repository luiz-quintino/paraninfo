from django.contrib.auth import views as auth_views
from django.contrib import admin
from django.urls import include, path, re_path
from django.http import Http404

from django.conf import settings
from django.conf.urls.static import static
from django.contrib.staticfiles.urls import staticfiles_urlpatterns


def private_media_not_found(request):
    raise Http404(request.path)


urlpatterns = [
    # Rota para home projeto Django
    path("", include("home.urls")),  # Inclui as URLs do app home
    path('admin/', admin.site.urls),  # Acessar o admin do Django
    path("credential/", include("credential.urls")),  # Inclui as URLs do app credential
    path('users/', include('users.urls')),  # Inclui o app users
    path('email/', include('email_app.urls')),  # Inclui o app email_app  # Inclui as URLs do app users
    path('paraninfo-admin/', include('paraninfo_admin.urls')),  # Inclui as URLs do app users
    path('transaction/', include('transaction.urls')),  # Inclui as URLs do app users
    path('balance/', include('balance.urls', namespace='balance')),  # Inclui as URLs do app contabilidade
    path('balance-closing-jobs/', include('closing_jobs.urls', namespace='closing_jobs')),
    path('products/', include('products.urls')),
    path('carrocel/', include('carrocel.urls', namespace='carrocel')),
    path('enquetes/', include('enquetes.urls', namespace='enquetes')),
    path('certificate/', include('certificate.urls')),
    re_path(
        r'^media/[0-9]+/(?:comprovantes|documentos)(?:/|$)',
        private_media_not_found,
    ),
    re_path(
        r'^media/[0-9]+/img/carrocel_[^/]+$',
        private_media_not_found,
    ),

]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
