from datetime import date
from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.template.loader import get_template
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse
from openpyxl import load_workbook

from upload_limits import (
    DOCUMENT_SIZE_ERROR,
    IMAGE_SIZE_ERROR,
    MAX_DOCUMENT_SIZE,
    MAX_IMAGE_SIZE,
    document_size_error,
    image_size_error,
)
from utils import add_excel_export_menu_option, can_export_excel, excel_response
from .models import tbAssociados
from .views import (
    _copy_guest_documents,
    _document_context,
    _required_guest_name,
    _update_document_statuses,
    add_user_document,
    user_document_by_id,
)


class GuestApprovalValidationTests(SimpleTestCase):
    def test_guest_name_is_required_before_approval(self):
        with self.assertRaisesRegex(ValueError, 'nome completo'):
            _required_guest_name('   ')

        self.assertEqual(_required_guest_name(' Ana Silva '), 'Ana Silva')


class DocumentUploadLimitTests(SimpleTestCase):
    def test_document_at_the_limit_is_accepted(self):
        uploaded_file = SimpleNamespace(size=MAX_DOCUMENT_SIZE)

        self.assertIsNone(document_size_error(uploaded_file))

    def test_document_over_the_limit_is_rejected(self):
        uploaded_file = SimpleNamespace(size=MAX_DOCUMENT_SIZE + 1)

        self.assertEqual(document_size_error(uploaded_file), DOCUMENT_SIZE_ERROR)

    def test_image_at_the_limit_is_accepted(self):
        uploaded_file = SimpleNamespace(size=MAX_IMAGE_SIZE)

        self.assertIsNone(image_size_error(uploaded_file))

    def test_image_over_the_limit_is_rejected(self):
        uploaded_file = SimpleNamespace(size=MAX_IMAGE_SIZE + 1)

        self.assertEqual(image_size_error(uploaded_file), IMAGE_SIZE_ERROR)


class AssociateDocumentTests(SimpleTestCase):
    uuid = '3de8b0ad-3149-4c8f-a882-7c4c0d29ad4c'

    def test_associate_data_is_a_date_field(self):
        self.assertEqual(tbAssociados._meta.get_field('data').get_internal_type(), 'DateField')

    @patch('users.views.tbDocumentos.objects.create')
    def test_approval_copies_each_guest_document_to_associate(self, create_document):
        guest = SimpleNamespace(
            foto_identidade='1/documentos/uuid_rg.pdf',
            foto_endereco='1/documentos/uuid_endereco.jpg',
        )
        associate = SimpleNamespace(id=12, data='2026-12-30')

        _copy_guest_documents(guest, associate)

        self.assertEqual(create_document.call_args_list, [
            call(
                associado=associate,
                data=associate.data,
                descricao='identidade',
                arquivo=guest.foto_identidade,
                ativo=True,
            ),
            call(
                associado=associate,
                data=associate.data,
                descricao='endereco',
                arquivo=guest.foto_endereco,
                ativo=True,
            ),
        ])

    @patch('users.views.tbDocumentos.objects.filter')
    def test_associate_document_context_uses_active_document_paths(self, filter_documents):
        associate = SimpleNamespace(id=12, pk=12, uuid=self.uuid)
        active_documents = [
            SimpleNamespace(id=3, descricao='identidade', arquivo='1/documentos/id.pdf'),
            SimpleNamespace(id=4, descricao='endereco', arquivo='1/documentos/address.jpg'),
        ]
        filter_documents.side_effect = lambda **filters: SimpleNamespace(
            order_by=lambda *_args: active_documents if filters['ativo'] else []
        )

        context = _document_context(associate, is_guest=False)

        self.assertEqual([document.descricao for document in context['active_documents']], [
            'identidade',
            'endereco',
        ])
        self.assertEqual(
            [document.url for document in context['active_documents']],
            [
                reverse('user_document_by_id', kwargs={'uuid': self.uuid, 'document_id': 3}),
                reverse('user_document_by_id', kwargs={'uuid': self.uuid, 'document_id': 4}),
            ],
        )
        self.assertEqual(context['inactive_documents'], [])

    @patch('users.views.tbDocumentos.objects.filter')
    def test_inactive_documents_receive_download_urls(self, filter_documents):
        associate = SimpleNamespace(id=12, pk=12, uuid=self.uuid)
        inactive_document = SimpleNamespace(id=5, descricao='documento antigo')
        filter_documents.side_effect = lambda **filters: SimpleNamespace(
            order_by=lambda *_args: [inactive_document] if filters['ativo'] is False else []
        )

        context = _document_context(associate, is_guest=False)

        self.assertEqual(
            inactive_document.url,
            reverse('user_document_by_id', kwargs={'uuid': self.uuid, 'document_id': 5}),
        )
        self.assertEqual(context['inactive_documents'], [inactive_document])

    def test_document_tables_render_headers_and_active_status(self):
        request = RequestFactory().get('/')
        request.user = SimpleNamespace(is_authenticated=False)
        active_document = SimpleNamespace(
            id=3,
            data=date(2026, 12, 30),
            descricao='Documento ativo',
            url='/active-document/',
        )
        inactive_document = SimpleNamespace(
            id=4,
            data=date(2026, 12, 29),
            descricao='Documento inativo',
            url='/inactive-document/',
        )

        html = get_template('users/user_record.html').render({
            'request': request,
            'csrf_token': 'test-token',
            'associado': SimpleNamespace(uuid=self.uuid),
            'message': {},
            'active_documents': [active_document],
            'inactive_documents': [inactive_document],
            'can_manage_documents': True,
            'allow_edition': False,
            'convidado': False,
            'tipo_list': [],
            'situacao_list': [],
        })

        self.assertNotIn('Documentos ativos', html)
        self.assertEqual(html.count('<th scope="col">Data</th>'), 1)
        self.assertIn('30/12/2026', html)
        self.assertIn('29/12/2026', html)
        self.assertIn('href="/inactive-document/"', html)
        self.assertIn('ATIVO</span>', html)
        self.assertIn('class="user-document-inactive-row"', html)
        self.assertIn('name="active_document_ids" value="3" checked', html)
        self.assertIn('name="active_document_ids" value="4"', html)
        self.assertEqual(html.count('type="checkbox"'), 2)
        self.assertEqual(html.count('name="document_ids"'), 2)

    def test_guest_context_uses_temporary_document_fields(self):
        guest = SimpleNamespace(
            uuid=self.uuid,
            foto_identidade='1/documentos/id.pdf',
            foto_endereco='',
        )

        context = _document_context(guest, is_guest=True)

        self.assertEqual(
            [document['descricao'] for document in context['active_documents']],
            ['identidade'],
        )
        self.assertEqual(context['inactive_documents'], [])

    def test_new_associate_context_does_not_query_documents_before_save(self):
        associate = SimpleNamespace(pk=None)

        context = _document_context(associate, is_guest=False)

        self.assertEqual(context['active_documents'], [])
        self.assertEqual(context['inactive_documents'], [])

    @patch('users.views._can_manage_user_documents', return_value=True)
    @patch('users.views.tbDocumentos.objects.filter')
    @patch('users.views.db_transaction.atomic', return_value=nullcontext())
    def test_document_status_post_updates_only_submitted_associate_documents(
        self, _atomic, filter_documents, _can_manage
    ):
        inactive = SimpleNamespace(id=10, ativo=False, save=Mock())
        active = SimpleNamespace(id=11, ativo=True, save=Mock())
        filter_documents.return_value = [inactive, active]
        request = RequestFactory().post(
            '/',
            {
                'document_ids': ['10', '11'],
                'active_document_ids': ['10'],
            },
        )

        updated_count = _update_document_statuses(request, SimpleNamespace(id=12))

        self.assertEqual(updated_count, 2)
        self.assertTrue(inactive.ativo)
        self.assertFalse(active.ativo)
        inactive.save.assert_called_once_with(update_fields=['ativo'])
        active.save.assert_called_once_with(update_fields=['ativo'])

    @patch('users.views.messages.success')
    @patch('users.views.get_object_or_404')
    @patch('users.views.FileSystemStorage')
    @patch('users.views.tbDocumentos.objects.create')
    @patch('users.views._can_manage_user_documents', return_value=True)
    def test_authorized_manager_can_add_a_pdf_document(
        self, _can_manage, create_document, storage_class, get_associate, _success
    ):
        associated = SimpleNamespace(comissao=7)
        get_associate.return_value = associated
        storage_class.return_value.save.return_value = '7/documentos/new.pdf'
        request = RequestFactory().post(
            '/',
            {
                'descricao': 'Identidade',
                'arquivo': SimpleUploadedFile('identity.pdf', b'%PDF-1.7 test file'),
            },
        )
        request.user = SimpleNamespace(is_authenticated=True)
        request.comissao = 7

        response = add_user_document(request, self.uuid)

        self.assertEqual(response.status_code, 302)
        create_document.assert_called_once()
        self.assertEqual(create_document.call_args.kwargs['associado'], associated)
        self.assertEqual(create_document.call_args.kwargs['descricao'], 'Identidade')
        self.assertEqual(create_document.call_args.kwargs['arquivo'], '7/documentos/new.pdf')
        self.assertTrue(create_document.call_args.kwargs['ativo'])

    @patch('users.views.messages.error')
    @patch('users.views.get_object_or_404')
    @patch('users.views.FileSystemStorage')
    @patch('users.views.tbDocumentos.objects.create')
    @patch('users.views._can_manage_user_documents', return_value=True)
    def test_add_document_rejects_file_with_mismatched_content(
        self, _can_manage, create_document, storage_class, get_associate, error_message
    ):
        get_associate.return_value = SimpleNamespace(comissao=7)
        request = RequestFactory().post(
            '/',
            {
                'descricao': 'Identidade',
                'arquivo': SimpleUploadedFile('identity.pdf', b'not a PDF'),
            },
        )
        request.user = SimpleNamespace(is_authenticated=True)
        request.comissao = 7

        response = add_user_document(request, self.uuid)

        self.assertEqual(response.status_code, 302)
        storage_class.return_value.save.assert_not_called()
        create_document.assert_not_called()
        error_message.assert_called_once()

    @patch('users.views._can_manage_user_documents', return_value=False)
    def test_add_document_requires_document_management_permission(self, _can_manage):
        request = RequestFactory().post('/')
        request.user = SimpleNamespace(is_authenticated=True)

        with self.assertRaises(PermissionDenied):
            add_user_document(request, self.uuid)

    @patch('users.views._can_manage_user_documents', return_value=False)
    @patch('users.views._get_accessible_document_owner')
    @patch('users.views.tbDocumentos.objects.filter')
    def test_document_download_rejects_inactive_document(
        self, filter_documents, get_owner, _can_manage
    ):
        associated = SimpleNamespace(id=12)
        get_owner.return_value = (associated, None, associated)
        filter_documents.return_value.first.return_value = SimpleNamespace(
            ativo=False,
            arquivo='1/documentos/inactive.pdf',
        )

        with self.assertRaises(Http404):
            user_document_by_id(RequestFactory().get('/'), self.uuid, 3)

    @patch('users.views._document_file_response')
    @patch('users.views._can_manage_user_documents', return_value=True)
    @patch('users.views._get_accessible_document_owner')
    @patch('users.views.tbDocumentos.objects.filter')
    def test_document_manager_can_download_inactive_document(
        self, filter_documents, get_owner, _can_manage, file_response
    ):
        associated = SimpleNamespace(id=12)
        document = SimpleNamespace(ativo=False, arquivo='1/documentos/inactive.pdf')
        expected_response = object()
        get_owner.return_value = (associated, None, associated)
        filter_documents.return_value.first.return_value = document
        file_response.return_value = expected_response

        response = user_document_by_id(RequestFactory().get('/'), self.uuid, 3)

        self.assertIs(response, expected_response)
        file_response.assert_called_once_with(associated, document.arquivo)


class ExcelExportUtilityTests(SimpleTestCase):
    @patch('utils.is_admin', return_value=False)
    @patch('utils.user_role', return_value='fiscal')
    def test_fiscal_cannot_export_excel(self, _user_role, _is_admin):
        self.assertFalse(can_export_excel(RequestFactory().get('/')))

    @patch('utils.is_admin', return_value=False)
    @patch('utils.user_role', return_value='secretario')
    def test_secretary_can_export_excel(self, _user_role, _is_admin):
        self.assertTrue(can_export_excel(RequestFactory().get('/')))

    def test_excel_response_creates_a_valid_workbook_and_keeps_formula_text_as_text(self):
        response = excel_response(
            'export.xlsx',
            'Exportação',
            ['Descrição', 'Valor'],
            [['=1+1', 12.5]],
        )

        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        workbook = load_workbook(BytesIO(response.content), data_only=False)
        worksheet = workbook.active
        self.assertEqual(worksheet.title, 'Exportação')
        self.assertEqual(worksheet['A1'].value, 'Descrição')
        self.assertEqual(worksheet['A2'].value, '=1+1')
        self.assertEqual(worksheet['A2'].data_type, 's')
        self.assertEqual(worksheet['B2'].value, 12.5)
        self.assertEqual(worksheet.freeze_panes, 'A2')

    @patch('utils.can_export_excel', return_value=True)
    def test_export_menu_option_preserves_current_filters(self, _can_export):
        request = RequestFactory().get('/users/user-list/?search=ana&page=3')
        menu_options = []

        add_excel_export_menu_option(request, menu_options)

        self.assertEqual(menu_options[0]['name'], 'Exportar para Excel')
        self.assertIn('search=ana', menu_options[0]['url'])
        self.assertIn('page=3', menu_options[0]['url'])
        self.assertIn('export=excel', menu_options[0]['url'])

    @patch('utils.can_export_excel', return_value=False)
    def test_export_menu_option_is_omitted_for_unauthorized_role(self, _can_export):
        menu_options = []

        add_excel_export_menu_option(RequestFactory().get('/users/user-list/'), menu_options)

        self.assertEqual(menu_options, [])
