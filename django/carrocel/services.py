from django.db.models import Q
from django.utils import timezone

from .models import tbCarrocel


def visible_carousels(request, current_time=None):
    if not request.user.is_authenticated or not getattr(request, 'comissao', None):
        return tbCarrocel.objects.none()

    current_time = current_time or timezone.now()
    carousels = tbCarrocel.objects.filter(
        comissao_id=request.comissao,
        inicio__lte=current_time,
        validade__gte=current_time,
    )
    if not getattr(request, 'is_admin', False):
        carousels = carousels.filter(privado=False)
    return carousels.order_by('inicio', 'id')


def has_visible_carousels(request, current_time=None):
    return visible_carousels(request, current_time).filter(
        imagens__isnull=False,
    ).exists()
