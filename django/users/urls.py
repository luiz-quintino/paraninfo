from django.urls import path
from . import views
from users.views import user_credential

urlpatterns = [
    path('user-list/', views.user_list, name='user_list'),
    path('user-payments/', views.user_payments, name='user_payments'),
    path('user-record/<str:uuid>/', views.user_record, name='user_record'),  
    path('user-record/', views.user_record, name='user_record'),  
    path('invited/', views.invited_view, name='invited'),  # gestão dos convidados
    path('invitation/<uuid:uuid>/', views.invitation_view, name='invitation'),  # registro de novos convidados
    path('invitation/<uuid:uuid>/document/<slug:document_key>/', views.pdf_viewer, name='invitation_document'),
    path('user-record/<uuid:uuid>/document/<int:document_id>/', views.user_document_by_id, name='user_document_by_id'),
    path('user-record/<uuid:uuid>/document/add/', views.add_user_document, name='add_user_document'),
    path('user-record/<uuid:uuid>/document/<slug:document_key>/', views.user_document_view, name='user_document'),
    path('user-credential/<uuid:uuid>/', user_credential, name='user_credential'),
    path('user-products/<uuid:uuid>/', views.user_products, name='user_products'),


]
