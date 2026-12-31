from django.conf import settings
from transaction.models import tbExtrato, tbTransacao, lsttransacao, tbAssociados
from products.models import tbProduto
from balance.models import tbRelatorio
from products.models import tbCompra, tbParcelamento
from paraninfo_admin.models import tbComissao
from home.models import tbLog

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from django.db.models import Sum
from django.db import transaction
import copy
import logging
import uuid
from datetime import datetime, date
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from PyPDF2 import PdfFileReader, PdfFileWriter
from PIL import ImageFont
from Crypto.Hash import SHA1 
import io
import os
import copy
import json
import math
from utils import get_user_from_log_id, save_erro_log, save_log
from config.constants import MONTHS, FIELDS_USED_FOR_COTA, SEND_ALL_EMAILS
from config.constants import ATIVO
from certificate.cert_lib.sign_document import signing_by_cert_id

logger = logging.getLogger(__name__)


def _save_error_logs(request, errors):
    if not errors:
        return []
    try:
        return save_erro_log(request, errors)
    except Exception:
        logger.exception('Não foi possível registrar os erros do fechamento no banco.')
        return []


def _cleanup_report_files(working_path, final_path=None, remove_final=False):
    paths = [working_path, *working_path.parent.glob(f'{working_path.stem}.signed_*.pdf')]
    if remove_final and final_path:
        paths.append(final_path)

    cleanup_errors = {}
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            logger.exception('Não foi possível remover o arquivo temporário %s.', path)
            cleanup_errors[f'cleanup_report:{path.name}'] = error
    return cleanup_errors


def month_enclosed(request, comissao: dict, extratos, progress_callback=None):
    """
    Realiza o fechamento mensal do mês anterior
    +---------------------+   +----------------------+   +---------------------+   +---------------------+
    |                     |   |                      |   |                     |   |                     |   
    | cria relatorio PDF  o-->|Atualiza tbTransacaoo o-->| Atualiza Associados o-->| Atualiza tbComissao |
    |                     |   |                      |   |                     |   |                     |   
    +---------------------+   +----------------------+   +---------------------+   +---------------------+
    cria e assina relatorio   resumo de transações       situação de pagamento     atualiza mês e sequência
                                no mês e adiciona          de cada associado         de fecamento
                                cota ao valor do poudto    e envia por email

    """

    def report_progress(message):
        if progress_callback:
            progress_callback(message)

    report_progress('Montando dados do relatório de fechamento...')
    sequence = comissao['sequence']     # 8
    title = comissao['title']           # 'COMISSÃO DE FORMATURA DOS SÓCIOS TURMAS DO 6º ANO 2023'
    inscricao = comissao['inscricao']   # '1478340/001-2'
    cnpj = comissao['cnpj']             # '50.945.607/0001-12'
    comissao_id = comissao['comissao_id']
    year = comissao['year']             # mês para o fechamento
    month = comissao['month']           # ano para o fechamento

    main_data =  {'comissao_id': comissao_id, 'year':year, 'month':month, 'sequence':sequence}

    # Filtra as transações e lista em ordem inversa de data e id, para que as transações mais recentes venham primeiro
    report_progress('Carregando transações anteriores do período...')
    transaction_report = tbTransacao.objects.filter(
        comissao_id=comissao_id,
    ).order_by('-data', '-id')

    # Extrai key, value de tbTransacao
    report_progress('Carregando tipos de transação para montar o relatório...')
    transaction_list = lsttransacao.objects.order_by('pk')
    popup_list = []
    for transacao_ in transaction_list:
        popup_list.append(transacao_.key_name)

    # Cria o caminho do modelo de relatório em PDF e da pasta onde será salvo o relatório
    model_name = os.path.join(Path(settings.RESOURCES_ROOT), 'livro_caixa_template.pdf')  
    folder_name = f'media/{str(comissao_id)}/reports/{str(year)}'

    # Cria uma lista de dicionários com os dados dos extratos
    report_progress('Preparando movimentações do período para o relatório...')
    data_list = []
    for extrato in extratos:
        data_list.append({
            'data': {'value': extrato.data.strftime('%d/%m/%Y')},
            'operacao': {'value': extrato.historico},
            'credito': {'value': float(extrato.credito) if extrato.credito else 0.0},
            'debito': {'value': float(extrato.debito) if extrato.debito else 0.0},
            'nota': {'value': extrato.transacao.key_name if extrato.transacao else ''},
            'user*': {'value': str(extrato.codigo_pagamento) if extrato.codigo_pagamento else ''},
            'doc': {'value': ''},
            'cc': {'value': 'CC'}
        })

    if data_list[0]['operacao']['value'] != 'SALDO ANTERIOR':
        # Precisa do saldo anterior para não dar erro nas totalizações
        # transacao_ =  lsttransacao.objects.filter(key_name='Saldo CC').first()
        valor = float(
            tbTransacao.objects
                .filter(
                    comissao_id=comissao['comissao_id'],
                    transacao__key_name='Saldo CC',
                )
                .order_by('-id')
                .values_list('valor', flat=True)
                .first()
                or 0.0
            )
        
        data_list.insert(0,{})
        data_list[0] = copy.deepcopy(data_list[1])
        data_list[0]['operacao']['value'] = 'SALDO ANTERIOR'
        data_list[0]['credito']['value'] = valor
        data_list[0]['debito']['value'] = 0.0
        data_list[0]['user*']['value'] = ''
        data_list[0]['nota']['value'] = 'Saldo inicial'
        data_list[0]['doc']['value'] = ''
        data_list[0]['cc']['value'] = 'CC'

    # verifica se o SALDO ANTERIOR já existe no data_list. Se existir, exclui, pra manter somente o primeiro
    for i in range(1, len(data_list)):
        if data_list[i]['operacao']['value'] == 'SALDO ANTERIOR':
            del data_list[i]
            break
    
    # Soma aplicações anteriores e as aplicações deste extrato.
    report_progress('Calculando saldos e aplicações financeiras...')
    total_anterior = float(tbTransacao.objects.filter(
        comissao_id=main_data['comissao_id'],
        transacao__key_name='Aplicação financeira',
    ).aggregate(total=Sum('valor'))['total'] or 0.0)

    soma_extrato = sum(
        item['debito']['value']
        for item in data_list
        if item['operacao']['value'] == 'APLICAÇÃO RDC'
    )
    t_aplicacao = total_anterior + soma_extrato

    # pega o hash do relatório anterior
    report_progress('Consultando o hash do relatório anterior...')
    report_hash = tbRelatorio.objects.filter(
            comissao_id=comissao_id,
        ).order_by('-sequencia').first()
    report_hash = report_hash.hash if report_hash else ''

    report_folder = settings.BASE_DIR / folder_name
    working_path = report_folder / f'.closing-{uuid.uuid4().hex}.pdf'

    # Cria configurações para o relatório
    config = {
        'title': title,
        'inscription': inscricao,
        'cnpj': cnpj,
        'month': MONTHS.get(month,1),
        'doc': str(sequence).zfill(2),
        'hash': report_hash,
        'popup': popup_list,
        "t_aplicacao": t_aplicacao,
        'signatures': [
            {'title': 'Comissão de Formatura', 'name': 'Tesoureiro', 'document': ''},
            {'title': 'Comissão de Formatura', 'name': 'Fiscal', 'document': ''},
            {'title': 'Comissão de Formatura', 'name': 'Presidente', 'document': ''}
        ],
        'folder_name': report_folder,
        'working_path': working_path,
        'model_name': model_name
    }

    
    # *******************************************************************************************************************************
    # Cria o relatório em PDF usando o modelo e os dados coletados
    # *******************************************************************************************************************************
    error = {}
    error_log_ids = []
    report_name = working_path
    notifications = []
    try:
        report_progress('Gerando relatório PDF do fechamento...')
        file_name, totals = create_account_report(request, data_list, config)
        report_progress('Relatório PDF gerado. Preparando assinaturas digitais...')
    except Exception as exception:
        logger.exception('Falha ao gerar o relatório do fechamento.')
        error['report'] = exception
        error.update(_cleanup_report_files(working_path))
        report_progress(f'Erro ao gerar relatório PDF: {type(exception).__name__}: {exception}')

    if not error:
        final_path = report_folder / file_name
        report_published = False
        try:
            with transaction.atomic():
                report_progress('Localizando responsáveis pelas assinaturas do relatório...')
                user_id_assinaturas = [
                    get_user_from_log_id(extratos[0].log_registro_id),
                    get_user_from_log_id(extratos[0].log_fechamento_id),
                    request.user_id,
                ]

                for position_id, user_id_assinatura in enumerate(user_id_assinaturas):
                    report_progress(
                        f'Assinando relatório digitalmente ({position_id + 1}/'
                        f'{len(user_id_assinaturas)})...'
                    )
                    cert_id = tbAssociados.objects.filter(
                        id=user_id_assinatura
                    ).first().certificado
                    report_name, cert_id_new = signing_by_cert_id(
                        file_pdf=report_name,
                        cert_id=cert_id,
                        index_position=position_id,
                        user_id=user_id_assinatura,
                        comissao=comissao['title'],
                    )
                    if cert_id != cert_id_new:
                        tbAssociados.objects.filter(id=user_id_assinatura).update(
                            certificado=cert_id_new
                        )

                report_hash = search_hash(report_name)
                report_progress('Atualizando transações e recalculando valores das cotas...')
                update_transactions(transaction_list, transaction_report, totals, main_data)
                update_cota_in_product(main_data)

                report_progress('Marcando movimentações do período como fechadas...')
                tbExtrato.objects.filter(
                    comissao_id=comissao_id,
                    data__year=year,
                    data__month=month,
                    status=2,
                ).update(status=3)

                mes = month + 1 if month < 12 else 1
                ano = year + 1 if month == 12 else year
                sequence += 1
                report_progress('Atualizando mês e sequência da comissão...')
                tbComissao.objects.filter(id=comissao_id).update(
                    ano=ano,
                    mes=mes,
                    sequence=sequence,
                )

                report_progress('Registrando relatório do fechamento no banco de dados...')
                tbRelatorio.objects.create(
                    comissao_id=comissao_id,
                    sequencia=sequence,
                    arquivo=file_name,
                    pasta=folder_name,
                    hash=report_hash,
                    data=date.today(),
                )

                report_progress('Atualizando pagamentos dos associados...')
                notifications = update_associado(
                    comissao_id,
                    main_data,
                    progress_callback=report_progress,
                )

                if final_path.exists():
                    raise FileExistsError(f'Já existe um relatório neste caminho: {final_path}')
                os.replace(report_name, final_path)
                report_published = True
        except Exception as exception:
            logger.exception('Falha durante as atualizações do fechamento mensal.')
            error['closing_updates'] = exception
            error.update(_cleanup_report_files(
                working_path,
                final_path=final_path,
                remove_final=report_published,
            ))
            report_progress(
                f'Erro no fechamento: {type(exception).__name__}: {exception}'
            )

    if not error:
        for associado, summary in notifications:
            try:
                send_email_to_associado(associado, summary, main_data)
            except Exception as exception:
                logger.exception(
                    'Falha ao enviar resumo de pagamento ao associado %s.',
                    associado.id,
                )
                error[f'email_associado_{associado.id}'] = exception

    if error:
        report_progress('Fechamento com erro(s); registrando detalhes...')
        error_log_ids = _save_error_logs(request, error)
    else:
        report_progress('Etapas do fechamento concluídas; validando resultado...')

    return error, error_log_ids


def update_associado(comissao_id, main_data, progress_callback=None):
    associados = tbAssociados.objects.filter(
        comissao=comissao_id,
        situacao=ATIVO  # Associado ativo
    )
    total_associados = associados.count()
    if progress_callback:
        progress_callback(f'Atualizando pagamentos dos associados (0/{total_associados})...')

    today = date.today()
    if today.month != main_data['month'] or today.year != main_data['year']:
        today = datetime.strptime(f'1/{main_data["month"]}/{main_data["year"]}', "%d/%m/%Y").date()

    skip_notification = tbComissao.objects.filter(
        id=comissao_id
    ).values_list('skip_email_notification', flat=True).first()
    notifications = []
    for index, associado in enumerate(associados, start=1):
        if progress_callback and (index == 1 or index % 25 == 0 or index == total_associados):
            progress_callback(
                f'Atualizando pagamentos dos associados ({index}/{total_associados})...'
            )
        # calcula o resumo do historico de pagamento para o associado
        summary = user_balance(associado, today)

        # cria uma pacela de multa se existir pagamento em aberto
        if summary['fine'] > 0 :
            tbParcelamento.objects.create(
                plano_pagamento=summary['plan'],
                parcela_numero=0,
                valor=summary['fine'],
                dt_vencimento=today,
                origem=3,
            )
            
        # cria uma pacela de juros se existir pagamento em aberto
        if summary['interest'] > 0:
            tbParcelamento.objects.create(
                plano_pagamento=summary['plan'],
                parcela_numero=0,
                valor=summary['interest'],
                dt_vencimento=today,
                origem=4,
            )
        if skip_notification != 1:
            notifications.append((associado, summary))
    return notifications


def send_email_to_associado(associado, summary, main_data):
    from django.core.mail import EmailMessage
    from django.template.loader import render_to_string

    if SEND_ALL_EMAILS or (not SEND_ALL_EMAILS and associado.email == 'luiz.quintino@gmail.com'):
        # subject = f"Email de teste do Paraninfo - Não responda"
        subject = f"Resumo de Pagamento - {main_data['month']}/{main_data['year']}'"
        message = render_to_string('email_associado_summary.html', {
            'associado': associado,
            'summary': summary,
        })
        email = EmailMessage(subject, message, to=[associado.email])
        email.content_subtype = "html"
        if not email.send():
            raise RuntimeError(f'O servidor não enviou o email para {associado.email}.')


def update_cota_in_product(main_data):
    cota_id = lsttransacao.objects.filter(key_name='Valor da cota').first().id
    cota_value = tbTransacao.objects.filter(
                comissao_id=main_data.get('comissao_id'),
                transacao_id=cota_id)
    if cota_value:
        cota_sum = cota_value.aggregate(total=Sum('valor'))['total'] or Decimal('0.00')
            
        tbProduto.objects.filter(
            ativo=1,
            ajustar_cota=1,
        ).update(vr_acrescimo=cota_sum)
    

def update_transactions(transaction_list, transaction_report, totals, main_data):
    for transaction_ in transaction_list:
        # evita duplica entradas especiais
        key = transaction_.key_name

        valor = Decimal(str(totals.get(key, 0.0))).quantize(Decimal('0.01'))
        # cria um novo registro em tbTransacao com o valor de cada tipo de transação no mês
        tbTransacao.objects.create( 
            sequencia=main_data.get('sequence'),
            data=date(main_data.get('year'), main_data.get('month'), 1),
            comissao_id=main_data.get('comissao_id'),
            transacao=transaction_,
            valor=valor,
        )

    # Atualiza o valor da cota usando a transação já carregada em transaction_list.
    transaction_id = next(
        (
            item.pk for item in transaction_list
            if item.key_name == 'Valor da cota'
        ),
        None,
    )
    count_users = tbAssociados.objects.filter(situacao=ATIVO).count() or 1
    total_cota = sum(
        (totals.get(field, 0) for field in FIELDS_USED_FOR_COTA),
    )
    cota = Decimal(str(total_cota / count_users)).quantize(Decimal('0.01'))

    if transaction_id is not None:
        tbTransacao.objects.filter(
            sequencia=main_data.get('sequence'),
            data=date(main_data.get('year'), main_data.get('month'), 1),
            comissao_id=main_data.get('comissao_id'),
            transacao_id=transaction_id,
        ).update(valor=cota)


def create_account_report(request, data_list: list, config: dict) -> dict:
    """ Cria o relatório em PDF usando o modelo e os dados coletados """
    pdf_in = PdfFileReader(config.get('model_name'))
    pdf_out = PdfFileWriter()

    current_year = str(datetime.strptime(data_list[0]['data'].get('value'), '%d/%m/%Y').year)
    current_date = date.today().strftime("%d/%m/%Y")
    current_month = config.get('month')
    doc_number = config.get('doc','')
    sig_hash = config.get('hash','')
    cnpj = config.get('cnpj','')
    inscription = config.get('inscription','')
    title = config.get('title','')[:60]

    items = len(data_list)
    l_pages = ([35] * ((items + 10) // 35)) if items > 34 else [items] if items > 24 else []
    l_pages += [(items + 10) % 35] if items > 35 else [items] if items < 25 else [35 - items]
    # l_pages = [5, 16, 8, 5]
    font_file = os.path.join(Path(settings.RESOURCES_ROOT), 'resources/times.ttf')
    # if os.path.exists(font_file):
        # pass
    # pdfmetrics.registerFont(TTFont('Times-Roman', font_file._str)) #??
    # font = ImageFont.truetype(font_file, 12)
    # sizex, sizey = font.getsize('A')
    sizex = math.ceil(pdfmetrics.stringWidth('A', 'Times-Roman', 12)) 
    ascent,descent = pdfmetrics.getAscentDescent('Times-Roman', 12)
    sizey = math.ceil(ascent - descent) 
    t_cred = 0
    t_deb = 0
    totals = {}
    for page in range(len(l_pages)):
        packet = io.BytesIO()
        can = canvas.Canvas(packet, pagesize=A4)
        can.setFont('Times-Roman', 12)

        start_line = 820
        pag_number = f'{page + 1}/{len(l_pages)}'
        can.drawString((7 + (64-len(title))/2) * sizex, start_line - sizey * 3, title)
        can.drawString(7 * sizex, start_line - sizey * 11, current_year)
        can.drawString(14 * sizex, start_line - sizey * 11, current_date)
        can.drawString(23 * sizex, start_line - sizey * 11, inscription)
        can.drawString(34 * sizex, start_line - sizey * 11, cnpj)

        can.drawString(50 * sizex, start_line - sizey * 11, doc_number)
        can.drawString(57 * sizex, start_line - sizey * 11, pag_number)
        can.drawString(6 * sizex, start_line - sizey * 13, f'Ref. {current_month}')
        can.setFont('Times-Roman', 10)
        can.drawString(39 * sizex, start_line - sizey * 13, sig_hash)

        col = [7, 13, 35, 40, 46, 61]
        start_line = 57 * sizey
        # can.setFont('Times-Roman', 10)
        for row, data_row in enumerate(data_list):
            if sum(l_pages[:page]) <= row < sum(l_pages[:page + 1]):
                key = data_row['nota']['value'].split(':')[0]
                if key in config.get('popup'):
                    totals[key] = (data_row['credito']['value'] + data_row['debito']['value'] +
                                                    totals.get(key, 0.0))

                for column, (key, item) in enumerate(data_row.items()):
                    if column < len(col):
                        if key == 'credito':
                            t_cred += item.get('value')
                            if item.get("value"):
                                can.drawString(col[column] * sizex, start_line - (row - sum(l_pages[:page])) * 15,
                                                f'{item.get("value"):0.2f}')
                        elif key == 'debito':
                            t_deb += item.get('value')
                            if item.get("value"):
                                can.drawString(col[column] * sizex, start_line - (row - sum(l_pages[:page])) * 15,
                                                f'{item.get("value"):0.2f}')
                        elif key == 'nota':
                            note = item.get('value') + ' ' + data_row['user*'].get('value') + ' ' + data_row[
                                'doc'].get('value')
                            can.drawString(col[column] * sizex, start_line - (row - sum(l_pages[:page])) * 15,
                                            note)
                        elif key == 'user*':
                            note = 'cc' if data_row['cc'].get('value') else '$'
                            can.drawString(col[column] * sizex, start_line - (row - sum(l_pages[:page])) * 15,
                                            note)
                        else:
                            can.drawString(col[column] * sizex, start_line - (row - sum(l_pages[:page])) * 15,
                                            str(item.get('value')))
                can.drawString(5 * sizex, start_line - (row - sum(l_pages[:page])) * 15, f'{row}')

        # Posição das assinaturas
        coli = [105, 270, 435]
        rowi = [50, 125]
        can.setFont('Times-Roman', 10)

        if page == len(l_pages) - 1:
            # Insere a soma total na última página
            row = l_pages[-1]   # última linha de dados

            can.drawString(5 * sizex, start_line - (row + 0) * 15, 156 * '-')
            can.drawString(col[2] * sizex, start_line - (row + 1) * 15, f'{t_cred:0.2f}')
            can.drawString(col[3] * sizex, start_line - (row + 1) * 15, f'{t_deb:0.2f}')
            can.drawString(5 * sizex, start_line - (row + 2) * 15, 156 * '-')

            can.drawString(col[1] * sizex, start_line - (row + 3) * 15, 'SALDO CC ==>')
            can.drawString(col[2] * sizex, start_line - (row + 3) * 15, f'{t_cred - t_deb:0.2f}')

            if config.get("t_aplicacao") > 0:
                can.drawString(col[1] * sizex, start_line - (row + 4) * 15, 'SALDO INVESTIMENTOS ==>')
                can.drawString(col[2] * sizex, start_line - (row + 4) * 15, f'{config.get("t_aplicacao"):0.2f}')
                can.drawString(col[1] * sizex, start_line - (row + 5) * 15, 'SALDO TOTAL ==>')
                can.drawString(col[2] * sizex, start_line - (row + 5) * 15, f'{config.get("t_aplicacao") + t_cred - t_deb:0.2f}')

            names = config.get('signatures')
            for i in range(6):
                if len(names) > i:
                    can.drawString(coli[i % 3] - sizex / 2, rowi[i // 3], names[i].get('name'))
                    can.drawString(coli[i % 3] - sizex / 2, rowi[i // 3] + 15, names[i].get('title'))
                    can.drawString(coli[i % 3] - sizex / 2, rowi[i // 3] + 15 * 2, names[i].get('document'))

        can.save()
        packet.seek(0)
        new_pdf = PdfFileReader(packet)
        pdf_ref = copy.deepcopy(pdf_in)

        pdf_ref.pages[0].mergePage(new_pdf.pages[0])
        pdf_out.addPage(pdf_ref.pages[0])

    file_name = f'{current_year}-{current_month}-livro caixa.pdf'

    totals['Total Credito'] = t_cred - totals['Saldo inicial']
    totals['Total Debito'] = t_deb
    totals['Saldo CC'] = f'{t_cred - t_deb:0.2f}'
    totals['Saldo Total CC + Apl'] = f'{config.get("t_aplicacao") + t_cred - t_deb:0.2f}'

    # Cria o caminho, se não existe
    os.makedirs(config.get('folder_name'), exist_ok=True)

    with Path(config['working_path']).open('wb') as output:
        pdf_out.write(output)

    return file_name, totals


def user_balance(associado, today):
    # Cria uma lista de dicionários com os dados dos extratos e das compras do associado
    rows = []
    payment_code = str(associado.codigo_pagamento or '').strip()
    if payment_code.isdigit():
        extratos = tbExtrato.objects.filter(
            comissao_id=associado.comissao,
            codigo_pagamento=int(payment_code),
            status=tbExtrato.STATUS_EXTRATO_BALANCO_FECHADO,
        ).select_related('transacao').order_by('data', 'id')
    else:
        extratos = tbExtrato.objects.none()
    for extrato in extratos:
        paid = extrato.credito or Decimal('0.00')
        received = Decimal('0.00')
        if paid == 0 and (extrato.debito or Decimal('0.00')) > 0:
            received = extrato.debito
        rows.append({
            'date': extrato.data,
            'paid': paid,
            'debit': Decimal('0.00'),
            'received': received,
            'description': extrato.transacao.key_name if extrato.transacao else '',
            'product_uuid': None,
            'order': extrato.id,
        })

    purchases = list(
        tbCompra.objects.filter(
            associado_id=associado.id,
            status=tbCompra.STATUS_APROVADO,
        ).select_related('produto').order_by('id')
    )
    plan_codes = {purchase.plano_pagamento for purchase in purchases if purchase.plano_pagamento}
    schedules = tbParcelamento.objects.filter(
        plano_pagamento__in=plan_codes
    ).order_by('dt_vencimento', 'id')
    products_by_plan = {
        purchase.plano_pagamento: purchase.produto
        for purchase in purchases
        if purchase.plano_pagamento and purchase.produto
    }
    for installment in schedules:
        product = products_by_plan.get(installment.plano_pagamento)
        if not product:
            continue

        product_description = 'multa' if installment.origem == 4 else 'juros' if installment.origem == 3 else product.produto
        product_uuid = associado.uuid if installment.origem < 3 else None
        rows.append({
            'date': installment.dt_vencimento,
            'paid': Decimal('0.00'),
            'debit': installment.valor,
            'received': Decimal('0.00'),
            'description': product_description,
            'product_uuid': product_uuid,
            'order': 1_000_000_000 + installment.id,
            'plan': list(plan_codes)
        })

    summary = _payment_history_summary(rows, today, associado)
    return summary

def _payment_history_summary(rows, today, associado):
    # Organiza as linhas de extrato e compras em ordem de data e separa em linhas passadas e futuras
    rows = sorted(rows, key=lambda row: (row['date'], row.get('order', 0)))
    past_rows = [row for row in rows if row['date'] <= today]
    future_rows = [row for row in rows if row['date'] > today]

    total_paid = sum((row['paid'] for row in past_rows), Decimal('0.00'))
    total_debit = sum((row['debit'] for row in past_rows), Decimal('0.00'))
    total_received = sum((row['received'] for row in past_rows), Decimal('0.00'))
    grand_total_paid = sum((row['paid'] for row in rows), Decimal('0.00'))
    grand_total_debit = sum((row['debit'] for row in rows), Decimal('0.00'))
    grand_total_received = sum((row['received'] for row in rows), Decimal('0.00'))
    balance = total_paid - total_debit
    plan_ = [row['plan'] for row in rows if (row['date'] <= today and row.get('plan'))]
    plan = None if not plan_ else plan_[-1][-1]

    last_debit_date = max(
        (row['date'] for row in past_rows if row['debit'] > 0),
        default=None,
    )

    if balance < 0:
        if last_debit_date is None:
            last_debit_date = min(
                (row['date'] for row in past_rows if row['paid'] > 0),
                default=today,)
            
        overdue_days = max(0, (today - last_debit_date).days)
        fine = (-balance * Decimal('0.02')).quantize(Decimal('0.01'))
        interest = (
            -balance * Decimal('0.00033') * overdue_days
        ).quantize(Decimal('0.01'))

    else:
        overdue_days = 0
        fine = Decimal('0.00')
        interest = Decimal('0.00')

    next_month = today.month #+ 1 if today.month < 12 else 1
    next_year = today.year #+ 1 if today.month == 1 else today.year

    next_debit = sum(
        (
            row['debit']
            for row in future_rows
            if row['debit'] > 0
            and row['date'].year == next_year
            and row['date'].month == next_month
        ),
        Decimal('0.00'),
    )
    # show_next_payment = next_debit > 0 or balance < 0
    show_next_payment = True

    # Converte o código de pagamento em valor decimal para os centavos
    codigo_pagamento_ = (associado.codigo_pagamento if associado.codigo_pagamento else 0)/100
    codigo_pagamento_ = 0 if codigo_pagamento_ >= 1 else codigo_pagamento_
    codigo_pagamento = Decimal(f'{codigo_pagamento_:.2f}').quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    next_payment = ((next_debit + max(Decimal('0.00'), -balance) + fine + interest)
        .quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    
    next_payment = next_payment + codigo_pagamento if show_next_payment else None
    

    return {
        'past_rows': past_rows,
        'future_rows': future_rows,
        'total_paid': total_paid,
        'total_debit': total_debit,
        'total_received': total_received,
        'grand_total_paid': grand_total_paid,
        'grand_total_debit': grand_total_debit,
        'grand_total_received': grand_total_received,
        'balance': balance,
        'fine': fine,
        'interest': interest,
        'overdue_days': overdue_days,
        'next_debit': next_debit,
        'next_payment': next_payment,
        'next_payment_month': MONTHS[today.month].title(),
        'show_next_payment': show_next_payment,
        'plan': plan
    }

def search_hash(file_name:str) -> str:
    if os.path.exists(file_name):
        with open(file_name, 'rb') as f:
            data = f.read()

        if data:
            my_hash = SHA1.new(data).hexdigest()
            return my_hash
    return ''