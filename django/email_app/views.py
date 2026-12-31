import json
import logging
from html import unescape

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.html import strip_tags

from config.menus import MENU_VOLTAR
from carrocel.rich_text import sanitize_rich_text
from home.models import tbLog, tbSessao
from email_app.models import tbEmail
from users.models import tbAssociados
from utils import log_exception_and_save, save_log
from config.constants import ATIVO
from email.utils import formataddr, parseaddr
from django.conf import settings
from email_app.manage_email import send_paraninfo_email


logger = logging.getLogger(__name__)


def _plain_text_from_rich_text(value):
    plain_text = value.replace('<br>', '\n').replace('</p>', '\n').replace('</div>', '\n')
    return unescape(strip_tags(plain_text)).strip()


def _email_permission(request):
    return bool(getattr(request, 'is_admin', False)) or bool(
        getattr(request, 'is_app_admin', False)
    )


@login_required
def email(request):
    if not _email_permission(request):
        messages.error(request, 'Você não tem permissão para enviar emails.')
        return redirect('user_list')

    associados = tbAssociados.objects.filter(
        comissao=request.comissao,
        situacao=ATIVO,
    ).exclude(email__isnull=True).exclude(email='').order_by('nome_responsavel')

    if request.method == 'POST':
        titulo = request.POST.get('titulo', '').strip()
        conteudo = sanitize_rich_text(request.POST.get('conteudo', ''))
        plain_content = _plain_text_from_rich_text(conteudo)
        try:
            ids = [int(value) for value in request.POST.getlist('associados')]
        except (TypeError, ValueError):
            ids = []

        recipients = list(associados.filter(id__in=set(ids)))
        if not titulo or not plain_content or not recipients:
            messages.error(request, 'Informe título, conteúdo e ao menos um associado.')
            
        else:
            try:
                with transaction.atomic():
                    log_id = save_log(request, 'Envio de email', 21)
                    tbEmail.objects.create(
                        titulo=titulo,
                        conteudo=conteudo,
                        distribuicao=json.dumps(ids),
                        log_id=log_id,
                    )
            except DatabaseError as error:
                error_log_ids = log_exception_and_save(
                    request,
                    error,
                    logger,
                    'Falha ao registrar o envio de email.',
                )
                reference = (
                    f' Informe ao administrador o ID do log: '
                    f'{", ".join(map(str, error_log_ids))}.'
                    if error_log_ids
                    else ' Procure o administrador para verificar o erro.'
                )
                messages.error(request, f'Não foi possível registrar o envio.{reference}')
            else:
                email_result = send_paraninfo_email(
                    request=request,
                    subject=titulo,
                    message_text=plain_content,
                    recipient_list=[record.email for record in recipients],
                    html_message=conteudo,
                )

                if email_result:
                    messages.error(request, email_result["text"])
                else:
                    messages.success(request, 'Email enviado com sucesso.')
                    return redirect('email')

    context = {
        'menu_options': [MENU_VOLTAR, {'name': 'Emails enviados', 'url': '/email/email-list/', 'tip': 'Listar emails enviados'}],
        'associados': associados,
        'titulo': request.POST.get('titulo', ''),
        'conteudo': request.POST.get('conteudo', ''),
        'conteudo_html': sanitize_rich_text(request.POST.get('conteudo', '')),
        'selected_ids': request.POST.getlist('associados'),
    }
    return render(request, 'email_app/email.html', context)


@login_required
def email_list(request):
    if not _email_permission(request):
        messages.error(request, 'Você não tem permissão para consultar emails enviados.')
        return redirect('user_list')

    registros = tbEmail.objects.all()
    context = {
        'menu_options': [MENU_VOLTAR, {'name': 'Novo email', 'url': '/email/email/', 'tip': 'Enviar um novo email'}],
        'emails': registros,
    }
    return render(request, 'email_app/email_list.html', context)


@login_required
def email_detail(request, email_id):
    if not _email_permission(request):
        return JsonResponse({'error': 'Acesso negado.'}, status=403)

    registro = tbEmail.objects.filter(id=email_id).first()
    if not registro:
        return JsonResponse({'error': 'Email não encontrado.'}, status=404)

    try:
        ids = json.loads(registro.distribuicao)
    except (TypeError, json.JSONDecodeError):
        ids = []
    nomes = list(
        tbAssociados.objects.filter(id__in=ids).order_by('nome_responsavel').values_list('nome_responsavel', flat=True)
    )
    log = tbLog.objects.filter(id=registro.log_id).first()
    remetente = 'Não identificado'
    if log:
        sessao_associado = tbSessao.objects.filter(id=log.sessao_ativa_id).select_related('usuario').first()
        if sessao_associado and sessao_associado.usuario:
            remetente = sessao_associado.usuario.nome_responsavel

    return JsonResponse({
        'data': registro.data.strftime('%d/%m/%Y %H:%M'),
        'titulo': registro.titulo,
        'conteudo': registro.conteudo,
        'conteudo_html': sanitize_rich_text(registro.conteudo),
        'distribuicao': nomes,
        'remetente': remetente,
    })
