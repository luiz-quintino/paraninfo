from datetime import date, datetime
import logging
from django.conf import settings
from pathlib import Path, PurePosixPath
from django.core.paginator import Paginator
from django.http import FileResponse, Http404
from django.contrib.auth.decorators import user_passes_test
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.core.exceptions import PermissionDenied
from django.contrib.auth.models import User, Group
from django.contrib.auth.views import LoginView
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from email.utils import formataddr, parseaddr
import uuid as uuid_generate # Certifique-se de que o módulo uuid está importado corretamente
from django.utils.timezone import localtime, get_current_timezone, localdate, timezone, now
from datetime import timedelta, datetime
from django.urls import reverse
from users.models import (
    tbAssociados,
    tbAssociadosListView,
    tbAssociadosCredentials,
    tbConvidado,
    tbDocumentos,
    lstTipoAssociado,
    lstSituacao,
)
from products.models import tbCompra
from home.models import tbLog
from paraninfo_admin.models import tbComissao
from utils import (
    add_excel_export_menu_option,
    can_export_excel,
    convert_date,
    excel_response,
    log_exception_and_save,
    save_log,
    is_admin,
    is_app_admin,
    user_role,
)
from django.core.files.storage import FileSystemStorage
from django.core.files.storage import default_storage
from django.db import DatabaseError, transaction as db_transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.db.models.functions import Collate
from config.menus import menu_url,  MENU_USERS_INCLUIR_USUARIO, \
                                    MENU_USERS_DEFINICAO_ACESSO, \
                                    MENU_USERS_CONVIDADOS, \
                                    MENU_USERS_PAGAMENTOS, \
                                    MENU_USERS_GERAR_CONVITE, \
                                    MENU_USERS_ACEITAR_CONVIDADOS, \
                                    MENU_VOLTAR, \
                                    MENU_PRODUTOS_USER, \
                                    MENU_PRODUTOS, \
                                    MENU_BALANCE_MY 

from config.constants import MESSAGE_TYPE_INFO, \
                             MESSAGE_TYPE_ERROR, \
                             MESSAGE_TYPE_WARNING, \
                             MESSAGE_TYPE_SUCCESS, \
                             MESSAGE_TYPE_CONFIRM

from config.constants import ATIVO
from upload_limits import document_size_error, image_size_error
from email_app.manage_email import send_paraninfo_email, EMAIL_FICHA_DE_INSCRICAO_ATUALIZACAO, EMAIL_FICHA_DE_INSCRICAO_ENVIO, EMAIL_FICHA_DE_INSCRICAO_APROVADA
from balance.services.balance_calc import user_balance


logger = logging.getLogger(__name__)


def _required_guest_name(value):
    name = str(value or '').strip()
    if not name:
        raise ValueError('Informe o nome completo do responsável antes de aprovar o convidado.')
    return name


def _digits_only(value: str) -> str:
    return ''.join(character for character in value if character.isdigit())


def _email_already_in_use(email: str, exclude_uuid=None) -> bool:
    """Checa email em cadastros e contas de login, ignorando o próprio registro."""
    email = email.strip().lower()
    if not email:
        return False

    associates = tbAssociados.objects.filter(email__iexact=email, situacao=ATIVO)
    guests = tbConvidado.objects.filter(email__iexact=email, situacao_id=1)
    if exclude_uuid:
        associates = associates.exclude(uuid=exclude_uuid)
        guests = guests.exclude(uuid=exclude_uuid)

    auth_users = User.objects.filter(
        Q(username__iexact=email) | Q(email__iexact=email)
    )
    if exclude_uuid:
        auth_users = auth_users.exclude(last_name=str(exclude_uuid))

    return associates.exists() or guests.exists() or auth_users.exists()


def _normalize_invitation_date(value: str) -> str:
    """Aceita a data com ou sem barras e retorna dd/mm/aaaa quando válida."""
    digits = _digits_only(value)
    if len(digits) == 8:
        value = f'{digits[:2]}/{digits[2:4]}/{digits[4:]}'
    try:
        return datetime.strptime(value.strip(), '%d/%m/%Y').strftime('%d/%m/%Y')
    except ValueError:
        return ''


def _normalize_invitation_cpf(value: str) -> str:
    digits = _digits_only(value)
    if len(digits) == 11:
        return f'{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}'
    return value.strip()


def _normalize_invitation_phone(value: str) -> str:
    digits = _digits_only(value)
    if len(digits) == 11:
        return f'({digits[:2]}) {digits[2:7]}-{digits[7:]}'
    if len(digits) == 10:
        return f'({digits[:2]}) {digits[2:6]}-{digits[6:]}'
    return value.strip()


def _normalize_invitation_cep(value: str) -> str:
    digits = _digits_only(value)
    if len(digits) == 8:
        return f'{digits[:5]}-{digits[5:]}'
    return value.strip()


def _invitation_date_for_form(value):
    if not value:
        return ''
    if hasattr(value, 'strftime'):
        return value.strftime('%d/%m/%Y')
    value = str(value).strip()
    for date_format in ('%d/%m/%Y', '%Y-%m-%d', '%Y%m%d'):
        try:
            return datetime.strptime(value, date_format).strftime('%d/%m/%Y')
        except ValueError:
            continue
    return value


def _render_invitation(request, *, route_uuid, invitation_uuid=None, record=None,
                       form_uuid=None, form_data=None, message=None, expired=False):
    initial_data = {}
    if record:
        initial_data = {
            field: getattr(record, field, '') or ''
            for field in (
                'nome_responsavel', 'nascimento_responsavel', 'email', 'cpf',
                'telefone', 'aluno', 'nome_de_guerra', 'nascimento_aluno',
                'sexo', 'matricula', 'endereco', 'numero', 'complemento',
                'bairro', 'cidade', 'cep',
            )
        }
        initial_data['nascimento_responsavel'] = _invitation_date_for_form(
            initial_data['nascimento_responsavel']
        )
        initial_data['nascimento_aluno'] = _invitation_date_for_form(
            initial_data['nascimento_aluno']
        )
    if form_data:
        initial_data.update(form_data)

    if message is None:
        message = {
            'type': 'info',
            'text': 'Preencha a Ficha de Inscrição abaixo e submeta os dados para registro.',
            'title': 'Ficha de Inscrição',
            'function': '',
        }

    context = {
        'uuid': form_uuid or (str(record.uuid) if record else ''),
        'route_uuid': route_uuid,
        'invitation_uuid': invitation_uuid,
        'message': message,
        'associado': initial_data,
        'editing': record is not None,
        'expired': expired,
        'file1_name': record.foto_identidade if record else '',
        'file2_name': record.foto_endereco if record else '',
    }
    return render(request, 'users/invitation.html', context)


def invitation_view(request, uuid):
    """Cria um cadastro via convite ou permite editar o cadastro pendente pelo UUID."""
    record = tbConvidado.objects.filter(uuid=uuid).first()
    editing = record is not None
    convite_field = None

    if editing:
        if record.situacao_id != 1:
            return _render_invitation(
                request,
                route_uuid=uuid,
                record=record,
                message={
                    'type': 'error', 'title': 'Convite expirado',
                    'text': 'Este convite expirou ou não permite mais alterações.',
                },
                expired=True,
            )
        invitation_uuid = str(record.uuid)
    else:
        convite_field = tbComissao.objects.filter(convite_uuid=uuid).first()
        convite_log_field = (
            tbLog.objects.filter(id=convite_field.convite_log_id).first()
            if convite_field else None
        )
        if not convite_field or not convite_log_field:
            return _render_invitation(
                request, route_uuid=uuid,
                message={
                    'type': 'error', 'title': 'Convite inválido',
                    'text': 'Convite inválido! Solicite um novo convite.',
                },
                expired=True,
            )
        if convite_log_field.data + timedelta(days=2) < localtime(now()):
            return _render_invitation(
                request, route_uuid=uuid,
                message={
                    'type': 'error', 'title': 'Convite expirado',
                    'text': 'Convite expirado! Solicite um novo convite.',
                },
                expired=True,
            )
        invitation_uuid = uuid

    if request.method == 'GET':
        if editing:
            return _render_invitation(
                request, route_uuid=uuid, record=record,
                invitation_uuid=invitation_uuid,
            )

        form_uuid = str(uuid_generate.uuid4())
        request.session['new_uuid'] = form_uuid
        return _render_invitation(
            request, route_uuid=uuid, invitation_uuid=invitation_uuid,
            form_uuid=form_uuid,
            message={
                'type': 'info', 'title': 'Ficha de Inscrição',
                'text': f'Você recebeu um convite para participar da {convite_field.nome_comissao}.',
            },
        )

    # O link de edição é um token próprio: o UUID precisa corresponder ao registro.
    if editing:
        if str(request.POST.get('uuid', '')) != str(record.uuid) or record.situacao_id != 1:
            return _render_invitation(
                request, route_uuid=uuid, record=record,
                message={
                    'type': 'error', 'title': 'Convite expirado',
                    'text': 'Este convite expirou ou não permite mais alterações.',
                },
                expired=True,
            )
        record_uuid = str(record.uuid)
    else:
        record_uuid = request.session.get('new_uuid')
        if not record_uuid or request.POST.get('uuid') != record_uuid:
            return _render_invitation(
                request, route_uuid=uuid, invitation_uuid=invitation_uuid,
                message={
                    'type': 'error', 'title': 'Sessão expirada',
                    'text': 'Sessão expirada. Abra novamente o link do convite.',
                },
                expired=True,
            )

    cpf = _normalize_invitation_cpf(request.POST.get('cpf', ''))
    nascimento_responsavel = _normalize_invitation_date(
        request.POST.get('nascimento_responsavel', '')
    )
    nascimento_aluno = _normalize_invitation_date(
        request.POST.get('nascimento_aluno', '')
    )
    telefone = _normalize_invitation_phone(request.POST.get('telefone', ''))
    cep = _normalize_invitation_cep(request.POST.get('cep', ''))
    file_rg = request.FILES.get('file1')
    file_endereco = request.FILES.get('file2')

    form_data = {
        field: request.POST.get(field, '').strip()
        for field in (
            'nome_responsavel', 'email', 'aluno', 'nome_de_guerra', 'sexo',
            'matricula', 'endereco', 'numero', 'complemento', 'bairro', 'cidade',
        )
    }
    form_data.update({
        'cpf': cpf,
        'telefone': telefone,
        'cep': cep,
        'nascimento_responsavel': nascimento_responsavel,
        'nascimento_aluno': nascimento_aluno,
    })

    errors = []
    required_fields = (
        'nome_responsavel', 'email', 'aluno', 'nome_de_guerra', 'sexo',
        'matricula', 'endereco', 'numero', 'bairro', 'cidade',
    )
    if any(not form_data[field] for field in required_fields):
        errors.append('Preencha todos os campos obrigatórios.')
    try:
        validate_email(form_data['email'])
    except ValidationError:
        errors.append('Informe um endereço de email válido.')
    if _email_already_in_use(form_data['email'], exclude_uuid=record_uuid):
        errors.append(
            'Este email já está cadastrado e é utilizado para login. '
            'Informe outro endereço de email.'
        )
    if not nascimento_responsavel or not nascimento_aluno:
        errors.append('Informe datas válidas no formato dd/mm/aaaa.')
    if len(_digits_only(cpf)) != 11:
        errors.append('Informe um CPF com 11 números.')
    if len(_digits_only(telefone)) not in (10, 11):
        errors.append('Informe um telefone com DDD e 8 ou 9 números.')
    if len(_digits_only(cep)) != 8:
        errors.append('Informe um CEP com 8 números.')
    if tbConvidado.objects.filter(
        cpf=cpf,
        situacao_id=1,
    ).exclude(uuid=record_uuid).exists():
        errors.append('Já existe uma ficha pendente para este CPF.')
    if not editing and (not file_rg or not file_endereco):
        errors.append('Anexe o documento de identidade e o comprovante de residência.')
    for uploaded_file in (file_rg, file_endereco):
        if not uploaded_file:
            continue
        extension = Path(uploaded_file.name).suffix.lower()
        if extension == '.pdf':
            size_error = document_size_error(uploaded_file)
            if size_error:
                errors.append(size_error)
        if extension in {'.jpg', '.jpeg'}:
            size_error = image_size_error(uploaded_file)
            if size_error:
                errors.append(size_error)
        if extension not in {'.jpg', '.jpeg', '.pdf'}:
            errors.append('Os documentos anexados devem estar no formato JPG ou PDF.')

    if errors:
        return _render_invitation(
            request, route_uuid=uuid, invitation_uuid=invitation_uuid,
            record=record if editing else None,
            form_uuid=record_uuid,
            form_data=form_data,
            message={
                'type': 'error', 'title': 'Verifique os dados',
                'text': ' '.join(errors),
            },
        )

    fs = FileSystemStorage()
    if not editing:
        record = tbConvidado(uuid=record_uuid)
    record.data = convert_date(f'{datetime.now().date():%d/%m/%Y}')
    record.comissao = record.comissao if editing else convite_field.id
    record.email = form_data['email'].lower()
    record.nome_responsavel = form_data['nome_responsavel'].title()
    record.nascimento_responsavel = convert_date(nascimento_responsavel)
    record.cpf = cpf
    record.telefone = telefone
    record.aluno = form_data['aluno'].title()
    record.nome_de_guerra = form_data['nome_de_guerra'].title()
    record.sexo = form_data['sexo']
    record.nascimento_aluno = convert_date(nascimento_aluno)
    record.matricula = form_data['matricula']
    record.endereco = form_data['endereco'].title()
    record.numero = form_data['numero']
    record.complemento = form_data['complemento']
    record.bairro = form_data['bairro'].title()
    record.cidade = form_data['cidade'].title()
    record.cep = cep
    record.situacao_id = 1
    old_identity_file = record.foto_identidade if editing else None
    old_address_file = record.foto_endereco if editing else None
    saved_files = []
    try:
        if file_rg:
            file_extension = Path(file_rg.name).suffix.lower()
            record.foto_identidade = fs.save(
                f'{record.comissao}/documentos/{record_uuid}_rg{file_extension}',
                file_rg,
            )
            saved_files.append(record.foto_identidade)
        if file_endereco:
            file_extension = Path(file_endereco.name).suffix.lower()
            record.foto_endereco = fs.save(
                f'{record.comissao}/documentos/{record_uuid}_endereco{file_extension}',
                file_endereco,
            )
            saved_files.append(record.foto_endereco)
        with db_transaction.atomic():
            record.log_id = save_log(request, 'Ficha de Cadastro', 13)
            record.save()
    except (DatabaseError, OSError) as error:
        cleanup_error_log_ids = []
        for stored_path in saved_files:
            try:
                fs.delete(stored_path)
            except OSError as cleanup_error:
                cleanup_error_log_ids.extend(log_exception_and_save(
                    request,
                    cleanup_error,
                    logger,
                    f'Não foi possível remover documento de ficha incompleto: {stored_path}.',
                ))
        error_log_ids = log_exception_and_save(
            request,
            error,
            logger,
            'Falha ao salvar ficha de inscrição.',
        )
        error_log_ids.extend(cleanup_error_log_ids)
        record.foto_identidade = old_identity_file
        record.foto_endereco = old_address_file
        reference = (
            f'Procure o administrador e informe o ID do log: '
            f'{", ".join(map(str, error_log_ids))}.'
            if error_log_ids
            else 'Procure o administrador para verificar o erro.'
        )
        return _render_invitation(
            request,
            route_uuid=uuid,
            invitation_uuid=invitation_uuid,
            record=record if editing else None,
            form_uuid=record_uuid,
            form_data=form_data,
            message={
                'type': 'error',
                'title': 'Erro ao salvar ficha',
                'text': f'Não foi possível salvar a ficha. {reference}',
            },
        )

    cleanup_error_log_ids = []
    for previous_path, current_path in (
        (old_identity_file, record.foto_identidade),
        (old_address_file, record.foto_endereco),
    ):
        if previous_path and previous_path != current_path:
            try:
                fs.delete(previous_path)
            except OSError as error:
                cleanup_error_log_ids.extend(log_exception_and_save(
                    request,
                    error,
                    logger,
                    f'Não foi possível remover documento antigo da ficha: {previous_path}.',
                ))

    edit_url = request.build_absolute_uri(
        reverse('invitation', kwargs={'uuid': record.uuid})
    )

    primeiro_nome = record.nome_responsavel.split()[0].title()

    if convite_field:
        # Novo registro
        subject = f'Ficha de Inscrição - {convite_field.nome_curto}'
        success_message = EMAIL_FICHA_DE_INSCRICAO_ENVIO.format(
            primeiro_nome,
            convite_field.nome_curto,
            edit_url,
            request.session['user_data']['comissao_title']
        )

    else:
        # Edita um registro existente
        subject = f'Ficha de Inscrição - Revisão'
        success_message = EMAIL_FICHA_DE_INSCRICAO_ATUALIZACAO.format(primeiro_nome, edit_url, 
                                                                      request.session['user_data']['comissao_title'])

    user_email = record.email
    email_error = send_paraninfo_email(request=request, subject=subject, message_text=success_message, recipient_list=user_email)

    success_message = f'Ficha de Inscrição enviada com sucesso.\nVocê receberá um email de confirmação.\nUse o link a seguir caso necesside revisar algum dado. {edit_url}'

    if email_error:
        success_message = (
            email_error['text']
        )
    if cleanup_error_log_ids:
        cleanup_reference = (
            f'Procure o administrador e informe o ID do log: '
            f'{", ".join(map(str, cleanup_error_log_ids))}.'
        )
        success_message = f'{success_message} {cleanup_reference}'

    return _render_invitation(
        request,
        route_uuid=record.uuid,
        invitation_uuid=str(record.uuid),
        record=record,
        message={
            'type': 'success' if not email_error else 'warning',
            'title': 'Ficha enviada',
            'text': success_message,
        },
    )


def pdf_viewer(request, uuid, document_key):
    """Serve um PDF autorizado para o convite, sem expor o caminho local."""
    invited_record = tbConvidado.objects.filter(uuid=uuid).first()
    if invited_record:
        if invited_record.situacao_id != 1:
            raise Http404('Convite expirado.')
        comissao = get_object_or_404(tbComissao, id=invited_record.comissao)
    else:
        comissao = get_object_or_404(tbComissao, convite_uuid=uuid)
        convite_log = get_object_or_404(tbLog, id=comissao.convite_log_id)
        if convite_log.data + timedelta(days=2) < localtime(now()):
            raise Http404('Convite expirado.')

    # A URL recebe uma chave lógica, nunca um caminho ou nome de arquivo livre.
    # Para disponibilizar outro documento, inclua-o nesta lista permitida.
    documents = {
        'statute': (
            Path(str(comissao.id)) / 'ESTATUTO COMISSAO DE FORMATURA.pdf',
            'Regimento Interno.pdf',
        ),
        'certificate': (
            Path('Declaracao de Praticas de Certificacao da Autoridade Certificadora.pdf'),
            'Declaracao de Praticas de Certificacao.pdf',
        ),
    }
    document = documents.get(document_key)
    if document is None:
        raise Http404('Documento não encontrado.')

    relative_path, display_name = document
    resources_root = Path(settings.RESOURCES_ROOT).resolve()
    document_path = (resources_root / relative_path).resolve()

    try:
        document_path.relative_to(resources_root)
    except ValueError:
        raise Http404('Documento não encontrado.')

    if document_path.suffix.lower() != '.pdf' or not document_path.is_file():
        raise Http404('Documento não encontrado.')

    return FileResponse(
        document_path.open('rb'),
        content_type='application/pdf',
        filename=display_name,
    )


def user_document_view(request, uuid, document_key):
    """Exibe um documento lógico da ficha ou de um convidado pendente."""
    associated, guest, record = _get_accessible_document_owner(request, uuid)

    document_description = {
        'identity': 'identidade',
        'address': 'endereco',
    }.get(document_key)
    if not document_description:
        raise Http404('Documento não encontrado.')

    if associated:
        document = tbDocumentos.objects.filter(
            associado=associated,
            descricao=document_description,
            ativo=True,
        ).order_by('-id').first()
        filename = document.arquivo if document else ''
    else:
        guest_document_field = {
            'identidade': 'foto_identidade',
            'endereco': 'foto_endereco',
        }[document_description]
        filename = getattr(guest, guest_document_field, '')

    return _document_file_response(record, filename)


def _get_accessible_document_owner(request, uuid):
    associated = tbAssociados.objects.filter(uuid=uuid).first()
    guest = None if associated else tbConvidado.objects.filter(uuid=uuid).first()
    record = associated or guest
    if not record:
        raise Http404('Documento não encontrado.')

    is_owner = bool(
        request.user.is_authenticated
        and associated
        and str(associated.uuid) == str(request.user.last_name)
    )
    pending_guest_link = bool(guest and guest.situacao_id == 1)
    can_review_guest = (
        request.user.is_authenticated
        and ((is_admin(request) and user_role(request) in ['presidente', 'vice-presidente', 'secretario'])
             or is_app_admin(request))
    )
    if not is_owner and not can_review_guest and not pending_guest_link:
        raise Http404('Documento não encontrado.')
    if guest and guest.situacao_id != 1 and not can_review_guest:
        raise Http404('Documento não encontrado.')
    if request.user.is_authenticated:
        if record.comissao != request.comissao and not (
            getattr(request, 'is_sys_admin', False) or getattr(request, 'is_master', False)
        ):
            raise Http404('Documento não encontrado.')

    return associated, guest, record


def _document_file_response(record, filename):
    storage_path = PurePosixPath(filename) if filename else None
    valid_commission_path = bool(
        storage_path
        and len(storage_path.parts) == 3
        and storage_path.parts[0] == str(record.comissao)
        and storage_path.parts[1] == 'documentos'
    )
    extension = storage_path.suffix.lower() if storage_path else ''
    if (
        not filename
        or '\\' in filename
        or not storage_path
        or storage_path.is_absolute()
        or '..' in storage_path.parts
        or not valid_commission_path
        or extension not in {'.jpg', '.jpeg', '.pdf'}
    ):
        raise Http404('Documento não encontrado.')
    if not default_storage.exists(filename):
        raise Http404('Documento não encontrado.')

    return FileResponse(
        default_storage.open(filename, 'rb'),
        content_type='application/pdf' if extension == '.pdf' else 'image/jpeg',
        filename=storage_path.name,
        as_attachment=False,
    )


def user_document_by_id(request, uuid, document_id):
    associated, _guest, record = _get_accessible_document_owner(request, uuid)
    if not associated:
        raise Http404('Documento não encontrado.')

    document = tbDocumentos.objects.filter(
        id=document_id,
        associado=associated,
    ).first()
    if not document:
        raise Http404('Documento não encontrado.')
    if not document.ativo and not _can_manage_user_documents(request):
        raise Http404('Documento não encontrado.')

    return _document_file_response(record, document.arquivo)


def _can_manage_user_documents(request):
    return (
        user_role(request) in {'secretario', 'presidente', 'vice-presidente'}
        or is_admin(request)
    )


def _document_context(record, is_guest):
    if is_guest:
        active_documents = []
        for description, field, key in (
            ('identidade', 'foto_identidade', 'identity'),
            ('endereco', 'foto_endereco', 'address'),
        ):
            filename = getattr(record, field, '') or ''
            if filename:
                active_documents.append({
                    'descricao': description,
                    'url': reverse(
                        'user_document',
                        kwargs={'uuid': record.uuid, 'document_key': key},
                    ),
                    'ativo': True,
                })
        inactive_documents = []
    elif not record.pk:
        active_documents = []
        inactive_documents = []
    else:
        active_documents = list(
            tbDocumentos.objects.filter(
                associado=record,
                ativo=True,
            ).order_by('id')
        )
        for document in active_documents:
            document.url = reverse(
                'user_document_by_id',
                kwargs={'uuid': record.uuid, 'document_id': document.id},
            )
        inactive_documents = list(
            tbDocumentos.objects.filter(
                associado=record,
                ativo=False,
            ).order_by('id')
        )
        for document in inactive_documents:
            document.url = reverse(
                'user_document_by_id',
                kwargs={'uuid': record.uuid, 'document_id': document.id},
            )

    return {
        'active_documents': active_documents,
        'inactive_documents': inactive_documents,
    }


def _update_document_statuses(request, associated):
    document_ids = request.POST.getlist('document_ids')
    if not document_ids:
        return 0
    if not _can_manage_user_documents(request):
        raise PermissionDenied

    try:
        ids = [int(value) for value in document_ids]
        active_ids = {int(value) for value in request.POST.getlist('active_document_ids')}
    except ValueError as error:
        raise ValueError('IDs de documento inválidos.') from error

    if any(document_id <= 0 for document_id in ids) or len(set(ids)) != len(ids):
        raise ValueError('IDs de documento inválidos.')
    if not active_ids.issubset(ids):
        raise ValueError('Estado de documentos inválido.')

    documents = list(
        tbDocumentos.objects.filter(
            associado=associated,
            id__in=ids,
        )
    )
    if len(documents) != len(ids):
        raise ValueError('Um ou mais documentos não estão disponíveis.')

    with db_transaction.atomic():
        for document in documents:
            document.ativo = document.id in active_ids
            document.save(update_fields=['ativo'])

    return len(documents)


def _copy_guest_documents(guest_record, associado):
    for descricao, arquivo in (
        ('identidade', guest_record.foto_identidade),
        ('endereco', guest_record.foto_endereco),
    ):
        if arquivo:
            tbDocumentos.objects.create(
                associado=associado,
                data=associado.data,
                descricao=descricao,
                arquivo=arquivo,
                ativo=True,
            )


@login_required
@require_POST
def add_user_document(request, uuid):
    if not _can_manage_user_documents(request):
        raise PermissionDenied

    associado = get_object_or_404(tbAssociados, uuid=uuid)
    if associado.comissao != request.comissao and not (
        getattr(request, 'is_sys_admin', False) or getattr(request, 'is_master', False)
    ):
        raise Http404('Associado não encontrado.')

    descricao = request.POST.get('descricao', '').strip()
    uploaded_file = request.FILES.get('arquivo')
    if not descricao or len(descricao) > 30 or not uploaded_file:
        messages.error(request, 'Informe uma descrição de até 30 caracteres e selecione um arquivo.')
        return redirect('user_record', uuid=uuid)

    extension = Path(uploaded_file.name).suffix.lower()
    if extension not in {'.pdf', '.jpg', '.jpeg'}:
        messages.error(request, 'O arquivo deve estar no formato PDF ou JPG.')
        return redirect('user_record', uuid=uuid)
    size_error = (
        document_size_error(uploaded_file) if extension == '.pdf'
        else image_size_error(uploaded_file)
    )
    if size_error:
        messages.error(request, size_error)
        return redirect('user_record', uuid=uuid)

    header = uploaded_file.read(8)
    uploaded_file.seek(0)
    valid_pdf = extension == '.pdf' and header.startswith(b'%PDF-')
    valid_jpeg = extension in {'.jpg', '.jpeg'} and header.startswith(b'\xff\xd8\xff')
    if not (valid_pdf or valid_jpeg):
        messages.error(request, 'O conteúdo do arquivo não corresponde à extensão informada.')
        return redirect('user_record', uuid=uuid)

    storage = FileSystemStorage()
    saved_path = None
    try:
        saved_path = storage.save(
            f'{associado.comissao}/documentos/{uuid_generate.uuid4().hex}{extension}',
            uploaded_file,
        )
        tbDocumentos.objects.create(
            associado=associado,
            data=localdate(),
            descricao=descricao,
            arquivo=saved_path,
            ativo=True,
        )
    except (DatabaseError, OSError) as error:
        error_log_ids = []
        if saved_path:
            try:
                storage.delete(saved_path)
            except OSError as cleanup_error:
                error_log_ids.extend(log_exception_and_save(
                    request,
                    cleanup_error,
                    logger,
                    f'Não foi possível remover documento incompleto: {saved_path}.',
                ))
        error_log_ids.extend(log_exception_and_save(
            request,
            error,
            logger,
            f'Falha ao salvar documento do associado {associado.id}.',
        ))
        reference = (
            f'Procure o administrador e informe o ID do log: '
            f'{", ".join(map(str, error_log_ids))}.'
            if error_log_ids
            else 'Procure o administrador para verificar o erro.'
        )
        messages.error(request, f'Não foi possível registrar o documento. {reference}')
        return redirect('user_record', uuid=uuid)

    messages.success(request, 'Documento adicionado com sucesso.')
    return redirect('user_record', uuid=uuid)
                

@login_required()
def invited_view(request):
    '''
        View para gestão de convidados novos e geração de convites
        Os convites gerados têm validade de 2 dias
    '''
    message = {'type': 'info', 'text': '', 'title': 'Convidados', 'function': ''}
    convite_link = ''
    validade = ''

    if request.method == 'POST':
        # Gera novo convite
        if request.POST.get('generate_invite', ''):
            new_uuid = str(uuid_generate.uuid4())
            try:
                with db_transaction.atomic():
                    log_id = save_log(request, 'Geração de Convite', 12)
                    tbComissao.objects.filter(id=request.comissao).update(
                        convite_uuid=new_uuid,
                        convite_log_id=log_id,
                    )
            except DatabaseError as error:
                error_log_ids = log_exception_and_save(
                    request,
                    error,
                    logger,
                    'Falha ao gerar convite para associados.',
                )
                reference = (
                    f'Procure o administrador e informe o ID do log: '
                    f'{", ".join(map(str, error_log_ids))}.'
                    if error_log_ids
                    else 'Procure o administrador para verificar o erro.'
                )
                message['text'] = f'Não foi possível gerar o convite. {reference}'
                message['type'] = MESSAGE_TYPE_ERROR
            else:
                message['text'] = 'Convite gerado com sucesso!'
                message['type'] = MESSAGE_TYPE_SUCCESS
        
        elif request.POST.get('refused', ''):
            # Convidado foi recusado
            can_review_guest = (
                (is_admin(request) and user_role(request) in ['presidente', 'vice-presidente', 'secretario'])
                or is_app_admin(request)
            )
            if not can_review_guest:
                messages.error(request, 'Você não tem permissão para rejeitar convidados.')
                return redirect('invited')
            convidado_uuid = request.POST.get('refused', '')
            convidado_field = tbConvidado.objects.filter(
                uuid=convidado_uuid,
                comissao=request.comissao,
                situacao_id=1,
            ).first()
            if convidado_field:
                try:
                    with db_transaction.atomic():
                        convidado_field = tbConvidado.objects.select_for_update().get(
                            id=convidado_field.id,
                            situacao_id=1,
                        )
                        convidado_field.situacao_id = 3
                        convidado_field.save(update_fields=['situacao'])
                except tbConvidado.DoesNotExist:
                    message['text'] = 'Este convidado já foi processado.'
                    message['type'] = MESSAGE_TYPE_WARNING
                except DatabaseError as error:
                    error_log_ids = log_exception_and_save(
                        request,
                        error,
                        logger,
                        f'Falha ao recusar convidado {convidado_uuid}.',
                    )
                    reference = (
                        f'Procure o administrador e informe o ID do log: '
                        f'{", ".join(map(str, error_log_ids))}.'
                        if error_log_ids
                        else 'Procure o administrador para verificar o erro.'
                    )
                    message['text'] = f'Não foi possível recusar o convidado. {reference}'
                    message['type'] = MESSAGE_TYPE_ERROR
                else:
                    message['text'] = f'Convidado {convidado_field.nome_responsavel} recusado com sucesso!'
                    message['type'] = MESSAGE_TYPE_SUCCESS
            else:
                message['text'] = f'Convidado não encontrado, uuid:"{convidado_uuid}"'
                message['type'] = MESSAGE_TYPE_ERROR

    convite_field = tbComissao.objects.filter(id=request.comissao).first()
    if convite_field:
        convite_log_id = convite_field.convite_log_id
        convite_uuid = convite_field.convite_uuid 
        convite_log_field = tbLog.objects.filter(id=convite_log_id).first()
        if convite_log_field:
            convite_data = convite_log_field.data
            # verifica se a data de geração + 2 dias já passou
            validate_expired = convite_data + timedelta(days=2) < localtime(now())
            validade = (convite_data + timedelta(days=2)).strftime('%d/%m/%Y %H:%M')
            if not validate_expired:
                convite_link = request.build_absolute_uri(reverse('invitation', kwargs={'uuid': convite_uuid}))

    # filtra convidados com status 'novo'
    convidados = tbConvidado.objects.filter(comissao=request.comissao, situacao__situacao='novo').order_by('-id')
    if convidados:
        # gera df para exibição
        convidados_list = []
        for convidado in convidados:
            convidados_list.append({
                'nome_responsavel': convidado.nome_responsavel,
                'aluno': convidado.aluno,
                'nome_de_guerra': convidado.nome_de_guerra,
                'cpf': convidado.cpf,
                'email': convidado.email,
                'telefone': convidado.telefone,
                'data': f'{convidado.data:%d/%m/%Y}',
                'uuid': convidado.uuid,
            })
        

    # Cria side menu
    menu_options = [
        MENU_VOLTAR,
        MENU_USERS_GERAR_CONVITE,
    ]

    context = {
            'menu_options': menu_options,
            'message': message,
            'convite_link': convite_link,
            'validade': validade,
            'convidados_list': convidados_list if convidados else None,
        }
    
    return render(request, 'users/invited.html', context)

@login_required()
def user_list_view(request):
    user_records = []  # Inicializa a lista de registros
    show_search = False  # Inicializa a opção de busca como visível

    if is_admin(request):
        # Usuários com acesso admin verão todos os registros
        user_records = User.objects.all()  # Certifique-se de importar o modelo User
        show_search = True  # Oculta a opção de busca

    return render(request, 'user-list.html', {'user_records': user_records, 'show_search': show_search})

@login_required()
def user_list(request):
    exporting_excel = request.GET.get('export') == 'excel'
    if exporting_excel and not can_export_excel(request):
        raise PermissionDenied

    user_groups = request.user.groups.values_list('name', flat=True) if request.user.is_authenticated else []
    menu_options = [MENU_VOLTAR]

    count_new_users = tbAssociados.objects.filter(situacao='novo').count

    search_query = request.GET.get('search', '')  # Obtém o texto do filtro
    associados = tbAssociadosListView.objects.only(
        'uuid',
        'codigo_pagamento',
        'codigo_associado', 
        'nome_responsavel', 
        'aluno', 
        'nome_de_guerra', 
        'comissao'
    ).annotate(
        user_has_email=Exists(
            User.objects.filter(
                last_name=Collate(OuterRef('uuid'), 'utf8mb4_unicode_ci'),
                email__gt='',
            )
        ),
        user_has_password=Exists(
            User.objects.filter(
                last_name=Collate(OuterRef('uuid'), 'utf8mb4_unicode_ci'),
                password__gt='',
            )
        ),
    )  # Exibe apenas se há email/senha, sem trazer os valores para a listagem

    show_search = False  # Oculta a opção de busca
    appa = 0        # Tipo de acesso: 1=staff ou 2=app_admin
    compras = 0

    if is_admin(request) or is_app_admin(request):
        # Usuários com acesso admin verão todos os registros com a mesma comissão
        if is_app_admin(request):
            associados = associados.filter().order_by('comissao', 'codigo_pagamento') 
            appa = 2
        else:
            associados = associados.filter(comissao=request.comissao).order_by('codigo_pagamento') 
            appa = 1

        

        if search_query:
            # Filtrar os registros com base no texto de busca
            associados = \
                associados.filter(nome_responsavel__icontains=search_query) \
                | associados.filter(aluno__icontains=search_query) \
                | associados.filter(situacao__icontains=search_query) \
                | associados.filter(tipo__icontains=search_query) \
                | associados.filter(nome_de_guerra__icontains=search_query)
        show_search = True  # Exibe a opção de busca

        # Calcula a quantidade de produtos comprados por cada associado
        associados = associados.annotate(
                products_count=Count('compras_produtos')
            )


        # Cria side menu apenas para os perfis selecionados
        if user_role(request) in ['presidente', 'vice-presidente', 'secretario'] or is_app_admin(request):
            menu_options.append(MENU_USERS_INCLUIR_USUARIO) 
            menu_options.append(MENU_USERS_CONVIDADOS)

    else:
        # Usuário com acesso "user" verá apenas o próprio registro
        associados = associados.filter(id=request.user_id)

    if user_role(request) in {'presidente', 'vice-presidente', 'tesoureiro', 'fiscal'}:
        menu_options.append(MENU_USERS_PAGAMENTOS)

    add_excel_export_menu_option(request, menu_options)
    if exporting_excel:
        headers = [
            'Código de pagamento',
            'Código do Associado',
            'Nome do Responsável',
            'Aluno',
            'Nome de Guerra',
            'Situação',
        ]
        if appa > 0:
            headers.extend(['Compras', 'Acesso'])
        if appa == 2:
            headers.append('Comissão')

        rows = []
        for associado in associados:
            row = [
                associado.codigo_pagamento,
                associado.codigo_associado,
                associado.nome_responsavel,
                associado.aluno,
                associado.nome_de_guerra,
                associado.situacao,
            ]
            if appa > 0:
                access = ' / '.join(
                    label for label, present in (
                        ('Email', associado.user_has_email),
                        ('Senha', associado.user_has_password),
                    ) if present
                )
                row.extend([
                    associado.products_count,
                    access,
                ])
            if appa == 2:
                row.append(associado.comissao)
            rows.append(row)

        return excel_response(
            'lista_usuarios.xlsx',
            'Usuários',
            headers,
            rows,
        )

    # Paginação: 10 registros por página
    paginator = Paginator(associados, 10)
    page_number = request.GET.get('page')
    associados_page = paginator.get_page(page_number)

    context = {
        'associados': associados_page,
        'show_search': show_search,
        'menu_options': menu_options,
        'count_new_users': count_new_users,
        'appa': appa
    }

    return render(request, 'users/user_list.html', context)  # Renderiza o template com o contexto})


@login_required()
def user_payments(request):
    allowed_roles = {'secretario', 'presidente', 'vice-presidente', 'tesoureiro', 'fiscal'}
    if user_role(request) not in allowed_roles and not is_admin(request):
        raise PermissionDenied
    exporting_excel = request.GET.get('export') == 'excel'
    if exporting_excel and not can_export_excel(request):
        raise PermissionDenied

    today = date.today()
    associados = tbAssociados.objects.filter(
        comissao=request.comissao,
        situacao=ATIVO,
    ).order_by('codigo_pagamento', 'id')
    payment_rows = []

    for associado in associados:
        summary = user_balance(associado, today)
        payment_rows.append({
            'associado': associado,
            'total_paid': summary['total_paid'],
            'total_debit': summary['total_debit'],
            'total_received': summary['total_received'],
            'difference': summary['total_paid'] - summary['total_debit'] + summary['total_received'],
        })

    menu_options = [MENU_VOLTAR]
    add_excel_export_menu_option(request, menu_options)
    if exporting_excel:
        return excel_response(
            'pagamentos_associados.xlsx',
            'Pagamentos',
            [
                'Código de pagamento',
                'Código do associado',
                'Nome do responsável',
                'Total pago',
                'Total débito',
                'Total recebido',
                'Diferença',
            ],
            (
                [
                    row['associado'].codigo_pagamento,
                    row['associado'].codigo_associado,
                    row['associado'].nome_responsavel,
                    row['total_paid'],
                    row['total_debit'],
                    row['total_received'],
                    row['difference'],
                ]
                for row in payment_rows
            ),
        )

    return render(request, 'users/user_payments.html', {
        'menu_options': menu_options,
        'payment_rows': payment_rows,
    })


@login_required()
def user_products(request, uuid):
    message = {'type': 'info', 'text': '', 'title': 'Produtos do Usuário', 'function': ''}
    user_groups = request.user.groups.values_list('name', flat=True) if request.user.is_authenticated else []
    menu_options = [MENU_VOLTAR]

    # Busca o registro pelo UUID
    associado = tbAssociados.objects.filter(uuid=uuid).first()  # Busca pelo UUID

    if not associado:
        messages.error(request, "Registro não encontrado.")
        return redirect('user_list')

    # Cria side menu
    if uuid and ('app-admin' in user_groups or 'master' in user_groups or 'sys-admin' in user_groups):
        menu_options.append(menu_url(MENU_USERS_DEFINICAO_ACESSO, url=reverse('user_credential', kwargs={'uuid': associado.uuid})))

    context = {
        'associado': associado,
        'menu_options': menu_options,
        'message': message,
    }

    return render(request, 'users/user_products.html', context)

def store_user_fields(associado, convidado, request, uuid):
    # Garantir que os campos sejam strings vazias se estiverem None
    associado_dict = {}
    associado_dict['nome_responsavel'] = associado.nome_responsavel or ''
    associado_dict['aluno'] = associado.aluno or ''
    associado_dict['nome_de_guerra'] = associado.nome_de_guerra or ''
    associado_dict['email'] = associado.email or ''
    associado_dict['nascimento_responsavel'] = _invitation_date_for_form(associado.nascimento_responsavel)
    associado_dict['cpf'] = associado.cpf or ''
    associado_dict['telefone'] = associado.telefone or ''
    associado_dict['sexo'] = associado.sexo or ''
    associado_dict['nascimento_aluno'] = _invitation_date_for_form(associado.nascimento_aluno)
    associado_dict['matricula'] = associado.matricula or ''
    associado_dict['endereco'] = associado.endereco or ''  
    associado_dict['numero'] = associado.numero or ''  
    associado_dict['complemento'] = associado.complemento or ''  
    associado_dict['bairro'] = associado.bairro or ''  
    associado_dict['cidade'] = associado.cidade or ''  
    associado_dict['cep'] = associado.cep or ''  
    associado_dict['uuid'] = uuid or ''  
    associado_dict['comissao'] = associado.comissao or request.comissao

    if convidado:
        # registros para convidado
        # extrai o id do último associado de tbAssociados
        ultimo_associado = tbAssociados.objects.filter(comissao=request.comissao).order_by('-id').first()
        if ultimo_associado and ultimo_associado.id:
            # incrementa o código de pagamento
            codigo_pagamento = str(ultimo_associado.id + 1).zfill(2)
        else:
            codigo_pagamento = '01'

        associado_dict['codigo_associado'] = f"{request.comissao:02}{associado.matricula}{codigo_pagamento}"
        associado_dict['codigo_pagamento'] = codigo_pagamento
        associado_dict['tipo'] = 'socio'  
        associado_dict['situacao'] = ATIVO

    else:
        # registros para usuários atuais
        associado_dict['codigo_associado'] = associado.codigo_associado or ''
        associado_dict['codigo_pagamento'] = associado.codigo_pagamento or ''
        associado_dict['situacao'] = associado.situacao or ''
        associado_dict['tipo'] = associado.tipo.lower if associado.tipo else '' 

    return associado_dict
        

@login_required()
def user_record(request, uuid=None):
    message = {'type': 'info', 'text': '', 'title': 'Registro de usuário', 'function': ''}
    user_groups = request.user.groups.values_list('name', flat=True) if request.user.is_authenticated else []
    menu_options = [MENU_VOLTAR]
    convidado = False
    allow_edition = False  
    approved = False

    if uuid:
        # Busca o registro pelo UUID
        associado = tbAssociados.objects.filter(uuid=uuid).first()  # Busca pelo UUID
    else:
        # Cria um registro vazio para adição
        message['title'] = 'Registro de novo usuário'
        associado = tbAssociados()

    if not associado:
        # Verifica se tem convite de novo usuário para analisar
        associado = tbConvidado.objects.filter(uuid=uuid, situacao_id=1).first()
        if associado:
            convidado = True
            message['title'] = 'Registro de novo convidado'
            # link_for_user_edition = f'/user/invitation/{uuid}'
            
        else:
            # TODO: Mensagem de erro
            messages.error(request, "Registro não encontrado.")
            return redirect('user_list')

    guest_record = associado if convidado else None
    if convidado:
        # A ficha pendente não deve expor navegação para produtos/contabilidade.
        menu_options = []
        
    if (is_admin(request) and user_role(request) in ['presidente', 'vice-presidente', 'secretario']) or is_app_admin(request):
        # Usuários com acesso admin verão todos os registros
        allow_edition = True  # Oculta a opção de busca
        
    # Cria side menu
    if not convidado:
        if uuid and (user_role(request) in ['presidente', 'vice-presidente'] or is_app_admin(request)):
            menu_options.append(menu_url(MENU_USERS_DEFINICAO_ACESSO, url=reverse('user_credential', kwargs={'uuid': associado.uuid})))
            
        if uuid and (user_role(request) in ['presidente', 'vice-presidente', 'secretario'] or is_app_admin(request)):           
            menu_options.append(menu_url(MENU_PRODUTOS, url=reverse('products:product_list', kwargs={'UUID': associado.uuid})))

        if request.session['user_uuid'] == uuid or (uuid and (user_role(request) in ['presidente', 'vice-presidente', 'secretario'] or is_app_admin(request))):
            menu_options.append(menu_url(MENU_PRODUTOS_USER, url=reverse('products:product_my_list', kwargs={'UUID': associado.uuid})))
            menu_options.append(menu_url(MENU_BALANCE_MY, url=reverse('balance:balance_my', kwargs={'usuario': associado.uuid})))
    
    associado_dict = store_user_fields(associado, convidado, request, uuid)

    def render_email_error(error_text, submitted_email):
        message.update({
            'type': MESSAGE_TYPE_ERROR,
            'text': error_text,
            'title': 'Email não disponível',
        })
        associado_dict['email'] = submitted_email
        return render(request, 'users/user_record.html', {
            'associado': associado_dict,
            'allow_edition': allow_edition,
            'uuid': uuid,
            'menu_options': menu_options,
            'convidado': convidado,
            'tipo_list': lstTipoAssociado.objects.all().order_by('tipo'),
            'situacao_list': lstSituacao.objects.all().order_by('situacao'),
            'message': message,
            'can_manage_documents': _can_manage_user_documents(request),
            **_document_context(associado, convidado),
        })

    if request.method == 'POST':
        if request.POST.get('update_document_statuses'):
            try:
                _update_document_statuses(request, associado)
            except ValueError as error:
                messages.error(request, str(error))
                return redirect('user_record', uuid=uuid)
            except DatabaseError as error:
                error_log_ids = log_exception_and_save(
                    request,
                    error,
                    logger,
                    f'Falha ao atualizar documentos do associado {associado.id}.',
                )
                reference = (
                    f'Procure o administrador e informe o ID do log: '
                    f'{", ".join(map(str, error_log_ids))}.'
                    if error_log_ids
                    else 'Procure o administrador para verificar o erro.'
                )
                messages.error(request, f'Não foi possível atualizar os documentos. {reference}')
                return redirect('user_record', uuid=uuid)
            messages.success(request, 'Documentos atualizados com sucesso.')
            return redirect('user_record', uuid=uuid)

        if convidado and request.POST.get('approval')=='approved':   
            #****************************************************************************************************
            # Aprova convidado e salva no registro em tbAssociado
            #****************************************************************************************************
            can_review_guest = (
                (is_admin(request) and user_role(request) in ['presidente', 'vice-presidente', 'secretario'])
                or is_app_admin(request)
            )
            if not can_review_guest:
                messages.error(request, 'Você não tem permissão para aprovar este convidado.')
                return redirect('user_record', uuid=uuid)

            if tbAssociados.objects.filter(uuid=guest_record.uuid).exists():
                messages.error(request, 'Já existe um registro de associado para este convidado.')
                return redirect('user_record', uuid=uuid)

            ultimo_associado = tbAssociados.objects.filter(
                comissao=guest_record.comissao
            ).order_by('-id').first()
            codigo_pagamento = str((ultimo_associado.id if ultimo_associado else 0) + 1).zfill(2)

            def guest_value(field):
                value = request.POST.get(field) if field in request.POST else getattr(guest_record, field)
                return str(value or '').strip()

            try:
                guest_name = _required_guest_name(guest_value('nome_responsavel'))
            except ValueError as error:
                messages.error(request, str(error))
                return redirect('user_record', uuid=uuid)

            guest_email = guest_value('email').lower()
            try:
                validate_email(guest_email)
            except ValidationError:
                return render_email_error(
                    'Informe um endereço de email válido antes de aprovar o convidado.',
                    guest_email,
                )
            if _email_already_in_use(guest_email, exclude_uuid=guest_record.uuid):
                return render_email_error(
                    'Este email já está cadastrado e é utilizado para login. '
                    'Altere o email da ficha antes de aprovar o convidado.',
                    guest_email,
                )

            nascimento_responsavel = convert_date(
                _invitation_date_for_form(guest_value('nascimento_responsavel'))
            )
            nascimento_aluno = convert_date(
                _invitation_date_for_form(guest_value('nascimento_aluno'))
            )

            associado = tbAssociados(
                uuid=guest_record.uuid,
                data=localdate(),
                email=guest_email,
                nome_responsavel=guest_name.title(),
                nascimento_responsavel=nascimento_responsavel or guest_record.nascimento_responsavel,
                cpf=guest_value('cpf'),
                telefone=guest_value('telefone'),
                aluno=guest_value('aluno').title(),
                nome_de_guerra=guest_value('nome_de_guerra').title(),
                sexo=guest_value('sexo'),
                nascimento_aluno=nascimento_aluno or guest_record.nascimento_aluno,
                matricula=guest_value('matricula'),
                endereco=guest_value('endereco').title(),
                numero=guest_value('numero'),
                complemento=guest_value('complemento'),
                bairro=guest_value('bairro').title(),
                cidade=guest_value('cidade').title(),
                cep=guest_value('cep'),
                tipo='Socio',
                situacao='novo',
                codigo_pagamento=codigo_pagamento,
                codigo_associado=f'{guest_record.comissao:02}{guest_record.matricula}{codigo_pagamento}',
                comissao=guest_record.comissao,
            )

            try:
                with db_transaction.atomic():
                    associado.save()
                    _copy_guest_documents(guest_record, associado)
                    guest_record.situacao_id = 2
                    guest_record.save(update_fields=['situacao'])
            except DatabaseError as error:
                error_log_ids = log_exception_and_save(
                    request,
                    error,
                    logger,
                    f'Falha ao aprovar convidado {guest_record.uuid}.',
                )
                reference = (
                    f'Procure o administrador e informe o ID do log: '
                    f'{", ".join(map(str, error_log_ids))}.'
                    if error_log_ids
                    else 'Procure o administrador para verificar o erro.'
                )
                messages.error(
                    request,
                    f'Não foi possível aprovar o convidado. Nenhuma alteração foi concluída. '
                    f'{reference}',
                )
                return redirect('user_record', uuid=uuid)

            # Extrai código de pagamento do associado aprovado
            codigo_pagamento = associado.codigo_pagamento

            # Envia email de confirmação de associação aprovada
            subject = f'Associação aprovada'
            primeiro_nome = associado.nome_responsavel.split()[0].title()
            success_message = EMAIL_FICHA_DE_INSCRICAO_APROVADA.format(primeiro_nome, 
                                                                request.session['user_data']['comissao_title'],
                                                                codigo_pagamento,
                                                                codigo_pagamento,
                                                                request.session['user_data']['comissao_title'])

            email_error = send_paraninfo_email(request=request, subject=subject, message_text=success_message, recipient_list=associado.email)

            messages.success(request, 'Convidado aprovado com sucesso')
            if email_error:
                messages.warning(request, email_error['text'])
            return redirect('user_record', uuid=associado.uuid)

            #------------------------------------------------------------------------------------------------
        
        #****************************************************************************************************
        # Sava atualização no registro do associado
        #****************************************************************************************************
        submitted_email = request.POST.get('email', '').strip().lower()
        email_error = ''
        try:
            validate_email(submitted_email)
        except ValidationError:
            email_error = 'Informe um endereço de email válido.'

        if not email_error and _email_already_in_use(
            submitted_email,
            exclude_uuid=associado.uuid if uuid else None,
        ):
            email_error = (
                f'O email "{submitted_email}" já está cadastrado e é utilizado para login. '
                'Informe outro endereço de email.'
            )
        if email_error:
            return render_email_error(email_error, submitted_email)

        # Gera um UUID apenas para novos registros
        if not uuid or convidado:
            associado.data = localdate()
        
            if not uuid:
                associado.uuid = str(uuid_generate.uuid4())
                associado.codigo_associado = f"{request.comissao:02}{request.POST.get('matricula')}{request.POST.get('codigo_pagamento')}"

            if convidado:
                associado.uuid = uuid

        if not request.POST.get('comissao'):    
            # se não for informada comissão, usa o da sessão
            associado.comissao = request.comissao
        else:
            # modifica a comissão do associado
            associado.comissao = request.POST.get('comissao')
        
        associado.nome_responsavel = request.POST.get('nome_responsavel')
        associado.aluno = request.POST.get('aluno')
        associado.nome_de_guerra = request.POST.get('nome_de_guerra')
        associado.codigo_pagamento = request.POST.get('codigo_pagamento')
        associado.email = request.POST.get('email')
        associado.nascimento_responsavel = convert_date(request.POST.get('nascimento_responsavel'))
        associado.cpf = request.POST.get('cpf')
        associado.telefone = request.POST.get('telefone')
        associado.sexo = request.POST.get('sexo')
        associado.nascimento_aluno = convert_date(request.POST.get('nascimento_aluno'))
        associado.matricula = request.POST.get('matricula')
        associado.endereco = request.POST.get('endereco')
        associado.numero = request.POST.get('numero')
        associado.complemento = request.POST.get('complemento')
        associado.bairro = request.POST.get('bairro')
        associado.cidade = request.POST.get('cidade')
        associado.cep = request.POST.get('cep')
        associado.tipo = request.POST.get('tipo')
        associado.situacao = request.POST.get('situacao')
        # Salva o registro e, quando enviados, os estados dos documentos em conjunto.
        try:
            with db_transaction.atomic():
                associado.save()
                if request.POST.getlist('document_ids'):
                    _update_document_statuses(request, associado)
        except ValueError as error:
            messages.error(request, str(error))
            return redirect('user_record', uuid=uuid) if uuid else redirect('user_record')
        except DatabaseError as error:
            error_log_ids = log_exception_and_save(
                request,
                error,
                logger,
                f'Falha ao salvar associado {associado.id}.',
            )
            reference = (
                f'Procure o administrador e informe o ID do log: '
                f'{", ".join(map(str, error_log_ids))}.'
                if error_log_ids
                else 'Procure o administrador para verificar o erro.'
            )
            messages.error(request, f'Não foi possível salvar o registro. {reference}')
            return redirect('user_record', uuid=uuid) if uuid else redirect('user_record')

        message = {'type': MESSAGE_TYPE_SUCCESS, 
                    'text': 'Registro salvo com sucesso!',
                    'title': 'Atualização de registro',
                    }

        # Atualiza registros
        associado_dict = store_user_fields(associado, convidado, request, uuid)
        
    tipo_list = lstTipoAssociado.objects.all().order_by('tipo')
    situacao_list = lstSituacao.objects.all().order_by('situacao')
    context = {
        'associado': associado_dict, 
        'allow_edition': allow_edition, 
        'uuid': uuid,
        'menu_options': menu_options,
        'convidado': convidado,
        'tipo_list': tipo_list,
        'situacao_list': situacao_list,
        'message': message,
        'can_manage_documents': _can_manage_user_documents(request),
        **_document_context(associado, convidado),
    }

    return render(request, 'users/user_record.html', context)

@login_required
def user_credential(request, uuid):
    message = {}
    menu_options = [MENU_VOLTAR]
    # Tabela associados com apenas campos necessários
    associado = get_object_or_404(tbAssociadosCredentials, uuid=uuid)  # Busca pelo UUID
    groups = Group.objects.all().order_by('id')
    user_auth = User.objects.filter(last_name=associado.uuid).first()
    user_group_id = user_auth.groups.first().id if user_auth and user_auth.groups.exists() else 5

    allow_edition = False 

    if request.user.is_authenticated:
        logged_id = list(request.user.groups.values_list("id", flat=True))[0]

        if (is_admin(request) and logged_id <= user_group_id) or is_app_admin(request):
            # Usuários com acesso admin verão todos os registros
            allow_edition = True  # Oculta a opção de busca


    if request.method == 'POST':
        username = request.POST.get('email')
        email = request.POST.get('email')
        first_name = request.POST.get('first_name')
        last_name = uuid
        password = request.POST.get('password')
        group_id = request.POST.get('group') or 'socio'

        try:
            group_id = int(group_id) if group_id else 0
        except (TypeError, ValueError):
            message = {'type': MESSAGE_TYPE_ERROR, 
                    'text': 'Selecione um grupo de acesso válido.',
                    'title': 'Definição de Acesso',
                    }
        else:
            if group_id < logged_id:
                message = {'type': MESSAGE_TYPE_ERROR,
                        'text': 'Você não tem permissão para essa alteração.',
                        'title': 'Definição de Acesso',
                        }
                user_group_id = user_auth.groups.first().id if user_auth and user_auth.groups.exists() else None
            else:
                try:
                    with db_transaction.atomic():
                        group = Group.objects.get(id=group_id)
                        if not user_auth:
                            user_auth = User.objects.create(username=username)

                        user_auth.username = email
                        user_auth.email = email
                        user_auth.first_name = first_name
                        user_auth.last_name = last_name
                        if password:
                            user_auth.set_password(password)
                        user_auth.save()
                        save_log(
                            request,
                            description='tbUser',
                            evento_log_id=3,
                        )
                        user_auth.groups.set([group])
                except Group.DoesNotExist:
                    message = {
                        'type': MESSAGE_TYPE_ERROR,
                        'text': 'O grupo de acesso selecionado não existe.',
                        'title': 'Definição de Acesso',
                    }
                except DatabaseError as error:
                    error_log_ids = log_exception_and_save(
                        request,
                        error,
                        logger,
                        f'Falha ao atualizar credenciais do associado {uuid}.',
                    )
                    reference = (
                        f'Procure o administrador e informe o ID do log: '
                        f'{", ".join(map(str, error_log_ids))}.'
                        if error_log_ids
                        else 'Procure o administrador para verificar o erro.'
                    )
                    message = {
                        'type': MESSAGE_TYPE_ERROR,
                        'text': f'Não foi possível atualizar as credenciais. {reference}',
                        'title': 'Definição de Acesso',
                    }
                else:
                    groups = Group.objects.all()
                    user_group_id = group.id
                    message = {'type': MESSAGE_TYPE_SUCCESS,
                            'text': 'Credenciais atualizadas com sucesso!',
                            'title': 'Definição de Acesso',
                            }
        
    context = {
        'user': user_auth,
        'associado': associado,
        'groups': groups,
        'user_group_id': user_group_id,
        'allow_edition': allow_edition,
        'menu_options': menu_options,
        'message': message
    }
    return render(request, 'users/user_credential.html', context)
