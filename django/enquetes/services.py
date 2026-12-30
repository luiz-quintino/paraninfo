from django.contrib.auth.models import User
from django.utils import timezone

from config.constants import ATIVO
from users.models import tbAssociados

from .models import tbEnquete, tbVotos


STAFF_GROUPS = ('staff', 'master', 'app-admin', 'sys-admin')


def is_enquete_staff(request):
    return bool(request.user.is_authenticated and getattr(request, 'is_admin', False))


def is_visible_to_user(enquete, request):
    if (
        not request.user.is_authenticated
        or getattr(request, 'comissao', None) != enquete.comissao_id
    ):
        return False
    if is_enquete_staff(request):
        return True
    return (
        enquete.votacao_aberta
        and not enquete.somente_staff
        and (voting_is_open(enquete) or results_are_available(enquete))
    )


def is_eligible_voter(enquete, request):
    if (
        not request.user.is_authenticated
        or getattr(request, 'comissao', None) != enquete.comissao_id
        or not getattr(request, 'user_id', None)
    ):
        return False
    if enquete.somente_staff and not is_enquete_staff(request):
        return False
    return tbAssociados.objects.filter(
        id=request.user_id,
        comissao=enquete.comissao_id,
        situacao__iexact=ATIVO,
    ).exists()


def voting_is_open(enquete, current_time=None):
    current_time = current_time or timezone.now()
    return (
        enquete.votacao_aberta
        and not enquete.encerrada_por_maioria
        and enquete.inicio <= current_time < enquete.fim
    )


def results_are_available(enquete, current_time=None):
    current_time = current_time or timezone.now()
    return enquete.encerrada_por_maioria or current_time >= enquete.fim


def has_voted(enquete, associado_id):
    return tbVotos.objects.filter(
        enquete_id=enquete.id,
        associado_id=associado_id,
    ).exists()


def eligible_associates(enquete):
    associates = tbAssociados.objects.filter(
        comissao=enquete.comissao_id,
        situacao__iexact=ATIVO,
    )
    if enquete.somente_staff:
        staff_uuids = User.objects.filter(
            groups__name__in=STAFF_GROUPS,
        ).values_list('last_name', flat=True)
        associates = associates.filter(uuid__in=staff_uuids)
    return associates


def majority_threshold(population, voting_type):
    if voting_type == 1:
        return population // 2 + 1
    if voting_type == 2:
        return (population * 2) // 3 + 1
    return None


def popup_enquetes(request, current_time=None):
    if not request.user.is_authenticated or not getattr(request, 'comissao', None):
        return []
    if not tbAssociados.objects.filter(
        id=getattr(request, 'user_id', None),
        comissao=request.comissao,
        situacao__iexact=ATIVO,
    ).exists():
        return []

    current_time = current_time or timezone.now()
    deferred_ids = request.session.get('enquete_popup_adiadas', [])
    enquetes = tbEnquete.objects.filter(
        comissao_id=request.comissao,
        votacao_aberta=True,
        mostrar_popup=True,
        encerrada_por_maioria=False,
        inicio__lte=current_time,
        fim__gt=current_time,
    ).exclude(
        id__in=tbVotos.objects.filter(
            associado_id=request.user_id,
        ).values('enquete_id')
    ).exclude(id__in=deferred_ids).prefetch_related('opcoes').order_by('inicio', 'id')

    if not is_enquete_staff(request):
        enquetes = enquetes.filter(somente_staff=False)

    return list(enquetes)
