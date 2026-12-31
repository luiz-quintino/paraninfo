import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.db.models import Count, F, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from config.menus import MENU_VOLTAR

from .forms import EnqueteForm
from .models import tbEnquete, tbOpcoes, tbVotos
from .services import (
    eligible_associates,
    has_voted,
    is_enquete_staff,
    is_eligible_voter,
    is_visible_to_user,
    majority_threshold,
    popup_enquetes,
    results_are_available,
    voting_is_open,
)
from utils import log_exception_and_save


logger = logging.getLogger(__name__)


def _require_commission(request):
    if not request.user.is_authenticated or not getattr(request, 'comissao', None):
        raise PermissionDenied


def _get_enquete(request, enquete_id):
    _require_commission(request)
    return get_object_or_404(
        tbEnquete.objects.prefetch_related('opcoes'),
        id=enquete_id,
        comissao_id=request.comissao,
    )


def _safe_next_url(request):
    next_url = request.POST.get('next', '')
    if url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return reverse('enquetes:list')


def _page_context(request, **context):
    context['poll_popup_queue'] = popup_enquetes(request)
    context['show_enquete_messages'] = True
    return context


def _render_editor(request, form, enquete=None):
    menu_options = [MENU_VOLTAR]
    return render(request, 'enquetes/editor.html', _page_context(
        request,
        form=form,
        enquete=enquete,
        menu_options=menu_options,
    ))


@login_required
def enquete_list(request):
    _require_commission(request)
    current_time = timezone.now()
    staff = is_enquete_staff(request)
    enquetes = tbEnquete.objects.filter(
        comissao_id=request.comissao,
    ).order_by('-fim', '-data', '-id')
    if not staff:
        enquetes = enquetes.filter(
            votacao_aberta=True,
            somente_staff=False,
        ).filter(
            Q(inicio__lte=current_time, fim__gt=current_time)
            | Q(encerrada_por_maioria=True)
            | Q(fim__lte=current_time)
        )

    polls = list(enquetes)
    vote_counts = {}
    if polls:
        vote_counts = {
            item['enquete_id']: item['total']
            for item in tbVotos.objects.filter(
                enquete_id__in=[poll.id for poll in polls],
            ).values('enquete_id').annotate(total=Count('id'))
        }

    for poll in polls:
        poll.votes_count = vote_counts.get(poll.id, 0)
        poll.is_open_now = voting_is_open(poll, current_time)
        poll.is_closed = results_are_available(poll, current_time)
        poll.results_available = poll.is_closed
        poll.can_edit = staff and poll.votes_count == 0

    menu_options = [MENU_VOLTAR]
    if staff:
        menu_options.append({
            'name': 'Incluir enquete',
            'url': reverse('enquetes:create'),
            'color': "#fab5bc" 
        })
    return render(request, 'enquetes/list.html', _page_context(
        request,
        enquetes=polls,
        is_staff=staff,
        menu_options=menu_options,
    ))


@login_required
def enquete_edit(request, enquete_id=None):
    _require_commission(request)
    if not is_enquete_staff(request):
        raise PermissionDenied

    enquete = _get_enquete(request, enquete_id) if enquete_id is not None else None
    initial = {}
    if enquete:
        initial = {
            'titulo': enquete.titulo,
            'descricao': enquete.descricao,
            'opcoes_texto': '\n'.join(option.opcao for option in enquete.opcoes.all()),
            'multiplas_respostas': enquete.multiplas_respostas,
            'tipo_de_votacao': enquete.tipo_de_votacao,
            'somente_staff': enquete.somente_staff,
            'votacao_aberta': enquete.votacao_aberta,
            'inicio': timezone.localtime(enquete.inicio),
            'fim': timezone.localtime(enquete.fim),
            'mostrar_popup': enquete.mostrar_popup,
        }

    form = EnqueteForm(request.POST or None, initial=initial)
    if request.method != 'POST':
        if enquete and tbVotos.objects.filter(enquete_id=enquete.id).exists():
            messages.error(request, 'Enquetes com votos registrados não podem ser editadas.')
            return redirect('enquetes:list')
        return _render_editor(request, form, enquete)

    if not form.is_valid():
        return _render_editor(request, form, enquete)

    cleaned = form.cleaned_data
    is_new = enquete is None
    try:
        with transaction.atomic():
            if enquete:
                enquete = tbEnquete.objects.select_for_update().get(
                    id=enquete.id,
                    comissao_id=request.comissao,
                )
                if tbVotos.objects.filter(enquete_id=enquete.id).exists():
                    form.add_error(None, 'Enquetes com votos registrados não podem ser editadas.')
                    return _render_editor(request, form, enquete)
            else:
                enquete = tbEnquete(comissao_id=request.comissao)

            if is_new:
                enquete.data = timezone.localdate()
            enquete.titulo = cleaned['titulo']
            enquete.descricao = cleaned['descricao']
            enquete.multiplas_respostas = cleaned['multiplas_respostas']
            enquete.tipo_de_votacao = cleaned['tipo_de_votacao']
            enquete.somente_staff = cleaned['somente_staff']
            enquete.votacao_aberta = cleaned['votacao_aberta']
            enquete.encerrada_por_maioria = False
            enquete.inicio = cleaned['inicio']
            enquete.fim = cleaned['fim']
            enquete.mostrar_popup = cleaned['mostrar_popup']
            enquete.save()

            if not is_new:
                tbOpcoes.objects.filter(enquete_id=enquete.id).delete()
            tbOpcoes.objects.bulk_create([
                tbOpcoes(enquete=enquete, opcao=option, votos=0)
                for option in cleaned['opcoes_texto']
            ])
    except DatabaseError as error:
        error_log_ids = log_exception_and_save(
            request,
            error,
            logger,
            'Falha ao salvar enquete.',
        )
        reference = (
            f' Informe ao administrador o ID do log: {", ".join(map(str, error_log_ids))}.'
            if error_log_ids
            else ' Procure o administrador para verificar o erro.'
        )
        messages.error(request, f'Não foi possível salvar a enquete.{reference}')
        return _render_editor(request, form, enquete)

    messages.success(request, 'Enquete salva com sucesso.')
    return redirect('enquetes:list')


@login_required
def enquete_detail(request, enquete_id):
    enquete = _get_enquete(request, enquete_id)
    if not is_visible_to_user(enquete, request):
        raise Http404('Enquete não encontrada.')

    staff = is_enquete_staff(request)
    eligible = is_eligible_voter(enquete, request)
    voted = eligible and has_voted(enquete, request.user_id)
    enquete.is_open_now = voting_is_open(enquete)
    enquete.results_available = results_are_available(enquete)
    enquete.can_vote = eligible and enquete.is_open_now and not voted
    enquete.can_edit = staff and not tbVotos.objects.filter(enquete_id=enquete.id).exists()
    menu_options = [
        MENU_VOLTAR,
    ]
    if enquete.can_edit:
        menu_options.append({
            'name': 'Editar enquete',
            'url': reverse('enquetes:edit', kwargs={'enquete_id': enquete.id}),
            'color': "#fab5bc"
        })
    return render(request, 'enquetes/detail.html', _page_context(
        request,
        enquete=enquete,
        has_voted=voted,
        menu_options=menu_options,
    ))


@login_required
@never_cache
def enquete_results(request, enquete_id):
    enquete = _get_enquete(request, enquete_id)
    if not is_visible_to_user(enquete, request):
        raise Http404('Enquete não encontrada.')
    if not results_are_available(enquete):
        raise PermissionDenied

    votes = tbVotos.objects.filter(enquete_id=enquete.id)
    return JsonResponse({
        'titulo': enquete.titulo,
        'descricao': enquete.descricao,
        'multiplas_respostas': enquete.multiplas_respostas,
        'opcoes': [
            {'opcao': option.opcao, 'votos': option.votos}
            for option in enquete.opcoes.all()
        ],
        'total_votantes': votes.count(),
        'votos_em_branco': votes.filter(em_branco=True).count(),
    })


@login_required
@require_POST
def enquete_vote(request, enquete_id):
    enquete = _get_enquete(request, enquete_id)
    if not is_visible_to_user(enquete, request):
        raise Http404('Enquete não encontrada.')
    if not is_eligible_voter(enquete, request):
        raise PermissionDenied

    action = request.POST.get('action')
    if action == 'defer':
        if not enquete.mostrar_popup or not voting_is_open(enquete):
            raise PermissionDenied
        deferred_ids = request.session.get('enquete_popup_adiadas', [])
        if enquete.id not in deferred_ids:
            request.session['enquete_popup_adiadas'] = [*deferred_ids, enquete.id]
        return redirect(_safe_next_url(request))

    if action not in ('vote', 'blank'):
        messages.error(request, 'Ação de votação inválida.')
        return redirect(_safe_next_url(request))

    selected_raw = request.POST.getlist('opcoes')
    try:
        selected_ids = [int(option_id) for option_id in selected_raw]
    except (TypeError, ValueError):
        messages.error(request, 'As opções selecionadas são inválidas.')
        return redirect(_safe_next_url(request))
    if len(set(selected_ids)) != len(selected_ids):
        messages.error(request, 'Uma opção não pode ser selecionada mais de uma vez.')
        return redirect(_safe_next_url(request))

    already_voted = False
    validation_error = None
    try:
        with transaction.atomic():
            locked_poll = tbEnquete.objects.select_for_update().get(
                id=enquete.id,
                comissao_id=request.comissao,
            )
            if not is_eligible_voter(locked_poll, request):
                raise PermissionDenied
            if not voting_is_open(locked_poll):
                raise PermissionDenied
            already_voted = tbVotos.objects.filter(
                enquete_id=locked_poll.id,
                associado_id=request.user_id,
            ).exists()
            if not already_voted:
                if action == 'vote':
                    if not selected_ids:
                        validation_error = 'Selecione ao menos uma opção.'
                    elif not locked_poll.multiplas_respostas and len(selected_ids) != 1:
                        validation_error = 'Esta enquete aceita somente uma resposta.'
                    else:
                        options = list(tbOpcoes.objects.filter(
                            enquete_id=locked_poll.id,
                            id__in=selected_ids,
                        ))
                        if len(options) != len(selected_ids):
                            validation_error = 'Uma ou mais opções não pertencem a esta enquete.'
                        else:
                            tbVotos.objects.create(
                                enquete=locked_poll,
                                associado_id=request.user_id,
                                data=timezone.now(),
                                em_branco=False,
                            )
                            tbOpcoes.objects.filter(
                                enquete_id=locked_poll.id,
                                id__in=selected_ids,
                            ).update(votos=F('votos') + 1)
                else:
                    tbVotos.objects.create(
                        enquete=locked_poll,
                        associado_id=request.user_id,
                        data=timezone.now(),
                        em_branco=True,
                    )

            if not already_voted and validation_error is None and locked_poll.tipo_de_votacao:
                total_voters = tbVotos.objects.filter(
                    enquete_id=locked_poll.id,
                ).count()
                population = eligible_associates(locked_poll).count()
                threshold = majority_threshold(
                    population,
                    locked_poll.tipo_de_votacao,
                )
                if threshold is not None and total_voters >= threshold:
                    locked_poll.encerrada_por_maioria = True
                    locked_poll.save(update_fields=['encerrada_por_maioria'])
    except DatabaseError as error:
        error_log_ids = log_exception_and_save(
            request,
            error,
            logger,
            f'Falha ao registrar voto na enquete {enquete.id}.',
        )
        reference = (
            f' Informe ao administrador o ID do log: {", ".join(map(str, error_log_ids))}.'
            if error_log_ids
            else ' Procure o administrador para verificar o erro.'
        )
        messages.error(request, f'Não foi possível registrar seu voto.{reference}')
        return redirect(_safe_next_url(request))

    if already_voted:
        messages.info(request, 'Seu voto já foi registrado.')
    elif validation_error:
        messages.error(request, validation_error)
    else:
        messages.success(request, 'Sua resposta foi registrada.')
    return redirect(_safe_next_url(request))
