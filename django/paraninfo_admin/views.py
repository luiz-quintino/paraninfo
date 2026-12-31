from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from paraninfo_admin.models import tbComissao
import logging
import uuid as uuid_generate # Certifique-se de que o módulo uuid está importado corretamente
from django.urls import reverse
from config.menus import menu_url, MENU_VOLTAR, MENU_CLIENTS_INCLUIR_COMISSAO
from utils import save_log
from django.contrib.auth.decorators import user_passes_test, login_required
from django.db import DatabaseError, transaction
from utils import log_exception_and_save

uuid = ''
logger = logging.getLogger(__name__)


@login_required()
def client_details(request, uuid=None):
    menu_options = [MENU_VOLTAR]

    if uuid:
        # Busca o registro pelo UUID
        comissao = get_object_or_404(tbComissao, uuid=uuid)
    else:
        # Cria um registro vazio para adição
        comissao = tbComissao()

    # Garantir que os campos sejam strings vazias se estiverem None
    comissao.nome_comissao = comissao.nome_comissao or ''
    comissao.cnpj = comissao.cnpj or ''
    comissao.inscricao = comissao.inscricao or ''
    comissao.endereco = comissao.endereco or ''
    comissao.cep = comissao.cep or ''
    comissao.imagem = comissao.imagem or ''
    comissao.presidente = comissao.presidente or 1

    if request.method == 'POST':
        try:
            # Gera um UUID apenas para novos registros
            if not uuid:
                comissao.uuid = str(uuid_generate.uuid4())
                
            # Atualiza ou salva os dados do registro
            comissao.nome_comissao = request.POST.get('nome_comissao')
            comissao.cnpj = request.POST.get('cnpj')
            comissao.inscricao = request.POST.get('inscricao')
            comissao.endereco = request.POST.get('endereco')
            comissao.imagem = request.POST.get('imagem')
            comissao.presidente = request.POST.get('presidente')
            comissao.cep = request.POST.get('cep')
            try:
                with transaction.atomic():
                    comissao.save()
                    save_log(
                        request,
                        description='tbComissao',
                        evento_log_id=20,
                    )
            except DatabaseError as error:
                error_log_ids = log_exception_and_save(
                    request,
                    error,
                    logger,
                    'Falha ao salvar comissão.',
                )
                reference = (
                    f'Procure o administrador e informe o ID do log: '
                    f'{", ".join(map(str, error_log_ids))}.'
                    if error_log_ids
                    else 'Procure o administrador para verificar o erro.'
                )
                messages.error(request, f'Não foi possível salvar o registro. {reference}')
                return render(request, 'paraninfo_admin/client_details.html', {
                    'comissao': comissao,
                    'uuid': uuid,
                    'menu_options': menu_options,
                })

            messages.success(request, "Registro salvo com sucesso!")

            # Redireciona para a página de detalhes do cliente com o UUID
            return redirect('client_details', uuid=comissao.uuid)
        except DatabaseError as error:
            error_log_ids = log_exception_and_save(
                request,
                error,
                logger,
                'Falha ao processar formulário de comissão.',
            )
            reference = (
                f'Procure o administrador e informe o ID do log: '
                f'{", ".join(map(str, error_log_ids))}.'
                if error_log_ids
                else 'Procure o administrador para verificar o erro.'
            )
            messages.error(request, f'Não foi possível processar os dados. {reference}')

    context = {
        'comissao': comissao, 
        'uuid': uuid,
        'menu_options': menu_options
        }
    
    return render(request, 'paraninfo_admin/client_details.html', context)

@login_required
def client_list(request):
    menu_options = [MENU_VOLTAR]
    search_query = request.GET.get('search', '')  # Obtém o texto de busca
    clients = tbComissao.objects.all()  # Obtém todos os registros da tabela tbComissao

    if search_query:
        # Filtrar os registros com base no texto de busca
        clients = clients.filter(
            comissao__icontains=search_query
        ) | clients.filter(
            cnpj__icontains=search_query
        ) | clients.filter(
            inscricao__icontains=search_query
        ) | clients.filter(
            endereco__icontains=search_query
        ) | clients.filter(
            presidente__icontains=search_query
        )

    # TODO need app admin?
    menu_options.append(MENU_CLIENTS_INCLUIR_COMISSAO)
    
    context = {
        'clients': clients, 
        'search_query': search_query,
        'menu_options': menu_options
        }

    return render(request, 'paraninfo_admin/client_list.html', context)
