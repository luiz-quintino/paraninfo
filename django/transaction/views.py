from django.shortcuts import render, redirect
from django.contrib import messages
from django.core.files.storage import FileSystemStorage
from django.contrib.auth.decorators import user_passes_test, login_required
from django.shortcuts import render, get_object_or_404, redirect
from django.db.models import OuterRef, Subquery
from django.db import transaction as db_transaction
from django.db import DatabaseError
from django.http import (
    FileResponse,
    Http404,
    HttpResponseBadRequest,
    HttpResponseForbidden,
    JsonResponse,
)
from django.shortcuts import get_object_or_404
from django.db.models import Q
from django.conf import settings
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
import uuid
import pandas as pd
import json
import os
import re
import logging
from .models import lsttransacao, tbExtratoConfig, tbExtrato, tbBoleto, tbComissao, lstBoletoStatus
from users.models import tbAssociados
from config.constants import MESSAGE_TYPE_INFO, \
                                MESSAGE_TYPE_ERROR, \
                                    MESSAGE_TYPE_WARNING, \
                                        MESSAGE_TYPE_SUCCESS, \
                                            MESSAGE_TYPE_CONFIRM

from utils import (
    convert_date,
    log_exception_and_save,
    save_log,
    get_user_by_responsible_name,
    is_app_admin,
    is_admin,
    user_role,
    ATIVO,
)

from .services.imports import process_sicoob_input_txt, process_sicoob_input_xls, import_boletos_xls, identify_transaction
from .attachments import get_comprovante_details, get_media_file_path
from products.models import tbMediaFiles
from upload_limits import document_size_error, image_size_error
                    
from config.menus import    MENU_VOLTAR, \
                            MENU_BALANCE_IMPORTAR_EXTRATO, \
                            MENU_BALANCE_ENTRADA_MANUAL, \
                            MENU_BALANCE_CLASSIFICAR_MOVIMENTACAO, \
                            MENU_BALANCE_ACEITAR_ENTRADAS_EXTRATO, \
                            MENU_BALANCE_ACEITAR_EXTRATO, \
                            MENU_BALANCE_EXTRATO, \
                            MENU_BALANCE_SALVAR_MOVIMENTACOES, \
                            MENU_BALANCE_REVISAR_ANALISE, \
                            MENU_BALANCE_FECHAR_ANALISE, \
                            MENU_BALANCE_BOLETO, \
                            MENU_BALANCE_BOLETO_ADICIONAR, \
                            MENU_BALANCE_BOLETO_MANUAL, \
                            MENU_BALANCE_BOLETO_IMPORTAR, \
                            MENU_BALANCE_BOLETO_SALVAR, \
                            MENU_BALANCE_FECHAR_ANALISE_CONFIRMAR, \
                            MENU_BALANCE_REJEITAR_MOVIMENTACAO


ASSOCIATION_ROLES = {'presidente', 'vice-presidente', 'tesoureiro'}
REVIEW_ROLES = {'presidente', 'vice-presidente', 'conselho fiscal'}
FINANCE_ROLES = ASSOCIATION_ROLES | REVIEW_ROLES
logger = logging.getLogger(__name__)


def parse_duplicate_ids(value):
    duplicate_ids = {}
    if not value:
        return duplicate_ids

    for item in value.split(','):
        parts = item.split(':')
        if len(parts) != 2 or not all(re.fullmatch(r'[0-9]+', part) for part in parts):
            raise ValueError('Formato inválido para IDs duplicados.')

        new_id, original_id = (int(part) for part in parts)
        if new_id <= 0 or original_id <= 0 or new_id in duplicate_ids:
            raise ValueError('IDs duplicados inválidos.')
        duplicate_ids[new_id] = original_id

    return duplicate_ids


def has_finance_role(request, roles=FINANCE_ROLES):
    return user_role(request) in roles or is_app_admin(request)


@login_required()
def boleto_manual_view(request):
    """
        Adiciona boleto manualmente
    """
    message = {'type': 'info', 'text': '', 'title': 'Boleto manual', 'function': ''}
    
    # Cria side menu
    menu_options = [
        MENU_VOLTAR,
        MENU_BALANCE_EXTRATO,
        MENU_BALANCE_BOLETO_SALVAR
    ]
    message['title'] = 'Adição manual de boletos'

    associados = tbAssociados.objects.filter(
            comissao=request.comissao,
            situacao=ATIVO,  # Filtra apenas associados ativos
            ).order_by('nome_responsavel')
    
    mensalidade = 0.0
    mensagem = ''

    config = tbComissao.objects.filter(id=request.comissao).first()  # Pega a configuração da comissão atual
    dia_vencimento = config.dia_vencimento if config and config.dia_vencimento else 10
    dt_vencimento = datetime.now().date().replace(day=dia_vencimento)
    if dt_vencimento < datetime.now().date():
        # Se o dia de vencimento já passou este mês, define para o próximo mês
        if dt_vencimento.month == 12:
            dt_vencimento = dt_vencimento.replace(year=dt_vencimento.year + 1, month=1)
        else:
            dt_vencimento = dt_vencimento.replace(month=dt_vencimento.month + 1)

    tp_boleto = config.tipo_boleto.tipo if config and config.tipo_boleto else 'mensal'
    valor_tx_boleto = config.valor_taxa_boleto if config and config.valor_taxa_boleto else 0.0
    incluir_tx_boleto = config.incluir_tx_boleto if config else False

    mensalidade = config.valor_mensalidade if config and config.valor_mensalidade else 0.0
    mensalidade_reajuste = config.valor_mensalidade_reajuste if config and config.valor_mensalidade_reajuste else 0.0
    mensalidade_atual = mensalidade_reajuste if mensalidade_reajuste > mensalidade else mensalidade
    
    if incluir_tx_boleto:
        mensalidade_atual += valor_tx_boleto
        mensagem += f'Incluída taxa de boleto no valor de R$ {valor_tx_boleto:.2f}.'

    config = {
        'dia_vencimento': dia_vencimento,
        'valor_taxa_boleto': valor_tx_boleto,
        'incluir_tx_boleto': incluir_tx_boleto,
        'valor_boleto': mensalidade_atual
    }
    
    # Cria dict com associados e seus códigos
    tabela_associados = { str(associado.id): {'codigo': associado.codigo_associado, 'nome':associado.nome_responsavel} for associado in associados }
    editable_columns = {0:0, 1:1, 2:2, 3:3, 4:4, 5:5, 6:6, 7:7, 8:8, 9:9}  # Índices das colunas editáveis (0-based)
    
    lista_boletos = [{
                'data': f'{datetime.now().date():%d/%m/%Y}',  # Data atual formatada como dd/mm/yyyy,
                'documento': '',
                'nosso_numero': '',
                'associado': '',
                'valor_boleto': f'{mensalidade_atual:.2f}'.replace('.', ','),  # Valor do boleto formatado com duas casas decimais
                'dt_vencimento': f'{dt_vencimento:%d/%m/%Y}',
                'valor_pago': '',
                'dt_pagamento': '',
                'mensagem': mensagem,  # Mensagem do boleto
                'situacao': 'novo',  # Status do boleto
            }]

    df_boletos = pd.DataFrame(lista_boletos)

    context = {
        'menu_options': menu_options,
        'message': message,
        'boletos': df_boletos,
        'tabela_associados': tabela_associados,
        'config': config,
        'editable_columns': editable_columns,
    }

    return render(request, 'boleto_manual.html', context)
    
@login_required()
def boleto_view(request):
    """
        Cria e faz gestão de boletos de mensalidades
    """
    message = {'type': 'info', 'text': '', 'title': 'Boleto', 'function': ''}
    is_data_empty = True
    
    # Cria side menu
    menu_options = [
        MENU_VOLTAR,
        MENU_BALANCE_EXTRATO,
        MENU_BALANCE_BOLETO_ADICIONAR, 
        MENU_BALANCE_BOLETO_MANUAL,
        MENU_BALANCE_BOLETO_IMPORTAR, 
        MENU_BALANCE_BOLETO_SALVAR, 
    ]

    lista_boletos = []

    
    # ///////////////// MOSTRA BOLETOS ABERTOS /////////////////
    message['title'] = 'Boletos criados'
    # lê os boletos da comissão com status = 1:novo, 2: aberto e 3: atrasado
    boletos = tbBoleto.objects.filter(
            comissao_id=request.comissao,
            boleto_status__status__in=['novo', 'aberto', 'atrasado', 'pago', 'importado']
        ).order_by('id')
    
    # Verifica se existem boletos abertos
    if boletos.exists():
        # Converte o queryset em uma lista de dicionários
        for boleto in boletos:
            lista_boletos.append({
                'data': f'{boleto.data:%d/%m/%Y}',  # Data atual formatada como dd/mm/yyyy
                'documento': boleto.documento if boleto.documento else '',  # Documento do boleto
                'nosso_numero': boleto.nosso_numero.strip() if boleto.nosso_numero else '',
                'associado': str(boleto.associado.nome_responsavel) if boleto.associado else '',
                'valor_boleto': f'{boleto.valor_boleto:.2f}'.replace('.', ',') if boleto.valor_boleto else '',  # Valor do boleto formatado com duas casas decimais
                'dt_vencimento': f'{boleto.dt_vencimento:%d/%m/%Y}',  # Data de vencimento formatada
                'valor_pago': f'{boleto.valor_pg:.2f}'.replace('.', ',') if boleto.valor_pg else '',
                'dt_pagamento': boleto.dt_pagamento.strftime('%d/%m/%Y') if boleto.dt_pagamento else '',
                'mensagem': boleto.mensagem if boleto.mensagem else '',
                'situacao': boleto.boleto_status.status if boleto.boleto_status else 'desconhecido',  # Status do boleto
            })

    if request.method == 'POST':
        # ///////////////// ADICIONA NOVOS BOLETO EM LOTE /////////////////
        if request.POST.get('novo_boleto', ''):
            message['title'] = 'Preparar novos boletos a serem adicionados'
            mensalidade = 0.0
            mensagem = ''

            config = tbComissao.objects.filter(id=request.comissao).first()  # Pega a configuração da comissão atual
            dia_vencimento = config.dia_vencimento if config and config.dia_vencimento else 10
            dt_vencimento = datetime.now().date().replace(day=dia_vencimento)
            tp_boleto = config.tipo_boleto.tipo if config and config.tipo_boleto else 'mensal'
            valor_tx_boleto = config.valor_taxa_boleto if config and config.valor_taxa_boleto else 0.0
            incluir_tx_boleto = config.incluir_tx_boleto if config else False
            
            mensalidade = config.valor_mensalidade if config and config.valor_mensalidade else 0.0
            mensalidade_reajuste = config.valor_mensalidade_reajuste if config and config.valor_mensalidade_reajuste else 0.0
            mensalidade_atual = mensalidade_reajuste if mensalidade_reajuste > mensalidade else mensalidade
            
            if tp_boleto == 'mensal':
                # Gera boletos para todos os associados mensalmente
                resumo_associado = tbAssociados.objects.filter(
                    comissao=request.comissao,
                    situacao=ATIVO,  # Filtra apenas associados ativos
                    ).order_by('id')

            else:
                # Gera boletos para associados somento se estiver com mais de 20% do valor da mensalidade em aberto
                mensalidade20 = mensalidade * 0.2  # 20% do valor da mensalidade
                resumo_associado = tbAssociados.objects.filter(
                    comissao=request.comissao,
                    situacao=ATIVO,  # Filtra apenas associados ativos
                    resumo_associado__valor_em_aberto__gt=mensalidade20
                        ).annotate(
                            valor_em_aberto=Subquery(
                                tbAssociados.objects.filter(id=OuterRef('id')).values('resumo_associado__valor_em_aberto')[:1]
                            )
                        ).order_by('id')
                mensalidade_atual = mensalidade  # Usa o valor anterior da mensalidade
            
            if incluir_tx_boleto:
                mensalidade_atual += valor_tx_boleto
                mensagem += f'Incluída taxa de boleto no valor de R$ {valor_tx_boleto:.2f}.'	

            # -------------cria registro de boleto     
            if resumo_associado.exists():
                # Cria um novo boleto para cada associado com pagamento em aberto
                for associado in resumo_associado:
                    lista_boletos.append({
                        'data': f'{datetime.now().date():%d/%m/%Y}',  # Data atual formatada como dd/mm/yyyy,
                        'documento': associado.codigo_associado,
                        'nosso_numero': '',
                        'associado': associado,
                        'valor_boleto': f'{mensalidade_atual:.2f}'.replace('.', ','),  # Valor do boleto formatado com duas casas decimais
                        'dt_vencimento': f'{dt_vencimento:%d/%m/%Y}',
                        'valor_pago': '',
                        'dt_pagamento': '',
                        'mensagem': mensagem,  # Mensagem do boleto
                        'situacao': 'novo',  # Status do boleto
                    })
                
                #     message['text'] = f'Foram criados {resumo_associado.count()} boletos para associados com pagamento em aberto.'
                #     message['type'] = MESSAGE_TYPE_INFO
                
            else:
                message['text'] = 'Não existem boletos para serem gerados.'
                message['type'] = MESSAGE_TYPE_WARNING

         # ///////////////// IMPORTAR BOLETOS DE ARQUIVO /////////////////
        elif request.POST.get('importar_boleto', ''):
            message['title'] = 'Importa boletos de arquivo'
            file = 'media/2507_boletos.xls'

            df, error = import_boletos_xls(file)

            if error:
                message['text'] = error
                message['type'] = MESSAGE_TYPE_ERROR

            else:
                # Gera lista de boletos existentes no db
                documento_list = {}
                for id, boleto in enumerate(lista_boletos):
                    if boleto['documento'] not in documento_list:
                        documento_list[boleto['documento']] = []
                    documento_list[boleto['documento']].append(id)

                # documento_list = { boleto['documento']:id for id, boleto in enumerate(lista_boletos)  }

                # print(lista_boletos)
                # print(documento_list)
                for boleto_ in df.itertuples(index=False):
                    # Verifica se o boleto já existe no banco de dados
                    documento = boleto_.documento if boleto_.documento else ''
                    documento = str(int(documento)) if type(documento) == float else documento  # Converte para inteiro se for um número válido
                    print(type(documento), f'{20*'/'}')

                    document_exist = False
                    if documento in documento_list:
                        # Procura por boletos com o mesmo documento, vencimento e valor
                        for idx in documento_list[documento]:
                            existing_boleto = lista_boletos[idx]
                            if existing_boleto['dt_vencimento'] == f'{boleto_.vencimento:%d/%m/%Y}' and \
                                existing_boleto['valor_boleto'] == f'{boleto_.valor_boleto:.2f}'.replace('.', ','):
                                document_exist = True

                                # Se o documento já existe, atualiza os campos necessários
                                boleto_existente = lista_boletos[documento_list[documento][idx]]
                                boleto_existente['nosso_numero'] = boleto_.nosso_numero if boleto_.nosso_numero else ''  # Atualiza nosso número
                                boleto_existente['dt_vencimento'] = f'{boleto_.vencimento:%d/%m/%Y}'  # Atualiza data de vencimento
                                boleto_existente['valor_boleto'] = f'{boleto_.valor_boleto:.2f}'.replace('.', ',') if boleto_.valor_boleto else ''  # Atualiza valor do boleto  
                                boleto_existente['dt_pagamento'] = boleto_.dt_pagamento.strftime('%d/%m/%Y') if boleto_.dt_pagamento else ''  # Atualiza data de pagamento
                                boleto_existente['valor_pago'] = f'{boleto_.valor_pago:.2f}'.replace('.', ',') if boleto_.valor_pago else ''  # Atualiza valor pago
                                boleto_existente['situacao'] = 'pago' if boleto_existente['valor_pago'] else boleto_existente['situacao']  # Atualiza status do boleto
                                 # Remove o indice do documento da lista para evitar duplicatas
                                documento_list[documento].pop(idx) 
                                if not documento_list[documento]:
                                    documento_list.pop(documento)
                                break

                    if not document_exist:
                        lista_boletos.append({
                            'data': f'{boleto_.dt_prev_credito:%d/%m/%Y}',  # Data atual formatada como dd/mm/yyyy,
                            'documento': documento,  # Documento do boleto
                            'nosso_numero': boleto_.nosso_numero if boleto_.nosso_numero else '',  # Nosso número do boleto
                            'associado': boleto_.associado.strip().title() if boleto_.associado else '',  # Nome do associado
                            'valor_boleto': f'{boleto_.valor_boleto:.2f}'.replace('.',',') if boleto_.valor_boleto else '',  # Valor do boleto
                            'dt_vencimento': f'{boleto_.vencimento:%d/%m/%Y}',
                            'valor_pago': f'{boleto_.valor_pago:.2f}'.replace('.',',') if boleto_.valor_pago else '',  # Valor pago do boleto
                            'dt_pagamento': boleto_.dt_pagamento.strftime('%d/%m/%Y') if boleto_.dt_pagamento else '',  # Data de pagamento formatada
                            'mensagem': '',  # Mensagem do boleto
                            'situacao': 'importado',  # Status do boleto
                        })

        # ///////////////// SALVAR BOLETOS CRIADOS OU MODIFICADOS /////////////////
        elif request.POST.get('salvar_boleto', ''):
            # Salvar boletos no banco de dados
            lista_boletos = json.loads(request.session['lista_boletos'])    # Recupera boletos da sessão

            linhas_ignoradas = request.POST.get('linhasIgnoradas') # IDs ignorados
            if linhas_ignoradas:
                linhas_ignoradas = json.loads(linhas_ignoradas)
            else:
                linhas_ignoradas = []

            linhas_canceladas = request.POST.get('linhasCanceladas') # IDs cancelados
            if linhas_canceladas:
                linhas_canceladas = json.loads(linhas_canceladas)
            else:
                linhas_canceladas = []

            linhas_modificadas = request.POST.get('linhasModificadas') # IDs modificados
            if linhas_modificadas:
                linhas_modificadas = json.loads(linhas_modificadas)
            else:
                linhas_modificadas = []

            linhas_modificadas = {linha['id']:linha for linha in linhas_modificadas}

            count_add = 0
            count_ignored = 0
            count_updated = 0
            count_canceled = 0

            if lista_boletos:
                log_criacao = save_log(request,
                    description='tBboleto',
                    evento_log_id=12  # log: Criação de boleto
                )
                
                for indice, boleto in enumerate(lista_boletos):
                    # Verifica se a linha do boleto foi ignorada
                    if (indice + 1) in linhas_ignoradas:
                        count_ignored += 1
                        continue
                    
                    # Verifica se o boleto já existe
                    existing_boleto =  tbBoleto.objects.filter(
                        comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id
                        documento=boleto['documento'],
                        dt_vencimento=convert_date(boleto['dt_vencimento']),
                        boleto_status__status__in=['novo', 'aberto', 'atrasado', 'pago', 'importado'],
                        # valor_boleto=float(boleto['valor_boleto'].replace(',', '.'))
                    ).first()
                    
                    ''' existing_boleto = lista de boletos que já existem no banco de dados
                        lista_boletos.boleto = boletos salvos na sessão anterior, que podem ser do db, importados, ou incluídos, dependendo do status: novo, aberto, atrasado, pago, importado
                        lista_modificados = lista de boletos que foram modificados na tela
                    '''
                    if (indice + 1) in linhas_modificadas:
                        # Se a linha foi modificada, usa os valores atualizados na tela
                        boleto_ = linhas_modificadas[indice + 1]
                        boleto['valor_boleto'] = boleto_['valor_boleto']
                        boleto['dt_vencimento'] = boleto_['dt_vencimento']
                        boleto['mensagem'] = boleto_['mensagem'].strip() 
                        boleto['documento'] = boleto_['documento'].strip()
                        boleto['nosso_numero'] = boleto_['nosso_numero'].strip()

                    valor_boleto = Decimal(boleto['valor_boleto'].replace(',', '.')) if boleto['valor_boleto'] else 0.0
                    valor_pago = Decimal(boleto['valor_pago'].replace(',', '.')) if boleto['valor_pago'] else 0.0
                    dt_vencimento = convert_date(boleto['dt_vencimento'])
                    dt_pagamento = convert_date(boleto['dt_pagamento']) if boleto['dt_pagamento'] else None
                    mensagem = boleto['mensagem'] if boleto['mensagem'] else ''
                    documento = boleto['documento'].strip() if boleto['documento'] else ''
                    nosso_numero = boleto['nosso_numero'].strip() if boleto['nosso_numero'] else ''

                    associado_instance = tbAssociados.objects.filter(nome_responsavel=boleto['associado']).first()
                    status = 'pago' if valor_pago > 0 else 'cancelado' if (indice + 1) in linhas_canceladas else 'aberto'
                    status_instance = lstBoletoStatus.objects.filter(status=status).first()  # Status 2: aberto 
                    boleto['situacao'] = status

                    if existing_boleto:
                        # Boleto já existe no db

                        if (indice + 1) in linhas_canceladas:
                            # Cancela boleto no db
                            count_canceled += 1
                            existing_boleto.boleto_status = status_instance
                            existing_boleto.save()
                            continue

                        else:
                            # print(f"{existing_boleto.documento.strip()} == {boleto['documento'].strip()}\n{existing_boleto.nosso_numero.strip()} == {boleto['nosso_numero'].strip()}\n{existing_boleto.valor_boleto} == {valor_boleto}\n{existing_boleto.dt_vencimento} == {dt_vencimento}\n{existing_boleto.valor_pg} == {valor_pago}\n{existing_boleto.dt_pagamento} == {dt_pagamento}\n{existing_boleto.mensagem.strip()} == {boleto['mensagem'].strip()}")
                            if existing_boleto.documento.strip() == documento and \
                                 existing_boleto.nosso_numero.strip() == nosso_numero and \
                                    existing_boleto.valor_boleto == valor_boleto and \
                                        existing_boleto.dt_vencimento == dt_vencimento and \
                                            existing_boleto.valor_pg == valor_pago and \
                                                existing_boleto.dt_pagamento == dt_pagamento and \
                                                    existing_boleto.mensagem.strip() == boleto['mensagem'].strip():
                                
                                # Nenhuma alteração necessária no db
                                continue  # Nenhuma alteração necessária, pula para o próximo boleto


                            # Atualiza o boleto existente no db
                            count_updated += 1

                            existing_boleto.documento = documento
                            existing_boleto.nosso_numero = nosso_numero
                            existing_boleto.valor_boleto = valor_boleto
                            existing_boleto.dt_vencimento = dt_vencimento
                            existing_boleto.valor_pg = valor_pago
                            existing_boleto.dt_pagamento = dt_pagamento 
                            existing_boleto.mensagem = mensagem
                            existing_boleto.boleto_status.status = status_instance
                            existing_boleto.save()


                    else:
                        # Cria um novo registro de boleto no db
                        associado_instance = tbAssociados.objects.filter(nome_responsavel=boleto['associado']).first()
                        status = 'pago' if valor_pago else 'aberto'
                        status_instance = lstBoletoStatus.objects.filter(status=status).first()  # Status 2: aberto 
                        tbBoleto.objects.create(
                            comissao_id = request.comissao,
                            data = convert_date(boleto['data']),
                            documento = documento,
                            nosso_numero = nosso_numero,
                            associado = associado_instance,
                            valor_boleto = valor_boleto,
                            dt_vencimento = dt_vencimento,
                            valor_pg = valor_pago,
                            dt_pagamento = dt_pagamento,
                            mensagem = mensagem,
                            boleto_status = status_instance,
                            log_criacao_id = log_criacao
                        )

                        count_add += 1

                if count_add > 0:
                    message['text'] = f'Foram criados {count_add} boletos novos.'

                if count_ignored > 0:
                    message['text'] += f'\nForam ignorados {count_ignored} boletos selecionados.'

                if count_updated > 0:
                    message['text'] += f'\nForam atualizados {count_updated} boletos.'
                
                if count_canceled > 0:
                    message['text'] += f'\nForam cancelados {count_canceled} boletos.'
                
                if message['text'] == '':
                    message['text'] = 'Nenhum boleto foi criado, atualizado ou cancelado.'

                message['type'] = MESSAGE_TYPE_INFO

                # remove da lista boletos com status ['cancelado', 'novo', 'importado']
                remove_boleto = [boleto for boleto in lista_boletos if boleto['situacao'] in ['cancelado', 'novo', 'importado']]
                for boleto in remove_boleto:
                    lista_boletos.remove(boleto)

        # ///////////////// SALVAR BOLETOS CRIADOS MANUALMENTE /////////////////
        elif request.POST.get('salvar_boleto_manual'):
            count_add = 0
            count_ignored = 0
            boletos = request.POST.dict()  # Recupera os dados como um dicionário
            boletos = {key: value for key, value in boletos.items() if key.startswith('boletos')}
            boleto_list_ = []
            for key, value in boletos.items():
                # Extrai o índice e o campo do nome do input
                valores = re.findall(r'\[([^\[\]]+)\]', key)
                index = int(valores[0]) if valores[0].isdigit() else -1  # Índice do boleto na lista
                if index >= 0:
                    field = valores[1].strip()  # Nome do campo (data, documento, etc.)
                    value = value.strip()  # Remove espaços em branco extras
                    if len(boleto_list_) <= (index):
                        boleto_list_.append({})

                    boleto_list_[index][field] = value

            for boleto in boleto_list_:
                # Adiciona o valor ao dicionário do boleto correspondente
                valor_boleto = Decimal(boleto.get('valor_boleto').replace(',', '.')) if boleto.get('valor_boleto') else 0.0
                valor_pago = Decimal(boleto.get('valor_pago').replace(',', '.')) if boleto.get('valor_pago') else 0.0
                associado_instance = tbAssociados.objects.filter(nome_responsavel=boleto['associado']).first()
                status = 'pago' if valor_pago > 0 else 'aberto'
                status_instance = lstBoletoStatus.objects.filter(status=status).first()  # Status 2: aberto 
                dt_vencimento = convert_date(boleto['dt_vencimento'])
                dt_pagamento = convert_date(boleto['dt_pagamento']) if boleto['dt_pagamento'] else None
                boleto['situacao'] = status

                # Verifica se o boleto já existe
                existing_boleto =  tbBoleto.objects.filter(
                    comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id
                    documento=boleto['documento'],
                    boleto_status__status__in=['novo', 'aberto', 'atrasado', 'pago', 'importado'],
                    dt_vencimento=dt_vencimento,
                    valor_boleto=valor_boleto
                ).first()

                if existing_boleto:
                    count_ignored += 1
                    pass

                else:
                    lista_boletos.append({
                                    'data': boleto['data'], 
                                    'documento': boleto['documento'], 
                                    'nosso_numero': boleto['nosso_numero'], 
                                    'associado': boleto['associado'], 
                                    'valor_boleto': boleto['valor_boleto'],  
                                    'dt_vencimento': boleto['dt_vencimento'],  
                                    'valor_pago': boleto['valor_pago'],
                                    'dt_pagamento':boleto['dt_pagamento'],
                                    'mensagem': boleto['mensagem'].strip(),  
                                    'situacao': status  
                                })
                    count_add += 1
                    
                    log_criacao = save_log(request,
                        description='tBboleto',
                        evento_log_id=12  # log: Criação de boleto
                        )

                    tbBoleto.objects.create(
                                comissao_id = request.comissao,
                                data = convert_date(boleto['data']),
                                documento = boleto['documento'] if boleto['documento'] else '',
                                nosso_numero = boleto['nosso_numero'] if boleto['nosso_numero'] else '',
                                associado = associado_instance,
                                valor_boleto = valor_boleto,
                                dt_vencimento = dt_vencimento,
                                valor_pg = valor_pago,
                                dt_pagamento = dt_pagamento,
                                mensagem = boleto['mensagem'],
                                boleto_status = status_instance,
                                log_criacao_id = log_criacao
                            )
            
            message['text'] = f'Foram criados {count_add} boletos novos.'
            if count_ignored > 0:
                message['text'] += f'\nForam ignorados {count_ignored} boletos que já existem.'

    df_boletos = pd.DataFrame(lista_boletos)
    is_data_empty = False if not df_boletos.empty else True
    if not is_data_empty:
        df_boletos['associado'] = df_boletos['associado'].astype(str)  # Converte a coluna 'associado' para string
    
        # Ordena por 'associado'
        df_boletos = df_boletos.fillna('')  # Preenche valores NaN com string vazia
        df_boletos.sort_values(by='associado', inplace=True, key=lambda x: x.str.lower() )  # Ordena por associado (nome) em ordem alfabética
        df_boletos.reset_index(drop=True, inplace=True)  # Reseta o índice do DataFrame
        
        # Serializar o DataFrame para JSON e armazená-lo na sessão
        request.session['lista_boletos'] = df_boletos.to_json(orient='records')  # Armazena o DataFrame na sessão

    context = {
        'menu_options': menu_options,
        'message': message,
        'boletos': df_boletos,
        'is_data_empty': is_data_empty,
    }

    return render(request, 'boleto.html', context)

@login_required()
def analise_movimentacao_view(request):
    if request.method != 'POST':
        return _analise_movimentacao_view(request)

    try:
        if not has_finance_role(request):
            return HttpResponseForbidden('Você não tem permissão para consultar movimentações.')
        with db_transaction.atomic():
            return _analise_movimentacao_view(request)
    except DatabaseError as error:
        error_log_ids = log_exception_and_save(
            request,
            error,
            logger,
            'Falha ao processar alterações da análise de movimentações.',
        )
        reference = (
            f' Informe ao administrador o ID do log: {", ".join(map(str, error_log_ids))}.'
            if error_log_ids
            else ' Procure o administrador para verificar o erro.'
        )
        messages.error(request, f'Não foi possível concluir a operação.{reference}')
        return redirect(request.path)


def _analise_movimentacao_view(request):
    """
        Analisa as movimentações financeiras do extrato bancário
    """

    message = {'type': 'info', 'text': '', 'title': 'Analisar e classificar movimentação (Tesoureiro)', 'function': ''}
    target_status = None

    if not has_finance_role(request):
        return HttpResponseForbidden('Você não tem permissão para consultar movimentações.')

    if request.method == 'POST':
        if request.POST.get('return_to_review'):
            if user_role(request) != 'presidente':
                return JsonResponse({'error': 'Ação permitida somente ao presidente.'}, status=403)
        elif request.POST.get('review') or request.POST.get('close') or request.POST.get('confirm_close'):
            if not has_finance_role(request, REVIEW_ROLES):
                return HttpResponseForbidden('Você não tem permissão para revisar ou fechar movimentações.')
        elif not has_finance_role(request, ASSOCIATION_ROLES):
            return HttpResponseForbidden('Você não tem permissão para classificar movimentações.')

    # Cria side menu
    menu_options = [
        MENU_VOLTAR,
        MENU_BALANCE_EXTRATO,
        # MENU_BALANCE_ANALISAR_MOVIMENTACAO,
        # MENU_BALANCE_REVISAR_ANALISE
        ]

    count_extratos_null = tbExtrato.objects.filter(
                        comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id   
                        status__isnull=True,  
                    ).count()

    count_extratos_accepted = tbExtrato.objects.filter(
                            comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id   
                            status=1,  # Aceitos
                        ).count()

    count_extratos_reviewed = tbExtrato.objects.filter(
                            comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id   
                            status=2,  # Revisados
                        ).count()
    
    if not request.POST.get('review', '') and ((user_role(request) in ['presidente', 'vice-presidente', 'conselho fiscal']) or is_app_admin(request)):
        menu_options.extend([
        MENU_BALANCE_REVISAR_ANALISE,   # Revisar movimentação
    ])

    if count_extratos_null > 0 and not request.POST.get('review', '') and ((user_role(request) in ['presidente', 'vice-presidente', 'tesoureiro']) or is_app_admin(request)):
        menu_options.extend([
        MENU_BALANCE_REJEITAR_MOVIMENTACAO, # Rejeitar todas as entradas de extrato
        MENU_BALANCE_SALVAR_MOVIMENTACOES,  #Salvar classificação
    ])


    # metodo post
    if request.method == 'POST':

        if request.POST.get('return_to_review'):
            with db_transaction.atomic():
                extrato = (
                    tbExtrato.objects.select_for_update()
                    .filter(
                        id=request.POST.get('extrato_id'),
                        comissao_id=request.comissao,
                        status=tbExtrato.STATUS_EXTRATO_INCORPORADO,
                    )
                    .first()
                )
                if extrato is None:
                    return JsonResponse(
                        {'error': 'Registro não encontrado ou não está revisado.'},
                        status=409,
                    )

                log_id = save_log(
                    request,
                    description=f'Retornado para revisão: tbExtrato {extrato.id}',
                    evento_log_id=10,  # log: Análise/revisão de movimentação
                )
                extrato.status = tbExtrato.STATUS_EXTRATO_CLASSIFICADO
                extrato.save(update_fields=['status'])

            return JsonResponse({'success': True, 'status': tbExtrato.STATUS_EXTRATO_CLASSIFICADO})

        if request.POST.get('review', ''):
            # Revisar movimentação
            target_status = 1  
            message['title'] = 'Revisar e incorporar movimentação (Fiscal)'

            if count_extratos_accepted > 0:
                menu_options.append(MENU_BALANCE_FECHAR_ANALISE)    # Incorporar movimentação à contabilidade

        elif request.POST.get('close', ''):
            # Fechar análise: confirmação
            target_status = 1 
            message['title'] = 'Fechar análise'

            menu_options.append(MENU_BALANCE_FECHAR_ANALISE)

            count_close = tbExtrato.objects.filter(
                comissao_id=request.comissao if request.comissao else 1,  
                status = 1  # Status 1: registros associados
            ).count()

            count_out = tbExtrato.objects.filter(
                comissao_id=request.comissao if request.comissao else 1,    
                status__isnull = True
            ).count()

            if count_close > 0:
                reg_closed =  f'Existem {count_close} registros de movimentação que serão incorporado à contabilidade.\n\n'
                reg_out = ''
                if count_out > 0:
                    reg_out =     f'Existem {count_out} registros de movimentação que não foram associados e serão apagados.\n\n'
                                    
                message['text'] = f'{reg_closed}{reg_out}Tem certeza que deseja fechar a análise de movimentação?\n\
                    Essa operação não poderá ser revertida'
                message['type'] = MESSAGE_TYPE_CONFIRM
                message['function'] = 'submitForm("formConfirmarFechamento")'  # Função JS para confirmar fechamento

            else:
            
                message['text'] = 'Não há movimentações associadas para fechar a análise.'

        elif request.POST.get('confirm_close', ''): 
            # Fechar análise
            target_status = 2
            message['title'] = 'Concluir análise e incorporar movimentações'
            # cria log
            log_id = save_log(request,
                description='tbExtrato',
                evento_log_id=11  # log: Fechamento de movimentação
            )

        elif request.POST.get('reject', ''):
            message['text'] = f'Tem certeza que deseja rejeitar todas as {count_extratos_null} entrads de extrato?\n\
                Essa operação não poderá ser revertida'
            message['type'] = MESSAGE_TYPE_CONFIRM
            message['function'] = 'submitForm("formConfirmarRejeicao")'  # Função JS para confirmar fechamento

        elif request.POST.get('confirm_reject', ''):
            # cria log
            log_id = save_log(request,
                description='tbExtrato',
                evento_log_id=10  # log: Análise de movimentação
            )
            estratos = tbExtrato.objects.filter(
                comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id   
                                    status__isnull=True,  
                                ).update(status=0, log_fechamento_id=log_id)

            message['text'] = 'Entradas de extrato rejeitadas com sucesso'
            message['type'] = MESSAGE_TYPE_SUCCESS                            

        else:
            # Fazer associações
            ignorados = request.POST.get('ignorados', '').split(',')  # IDs ignorados
            ignorados = [ int(id.strip()) for id in ignorados if id.strip().isdigit() ]  # Converte para inteiros e remove vazios
            try:
                ids_duplicados = parse_duplicate_ids(request.POST.get('ids_duplicados', ''))
            except ValueError as error:
                return HttpResponseBadRequest(str(error))

            submitted_ids = request.POST.getlist('extrato_id')
            if any(not re.fullmatch(r'[0-9]+', extrato_id) or int(extrato_id) <= 0 for extrato_id in submitted_ids):
                return HttpResponseBadRequest('IDs de extrato inválidos.')

            valores_atualizados = list(ids_duplicados.values())

            # cria log
            log_id = save_log(request,
                description='tbExtrato',
                evento_log_id=10  # log: Análise de movimentação
            )

            count_duplicados = 0
            count_associados = 0

            # Salva modificações
            for extrato_id in submitted_ids:
                updated = False  # Flag para verificar se o extrato foi atualizado
                extrato_id = int(extrato_id)

                if extrato_id in ignorados:
                    # exclui registro ignorado
                    continue
                
                # Duplica movimentação
                if extrato_id in ids_duplicados.keys():
                    # recupera o registro original
                    id_original = ids_duplicados[extrato_id]
                    extrato_original = get_object_or_404(
                        tbExtrato,
                        id=id_original,
                        comissao_id=request.comissao,
                    )

                    # duplica registro
                    extrato = tbExtrato.objects.create(
                        comissao_id=extrato_original.comissao_id,
                        data=extrato_original.data,
                        documento=f'duplicado: {extrato_original.documento}',
                        historico=extrato_original.historico,
                        tipo=extrato_original.tipo,
                        nome=extrato_original.nome,
                        nota=extrato_original.nota,
                        cpf=extrato_original.cpf,
                        log_registro_id=extrato_original.log_registro_id,  
                    )

                    # recupera id do novo registro
                    novo_id = extrato.id

                    # atualiza dicionario de ids_duplicados
                    for id in ids_duplicados.keys():
                        if ids_duplicados[id] == extrato_id:
                            ids_duplicados[id] = novo_id
                    
                    # Remove o ID original da lista de valores atualizados
                    if extrato_id in valores_atualizados:
                        valores_atualizados.pop(valores_atualizados.index(extrato_id))  

                    # Adiciona o novo ID à lista de valores atualizados
                    count_duplicados += 1
                    updated = True
                    valores_atualizados.append(novo_id)  
                
                else:
                    # Atualiza o registro existente
                    extrato = get_object_or_404(
                        tbExtrato,
                        id=extrato_id,
                        comissao_id=request.comissao,
                    )
                    
                # Atualizar os campos modificados
                id_transacao = f'transacao_tipo_{extrato_id}'

                transacao_id = request.POST.get(id_transacao, extrato.transacao_id)
                if transacao_id and transacao_id.isdigit():
                    transacao_id = int(transacao_id)  # Converte para inteiro se for um ID válido
                else:
                    transacao_id = None
                
                # Associar codigo_pagamento apenas para transações de recebimento.
                if transacao_id:
                    transacao = lsttransacao.objects.get(id=transacao_id)
                else:
                    continue  # Pula transações não definida
                
                if transacao.key_name == 'Transação não conhecida':
                    continue  # Pula transações não conhecidas
                
                if extrato.transacao_id != transacao_id:
                    extrato.transacao_id = transacao_id
                    updated = True  # Marca como atualizado

                if "recebimento" in transacao.key_name.lower():
                    payment_code_value = request.POST.get(
                        f'associado_codigo_{extrato_id}', ''
                    ).strip()
                    associado = None
                    if payment_code_value.isdigit():
                        associado = tbAssociados.objects.filter(
                            codigo_pagamento=payment_code_value,
                            comissao=request.comissao,
                        ).first()

                    if associado and str(associado.codigo_pagamento).strip().isdigit():
                        payment_code = int(associado.codigo_pagamento)
                        if extrato.codigo_pagamento != payment_code:
                            extrato.codigo_pagamento = payment_code
                            updated = True
                    else:
                        continue  # Pula associado não definido

                # Atualizar os valores de crédito e débito se estiverem na lista de duplicados
                if extrato_id in valores_atualizados:
                    updated = True
                    credito = request.POST.get(f'credito_{extrato_id}', None)
                    if credito and credito.strip():  # Verifica se o valor não é vazio ou None
                        extrato.credito = Decimal(credito.replace(',', '.'))  # Converte para número após substituir vírgula por ponto
                    else:
                        extrato.credito = None  # Define como None se o valor for inválido
                    
                    debito = request.POST.get(f'debito_{extrato_id}', None)
                    if debito and debito.strip():  # Verifica se o valor não é vazio ou None
                        extrato.debito = Decimal(debito.replace(',', '.'))  # Converte para número após substituir vírgula por ponto
                    else:
                        extrato.debito = None  # Define como None se o valor for inválido

                # Atualizar log_associacao_id
                extrato.log_associacao_id = log_id
                
                # Atualiza status do extrato para 1: associadao
                extrato.status = 1
                
                # Salva
                if updated:
                    extrato.save()
                    count_associados += 1

            # return redirect('analise_movimentacao')  # Redireciona para a mesma página após o POST
            if count_associados > 0:
                text_message = f'Foram atualizados {count_associados} registros de extrato.'
                if count_duplicados > 0:
                    text_message += f'\nForam duplicados {count_duplicados} registros de extrato.'
            else:
                text_message = 'Nenhum registro de extrato foi atualizado.'
            message['text'] = text_message
    
    if target_status == None:
        # lê tabela tbExtrato onde status == Null: novos registros não associados
        extratos = tbExtrato.objects.filter(
            comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id   
            status__isnull=True,
        ).order_by('id')

    elif target_status == 2:   # lê tabela tbExtrato onde status == 1 -> 2 se classificados senão 0 se não classificados
        num_updated = tbExtrato.objects.filter(
            comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id
            status = 1
        ).update(status=2, log_fechamento_id=log_id)  # Atualiza status para 2: fechado
        
        num_deleted = tbExtrato.objects.filter(
            ~Q(status=0),
            comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id
            log_associacao_id__isnull=True,
        ).update(status=0, log_fechamento_id=log_id)  # Atualiza status para 0: deletado

        text_updated = f'Foram incorporados {num_updated} registros de movimentação ao banco de dados da contabilidade.'
        if num_deleted > 0:
            text_updated += f'\nForam apagados {num_deleted} registros de movimentação que não foram associados.'
        
        message['text'] = text_updated
        target_status = 1
        
    if target_status == 1: # lê tabela tbExtrato onde status == 1, para apresentação
        extratos = tbExtrato.objects.filter(
            comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id   
            status=1  
        ).order_by('id')
    
    # Lê tabela lsttransacao para preencher os tipos de transação
    transacoes = lsttransacao.objects.all().order_by('key_name')

    # Cria um dicionário para mapear transacao_id para color_value
    transacao_colors = {transacao.id: transacao.color_name for transacao in transacoes}

    # Cores para JS no frontend
    colors_string_json = [ f'"{transacao.id}": "{transacao.color_name}"' for transacao in transacoes]

    comissao = request.comissao if request.comissao else 1  # Valor padrão para comissao_id
    
    extratos_list = []
    for index, extrato in enumerate(extratos):
        if extrato.transacao_id:
            tipo_transacao = {'id': extrato.transacao_id, 'configuracao': '', 'user': extrato.codigo_pagamento}  # Transação já associada ao extrato
        else:
            tipo_transacao = identify_transaction(comissao, extrato.historico, extrato.credito)

        cor = transacao_colors.get(tipo_transacao['id'], '#FFFFFF')  # Cor padrão: branco
        extratos_list.append({
            'indice': index + 1,  # Índice começa em 1
            'id': extrato.id,
            'data': extrato.data.strftime('%d/%m/%Y') if extrato.data else None,
            'historico': extrato.historico,
            'credito': extrato.credito or '',
            'debito': extrato.debito or '',
            'transacao_id': tipo_transacao['id'],   # código da transação associada ao extrato
            'codigo_pagamento': tipo_transacao['user'] if tipo_transacao['user'] else None,
            'comprovante': extrato.comprovante,
            'cor': cor  # Adiciona a cor ao contexto,
        })

    # Lê tabela tbAssociado para preencher os códigos de pagamento (filtrando por comissão atual)
    associados = tbAssociados.objects.filter(
        comissao=request.comissao,  # Filtrar por comissão atual
        situacao=ATIVO,
    ).order_by('id')
    associados = [
        {
            'codigo_pagamento': associado.codigo_pagamento,
            'codigo_pagamento_int': (
                int(str(associado.codigo_pagamento).strip())
                if str(associado.codigo_pagamento or '').strip().isdigit()
                else None
            ),
        }
        for associado in associados
    ]
    
    
    is_data_empty = True if not extratos_list else False

    colors_string_json = '{' + ', '.join(colors_string_json) + '}'
    context = {
        'menu_options': menu_options,
        'extratos_list': extratos_list,
        'transacoes': transacoes,
        'associados': associados,
        'cor_transacao': colors_string_json,
        'is_data_empty': is_data_empty,
        'message': message,
    }
    return render(request, 'analise_movimentacao.html', context)

@login_required()
def get_extrato_details(request, extrato_id):
    """
        Retorna os detalhes de um extrato específico em formato JSON.
    """
    
    if not has_finance_role(request):
        return JsonResponse(
            {'error': 'Você não tem permissão para consultar movimentações.'},
            status=403,
        )

    extrato = get_object_or_404(
        tbExtrato,
        id=extrato_id,
        comissao_id=request.comissao,
    )
    comissao = request.comissao
    codigo_pagamento = ''

    if extrato.nome:
        user = get_user_by_responsible_name(comissao, extrato.nome)
        if user:
            codigo_pagamento = user.codigo_pagamento

    data = {
        'id': extrato.id,
        'data': extrato.data.strftime('%d/%m/%Y') if extrato.data else '',
        'historico': extrato.historico,
        'credito': extrato.credito or '',
        'debito': extrato.debito or '',
        'nome': extrato.nome or '',
        'cpf': extrato.cpf or '',
        'nota': extrato.nota or '',
        'codigo_pagamento': codigo_pagamento,
        'status': extrato.status,
        'can_return_to_review': (
            user_role(request) == 'presidente'
            and extrato.status == tbExtrato.STATUS_EXTRATO_INCORPORADO
        ),
        'comprovante': get_comprovante_details(extrato),
    }

    return JsonResponse(data)


@login_required()
def view_extrato_comprovante(request, extrato_id):
    allowed_roles = {'presidente', 'vice-presidente', 'tesoureiro', 'conselho fiscal'}
    if not has_finance_role(request, allowed_roles):
        return HttpResponseForbidden('Você não tem permissão para consultar comprovantes.')

    comissao_id = getattr(request, 'comissao', None)
    if not comissao_id:
        raise Http404('Comprovante não encontrado.')

    extrato = get_object_or_404(
        tbExtrato,
        id=extrato_id,
        comissao_id=comissao_id,
    )
    media = tbMediaFiles.objects.filter(id=extrato.comprovante).first() if extrato.comprovante else None
    if not media:
        raise Http404('Comprovante não encontrado.')

    folder = (media.folder or '').replace('\\', '/').strip('/')
    if folder.startswith('media/'):
        folder = folder[len('media/'):]
    if folder != f'{comissao_id}/comprovantes':
        raise Http404('Comprovante não encontrado.')

    file_path = get_media_file_path(media)
    extension = Path(media.new_file_name).suffix.lower()
    if (
        not file_path
        or extension not in {'.pdf', '.jpg', '.jpeg'}
        or not file_path.is_file()
    ):
        raise Http404('Comprovante não encontrado.')

    return FileResponse(
        file_path.open('rb'),
        content_type='application/pdf' if extension == '.pdf' else 'image/jpeg',
        filename=Path(media.original_file_name).name,
        as_attachment=False,
    )


@login_required()
def upload_extrato_comprovante(request, extrato_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método não permitido.'}, status=405)

    allowed_roles = {'presidente', 'vice-presidente', 'tesoureiro', 'conselho fiscal'}
    if user_role(request) not in allowed_roles and not is_app_admin(request):
        return JsonResponse({'error': 'Você não tem permissão para anexar comprovantes.'}, status=403)

    uploaded_file = request.FILES.get('comprovante')
    if not uploaded_file:
        return JsonResponse({'error': 'Selecione um arquivo PDF ou JPG.'}, status=400)

    original_path = PurePosixPath((uploaded_file.name or '').replace('\\', '/'))
    extension = original_path.suffix
    if extension.lower() not in {'.pdf', '.jpg', '.jpeg'}:
        return JsonResponse({'error': 'O arquivo deve estar no formato PDF ou JPG.'}, status=400)

    size_error = (
        document_size_error(uploaded_file) if extension.lower() == '.pdf'
        else image_size_error(uploaded_file)
    )
    if size_error:
        return JsonResponse({'error': size_error}, status=400)

    header = uploaded_file.read(8)
    uploaded_file.seek(0)
    valid_pdf = extension.lower() == '.pdf' and header.startswith(b'%PDF-')
    valid_jpeg = extension.lower() in {'.jpg', '.jpeg'} and header.startswith(b'\xff\xd8\xff')
    if not (valid_pdf or valid_jpeg):
        return JsonResponse({'error': 'O conteúdo do arquivo não corresponde à extensão informada.'}, status=400)

    comissao_id = getattr(request, 'comissao', None)
    if not comissao_id:
        return JsonResponse({'error': 'Comissão não identificada.'}, status=403)

    destination_folder = Path(settings.MEDIA_ROOT) / str(comissao_id) / 'comprovantes'
    destination = None
    old_file_path = None
    try:
        destination_folder.mkdir(parents=True, exist_ok=True)
        while destination is None or destination.exists():
            new_file_name = f'{uuid.uuid4().hex}{extension}'
            destination = destination_folder / new_file_name

        with destination.open('xb') as saved_file:
            for chunk in uploaded_file.chunks():
                saved_file.write(chunk)

        with db_transaction.atomic():
            extrato = get_object_or_404(
                tbExtrato.objects.select_for_update(),
                id=extrato_id,
                comissao_id=comissao_id,
            )
            media = tbMediaFiles.objects.filter(id=extrato.comprovante).first() if extrato.comprovante else None
            old_file_path = get_media_file_path(media) if media else None
            media_folder = f'/media/{comissao_id}/comprovantes'
            original_name = original_path.name
            if len(original_name) > 255:
                original_name = f'{original_path.stem[:255 - len(extension)]}{extension}'

            if media:
                media.original_file_name = original_name
                media.new_file_name = destination.name
                media.folder = media_folder
                media.save(update_fields=['original_file_name', 'new_file_name', 'folder'])
            else:
                media = tbMediaFiles.objects.create(
                    original_file_name=original_name,
                    new_file_name=destination.name,
                    folder=media_folder,
                )
                extrato.comprovante = media.id
                extrato.save(update_fields=['comprovante'])

    except Http404:
        if destination:
            try:
                destination.unlink(missing_ok=True)
            except OSError as cleanup_error:
                cleanup_ids = log_exception_and_save(
                    request,
                    cleanup_error,
                    logger,
                    f'Não foi possível remover upload de comprovante incompleto: {destination}.',
                )
                return JsonResponse({
                    'error': 'Registro de extrato não encontrado.',
                    'warning': 'O arquivo temporário não pôde ser removido.',
                    'error_log_ids': cleanup_ids,
                }, status=404)
        return JsonResponse({'error': 'Registro de extrato não encontrado.'}, status=404)
    except (DatabaseError, OSError) as error:
        error_log_ids = []
        if destination:
            try:
                destination.unlink(missing_ok=True)
            except OSError as cleanup_error:
                error_log_ids.extend(log_exception_and_save(
                    request,
                    cleanup_error,
                    logger,
                    f'Não foi possível remover upload incompleto: {destination}.',
                ))
        error_log_ids.extend(log_exception_and_save(
            request,
            error,
            logger,
            f'Falha ao salvar comprovante do extrato {extrato_id}.',
        ))
        response = {'error': 'Não foi possível salvar o comprovante.'}
        if error_log_ids:
            response['message'] = (
                f'Procure o administrador e informe o ID do log: '
                f'{", ".join(map(str, error_log_ids))}.'
            )
            response['error_log_ids'] = error_log_ids
        else:
            response['message'] = 'Procure o administrador para verificar o erro.'
        return JsonResponse(response, status=500)

    cleanup_warning = None
    cleanup_error_log_ids = []
    if old_file_path and old_file_path != destination:
        try:
            old_file_path.unlink(missing_ok=True)
        except OSError as error:
            cleanup_error_log_ids = log_exception_and_save(
                request,
                error,
                logger,
                f'Não foi possível remover comprovante antigo: {old_file_path}.',
            )
            cleanup_warning = 'O comprovante foi atualizado, mas o arquivo anterior não pôde ser removido.'

    response = {'success': True, 'comprovante': get_comprovante_details(extrato)}
    if cleanup_warning:
        response['warning'] = cleanup_warning
        if cleanup_error_log_ids:
            response['message'] = (
                f'Procure o administrador e informe o ID do log: '
                f'{", ".join(map(str, cleanup_error_log_ids))}.'
            )
        else:
            response['message'] = 'Procure o administrador para verificar o erro.'
    return JsonResponse(response)


@login_required()
def edit_extrato_view(request):
    if request.method == 'POST':
        if not has_finance_role(request, ASSOCIATION_ROLES):
            return HttpResponseForbidden('Você não tem permissão para editar movimentações.')

        extrato_id = request.POST.get('extrato_id')
        extrato = get_object_or_404(
            tbExtrato,
            id=extrato_id,
            comissao_id=request.comissao,
        )

        if request.method == 'POST':
            try:
                with db_transaction.atomic():
                    extrato.data = request.POST.get('date')
                    extrato.documento = request.POST.get('doc')
                    extrato.historico = request.POST.get('description')
                    extrato.valor_credito = request.POST.get('credit')
                    extrato.valor_debito = request.POST.get('debit')
                    extrato.anotacao = request.POST.get('note')
                    extrato.save()
                    save_log(
                        request,
                        description='tbExtrato',
                        evento_log_id=17,
                    )
            except DatabaseError as error:
                error_log_ids = log_exception_and_save(
                    request,
                    error,
                    logger,
                    f'Falha ao editar extrato {extrato_id}.',
                )
                reference = (
                    f'Procure o administrador e informe o ID do log: '
                    f'{", ".join(map(str, error_log_ids))}.'
                    if error_log_ids
                    else 'Procure o administrador para verificar o erro.'
                )
                messages.error(request, f'Não foi possível editar a movimentação. {reference}')
            return redirect('transaction')

        return render(request, 'edit_extrato.html', {'extrato': extrato})
    else:
        return redirect('transaction')  # Redireciona para balance se não for POST


@login_required()
def entrada_manual_view(request):
    """
        Cria uma entrada manual de movimentação financeira para compor o livro caixa adicionalmente ao extrato bancário
    """
    transacoes = lsttransacao.objects.all().order_by('key_name')
    data_atual = datetime.now().strftime('%d/%m/%Y')  # Formata a data atual como dd/mm/yyyy
    error = ''
    message = ''
    sucesso = False

    # Cria side menu
    menu_options = [  
        MENU_VOLTAR,
        MENU_BALANCE_EXTRATO,
    ]

    if request.method == 'POST':
        # Obtém os dados do formulário POST
        valor = ''
        data = request.POST.get('data', '').strip()
        documento = 'entrada manual'  # Valor fixo para documento
        historico = request.POST.get('historico', '').strip()
        credito = request.POST.get('valor') if request.POST.get('tipo') == 'credito' else ''
        debito = request.POST.get('valor') if request.POST.get('tipo') == 'debito' else ''
        nome = request.POST.get('nome', '').strip().upper()  # Converte o nome para maiúsculas
        nota = request.POST.get('nota', '').strip()
        transacao_id = request.POST.get('documento', '').strip()

        # Converte a data para o formato adequado
        data_formatada = convert_date(data)
        
        if data_formatada == '':
            error = 'Data inválida. Por favor, insira uma data válida no formato dd/mm/yyyy.'   
        
        else:
            try:
                credito_value = Decimal(credito.replace(',', '.')) if credito else None
                debito_value = Decimal(debito.replace(',', '.')) if debito else None
                if any(
                    value is not None and (not value.is_finite() or value < 0)
                    for value in (credito_value, debito_value)
                ):
                    raise ValueError('Informe um valor financeiro válido e não negativo.')

                with db_transaction.atomic():
                    log_id = save_log(
                        request,
                        description='tbExtrato-registro manual',
                        evento_log_id=9,
                    )
                    novo_extrato = tbExtrato(
                        comissao_id=request.comissao if request.comissao else 1,
                        data=data_formatada,
                        documento=documento,
                        historico=historico,
                        credito=credito_value,
                        debito=debito_value,
                        nome=nome,
                        nota=nota,
                        transacao_id=transacao_id,
                        log_registro_id=log_id,
                    )
                    novo_extrato.save()
            except (InvalidOperation, ValueError):
                error = 'Informe valores válidos para a movimentação manual.'
            except DatabaseError as exception:
                error_log_ids = log_exception_and_save(
                    request,
                    exception,
                    logger,
                    'Falha ao salvar movimentação manual.',
                )
                reference = (
                    f'Procure o administrador e informe o ID do log: '
                    f'{", ".join(map(str, error_log_ids))}.'
                    if error_log_ids
                    else 'Procure o administrador para verificar o erro.'
                )
                error = f'Não foi possível salvar a movimentação. {reference}'
            else:
                sucesso = True
                message = 'Registro manual salvo com sucesso.'
                request.POST = None

    context = {
                'menu_options': menu_options,
                'transacoes':   transacoes,
                'data_atual':   data_atual,
                'error':        error,
                'message':      message,
                'sucess':      sucesso
            }

    return render(request, 'entrada_manual.html', context)


@login_required()
def transaction_view(request):
    """
        Lê um extrato bancário e o prepara para importação
    """
    message = {'type': 'info', 'text': '', 'title': 'Importação de extrato', 'function': ''}
    # Cria side menu
    menu_options = [MENU_VOLTAR]

    dataframe = None
    context = {}
    error = ''
    is_dataframe_empty = True
    file=''
    show_import = True if (user_role(request) in ['presidente', 'vice-presidente', 'tesoureiro']) or is_app_admin(request)  else False
    
    # obtem nome do banco de dbComissao
    nome_banco = tbComissao.objects.filter(id=request.comissao).first().banco 
    nome_banco = nome_banco if nome_banco else 'SICOOB'

    # POST request para upload de arquivo Excel
    if request.method == 'POST' and 'file' in request.FILES:
        file = request.FILES['file']            # Nome original do arquivo
        size_error = document_size_error(file)
        if size_error:
            message['text'] = size_error
            message['type'] = MESSAGE_TYPE_ERROR
            return render(request, 'transaction.html', {
                'is_dataframe_empty': True,
                'menu_options': menu_options,
                'message': message,
                'file_name': file.name,
                'dataframe': None,
                'dataframe_rows': [],
                'nome_banco': nome_banco,
                'show_import': show_import,
            })
        fs = FileSystemStorage()
        filename = fs.save(file.name, file)     # Novo nome para o arquivo, salvo no servidor
        file_path = fs.path(filename)           # Caminho completo do arquivo salvo

        # Extrato SICOOB XLS
        if file_path.endswith('xlsx') or file_path.endswith('xls'):
            #**************************************************************************************
            #            Processamento do arquivo Excel do extrato SICOOB
            #**************************************************************************************
            dataframe, error = process_sicoob_input_xls(file_path)
            if error:
                message['text'] = error.format(file=file.name)
                message['type'] = MESSAGE_TYPE_ERROR

        # Extrato SICOOB TXT
        elif file_path.endswith('txt'): 
            dataframe, error = process_sicoob_input_txt(file_path)
            if error:
                message['text'] = error.format(file=file.name)
                message['type'] = MESSAGE_TYPE_ERROR
            
        # Apagar o arquivo após o processamento
        if os.path.exists(file_path):  # Verifica se o arquivo existe
            os.remove(file_path)  # Remove o arquivo

        is_dataframe_empty = dataframe.empty if dataframe is not None else True

        if not is_dataframe_empty:
            dataframe = dataframe.fillna('')  # Preenche valores NaN com string vazia
            # Serializar o DataFrame para JSON e armazená-lo na sessão
            request.session['dataframe'] = dataframe.to_json(orient='records')

            context['file_name'] = filename
            context['dataframe'] = dataframe,
            
            # Cria side menu para extrato
            menu_options.extend([
                MENU_BALANCE_EXTRATO,
                MENU_BALANCE_ACEITAR_EXTRATO,
            ])

    else:
        if (user_role(request) in ['presidente', 'vice-presidente', 'tesoureiro']) or is_app_admin(request):
            menu_options.extend([
                MENU_BALANCE_IMPORTAR_EXTRATO,
                MENU_BALANCE_ENTRADA_MANUAL,
                # MENU_BALANCE_BOLETO,
            ])
            show_import = True

        if (user_role(request) in ['presidente', 'vice-presidente', 'tesoureiro', 'conselho fiscal']) or is_app_admin(request):
            menu_options.extend([
                MENU_BALANCE_CLASSIFICAR_MOVIMENTACAO,
            ])

    dataframe_rows = dataframe.to_dict(orient='records') if dataframe is not None else []
    context = {
                'is_dataframe_empty': is_dataframe_empty,
                'menu_options': menu_options,
                'message': message,
                'file_name': file,
                'dataframe': dataframe,
                'dataframe_rows': dataframe_rows,
                'nome_banco': nome_banco,
                'show_import': show_import,
            }
    return render(request, 'transaction.html', context)


@login_required()
def extrato_config(request):
    # Consulta os dados da view 'config_extrato'
    extrato_configs = tbExtratoConfig.objects.select_related('popup_config').all()
    return render(request, 'extrato_config.html', {'extrato_configs': extrato_configs})


@login_required()
def importacao_view(request):
    """
        Importa um extrato bancário procesando linhas duplicadas e convertendo os dados para um banco de dados
    """

    titulo = 'Importação de Extrato'
    message = {'type': 'info', 'text': '', 'title': 'Importação de extrato', 'function': ''}
    error = None
    duplicadas = request.session.get('duplicadas', [])
    novas_linhas = request.session.get('novas_linhas', [])
    menu_options = [MENU_VOLTAR]

    # Processa linhas duplicadas se houver
    if request.method == 'POST':
        linhas_aceitas = request.POST.get('linhasAceitas', '[]')
        try:
            accepted_indices = json.loads(linhas_aceitas or '[]')
            if (
                not isinstance(accepted_indices, list)
                or any(type(index) is not int for index in accepted_indices)
                or len(set(accepted_indices)) != len(accepted_indices)
                or any(index < 1 or index > len(duplicadas or []) for index in accepted_indices)
            ):
                raise ValueError('A seleção das linhas do extrato é inválida.')
        except (json.JSONDecodeError, ValueError) as parse_error:
            error = str(parse_error) or "Erro ao desserializar 'linhasAceitas'."
            accepted_indices = None
        if accepted_indices is not None:
            novas_linhas.extend((duplicadas or [])[index - 1] for index in accepted_indices)
            duplicadas = []

    else:
        pass

    if not error and not duplicadas and novas_linhas:
        try:
            with db_transaction.atomic():
                log_id = save_log(
                    request,
                    f'tbExtrato: {len(novas_linhas)} novos registros',
                    evento_log_id=8,
                )
                novas_linhas_db = []
                for linha in novas_linhas:
                    data = convert_date(linha.get('data'))
                    novas_linhas_db.append(tbExtrato(
                        comissao_id=request.comissao if request.comissao else 1,
                        data=data if data else None,
                        documento=linha.get('documento'),
                        historico=linha.get('historico'),
                        credito=linha.get('credito') or None,
                        debito=linha.get('debito') or None,
                        tipo=linha.get('tipo'),
                        nome=linha.get('nome'),
                        nota=linha.get('nota'),
                        cpf=linha.get('cpf'),
                        saldo=linha.get('saldo') or None,
                        log_registro_id=log_id,
                    ))
                tbExtrato.objects.bulk_create(novas_linhas_db)
        except (DatabaseError, InvalidOperation, TypeError, ValueError, KeyError) as exception:
            error_log_ids = log_exception_and_save(
                request,
                exception,
                logger,
                'Falha ao importar movimentações do extrato.',
            )
            reference = (
                f'Informe ao administrador o ID do log: {", ".join(map(str, error_log_ids))}.'
                if error_log_ids
                else 'Procure o administrador para verificar o erro.'
            )
            error = f'Não foi possível importar as movimentações. {reference}'
        else:
            message['text'] = (
                f'Importação completada com sucesso.\nForam adicionados '
                f'{len(novas_linhas_db)} novos registros de extrato ao banco de dados.'
            )
            message['type'] = MESSAGE_TYPE_SUCCESS
            message['function'] = "loadPage('/transaction/analise-movimentacao')"
            request.session.pop('dataframe', None)
            request.session.pop('duplicadas', None)
            request.session.pop('novas_linhas', None)
            duplicadas = None
            novas_linhas = []
    
    elif not duplicadas and not error:
        # Se não houver duplicadas e nenhuma nova linha, exibe mensagem
        message['text'] = 'Nenhum registro novo para importar.'
        message['type'] = MESSAGE_TYPE_INFO
        message['function'] = "loadPage('/transaction')"
        duplicadas = None

    if error:
        message['text'] = error
        message['type'] = MESSAGE_TYPE_ERROR

    else:
        # Trata tabelas de extrato duplicadas na sessão
        if novas_linhas:
            message['text'] = f'Foram encontradas {len(novas_linhas)} novas entradas de extrato.\n'
            message['type'] = MESSAGE_TYPE_INFO
        if duplicadas:
            message['text'] += f'Foram encontradas {len(duplicadas)} entradas duplicadas no extrato. Por favor, reveja e aceite ou rejeite as entradas conforme necessário.'
            message['type'] = MESSAGE_TYPE_WARNING

    menu_options.append(MENU_BALANCE_EXTRATO)
    
    if duplicadas:
        menu_options.append(MENU_BALANCE_ACEITAR_ENTRADAS_EXTRATO)
        message['title'] = 'Entradas de extrato duplicadas'

    context = {'duplicadas': duplicadas, 
               'error': error, 
               'message': message,
               'menu_options': menu_options,
               'titulo': titulo,
    }

    return render(request, 'importacao.html', context)
    

@login_required()
def aceitar_extrato(request):
    """
        Prepara o extrato para inserir os dados em um banco de dados
    """

    if request.method == 'POST':
        # Recuperar o DataFrame da sessão e desserializá-lo
        dataframe_json = request.session.get('dataframe', None)
        if not dataframe_json:
            return redirect('transaction')  # Redireciona para a página principal se não houver DataFrame

        dataframe = pd.read_json(dataframe_json, orient='records')

        duplicadas = []
        novas_linhas = []

        for _, row in dataframe.iterrows():
            data = convert_date(row['data'])
            if not data:
                print()
            if len(row['documento']) > 45:
                print(row)
            # Verificar se a linha já existe no banco de dados
            existe = tbExtrato.objects.filter(
                ~Q(status=0),
                comissao_id=request.comissao if request.comissao else 1,  # Valor padrão para comissao_id
                data=data,
                documento=row['documento'],
                historico=row['historico'],
                credito=row['credito'] if row['credito'] != '' else None,  # Tratar valores vazios
                debito=row['debito'] if row['debito'] != '' else None  # Tratar valores vazios
            ).exists()

            if existe:
                duplicadas.append(row)
            else:
                novas_linhas.append(row)

        # Redirecionar para a página de importação
        request.session['duplicadas'] = [row.to_dict() for row in duplicadas]
        request.session['novas_linhas'] = [row.to_dict() for row in novas_linhas]

        return redirect('importacao')
    
    else:   # GET request, não faz nada e redireciona para balance
        pass

    return redirect('transaction')