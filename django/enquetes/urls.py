from django.urls import path

from . import views


app_name = 'enquetes'

urlpatterns = [
    path('', views.enquete_list, name='list'),
    path('incluir/', views.enquete_edit, name='create'),
    path('<int:enquete_id>/editar/', views.enquete_edit, name='edit'),
    path('<int:enquete_id>/resultado/', views.enquete_results, name='results'),
    path('<int:enquete_id>/votar/', views.enquete_vote, name='vote'),
    path('<int:enquete_id>/', views.enquete_detail, name='detail'),
]
