from django.urls import path

from . import views

app_name = 'carrocel'

urlpatterns = [
    path('', views.carrocel_home, name='home'),
    path('imagem/<int:image_id>/', views.carrocel_image, name='image'),
    path('<int:carrocel_id>/like/', views.toggle_like, name='like'),
    path('<int:carrocel_id>/comentario/', views.add_comment, name='comment'),
    path('gerenciar/', views.carousel_list, name='list'),
    path('gerenciar/incluir/', views.carousel_edit, name='create'),
    path('gerenciar/<int:carrocel_id>/', views.carousel_edit, name='edit'),
]
