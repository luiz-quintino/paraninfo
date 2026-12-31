from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from email_app.manage_email import (
    purchase_approved_mail,
    purchase_mail,
    send_paraninfo_email,
)
from email_app.models import tbEmail
from email_app.views import email_detail
from users.models import tbAssociados
from config.constants import ATIVO


class PurchaseMailTests(SimpleTestCase):
    @patch('email_app.manage_email.tbMediaFiles.objects.filter')
    @patch('email_app.manage_email.tbAssociados.objects.filter')
    @patch('email_app.manage_email.EmailMultiAlternatives')
    def test_purchase_email_includes_product_description(
        self,
        email_constructor,
        president_filter,
        media_filter,
    ):
        president_filter.return_value.first.return_value = None
        media_filter.return_value.first.return_value = None
        request = SimpleNamespace(
            session={'user_data': {'comissao_presidente_id': 1}},
            comissao_title='Comissão',
        )
        product = SimpleNamespace(
            id=1,
            img_id=None,
            produto='Produto de teste',
            descricao='Descrição do produto',
            valor_total=Decimal('25.00'),
        )
        associado = SimpleNamespace(
            email='associado@example.com',
            nome_responsavel='Ana Silva',
        )
        schedule = [{
            'number': 1,
            'due_date': date(2027, 1, 15),
            'value': Decimal('25.00'),
        }]

        result = purchase_mail(schedule, product, 1, request, associado)

        self.assertFalse(result)
        email_constructor.return_value.attach_alternative.assert_called_once()
        html_message = email_constructor.return_value.attach_alternative.call_args.args[0]
        self.assertIn('Descrição do produto', html_message)
        email_constructor.return_value.send.assert_called_once_with(fail_silently=False)

    @patch('email_app.manage_email.tbMediaFiles.objects.filter')
    @patch('email_app.manage_email.tbAssociados.objects.filter')
    @patch('email_app.manage_email.EmailMultiAlternatives')
    def test_approval_and_rejection_emails_include_purchase_quantity(
        self,
        email_constructor,
        president_filter,
        media_filter,
    ):
        president_filter.return_value.first.return_value = None
        media_filter.return_value.first.return_value = None
        request = SimpleNamespace(
            session={'user_data': {'comissao_presidente_id': 1}},
            comissao_title='Comissão',
        )
        product = SimpleNamespace(
            id=1,
            img_id=None,
            produto='Produto de teste',
            descricao='Descrição do produto',
            valor_total=Decimal('75.00'),
        )
        associado = SimpleNamespace(
            email='associado@example.com',
            nome_responsavel='Ana Silva',
        )

        html_messages = []
        for status in ('APROVADA', 'REPROVADA'):
            with self.subTest(status=status):
                result = purchase_approved_mail(product, 3, request, associado, status)
                self.assertFalse(result)
                html_messages.append(
                    email_constructor.return_value.attach_alternative.call_args.args[0]
                )

        self.assertEqual(len(html_messages), 2)
        for html_message, status in zip(html_messages, ('APROVADA', 'REPROVADA')):
            self.assertIn(f'<strong>Situação da compra:</strong> {status}', html_message)
            self.assertIn('<strong>Quantidade:</strong> 3', html_message)
            self.assertIn('Descrição do produto', html_message)
        self.assertEqual(email_constructor.return_value.send.call_count, 2)


class RichEmailSendingTests(SimpleTestCase):
    @patch('email_app.manage_email.tbAssociados.objects.filter')
    @patch('email_app.manage_email.EmailMultiAlternatives')
    def test_html_message_is_sent_with_plain_text_fallback(
        self,
        email_constructor,
        president_filter,
    ):
        president_filter.return_value.first.return_value = None
        request = SimpleNamespace(
            session={'user_data': {'comissao_presidente_id': 1}},
        )

        result = send_paraninfo_email(
            request,
            'Aviso',
            'Conteúdo em texto',
            ['associado@example.com'],
            html_message='<p>Conteúdo <strong>formatado</strong></p>',
        )

        self.assertEqual(result, {})
        email_constructor.assert_called_once()
        email_constructor.return_value.attach_alternative.assert_called_once_with(
            '<p>Conteúdo <strong>formatado</strong></p>',
            'text/html',
        )
        email_constructor.return_value.send.assert_called_once_with(fail_silently=False)

    @patch('email_app.manage_email.tbAssociados.objects.filter')
    @patch('email_app.manage_email.send_mail')
    def test_plain_message_still_uses_text_email(self, send_mail, president_filter):
        president_filter.return_value.first.return_value = None
        request = SimpleNamespace(
            session={'user_data': {'comissao_presidente_id': 1}},
        )

        result = send_paraninfo_email(
            request,
            'Aviso',
            'Conteúdo simples',
            ['associado@example.com'],
        )

        self.assertEqual(result, {})
        send_mail.assert_called_once()
        self.assertEqual(send_mail.call_args.kwargs['message'], 'Conteúdo simples')

    @patch('email_app.views.send_paraninfo_email', return_value={})
    @patch('email_app.views.tbEmail.objects.create')
    @patch('email_app.views.save_log', return_value=123)
    @patch('email_app.views.transaction.atomic')
    @patch('email_app.views.tbAssociados.objects.filter')
    def test_email_view_sanitizes_and_sends_rich_content(
        self,
        associates_filter,
        atomic,
        _save_log,
        create_email,
        send_email,
    ):
        from email_app.views import email

        recipient = SimpleNamespace(id=8, email='associado@example.com')

        class RecipientQuery:
            def exclude(self, **_filters):
                return self

            def order_by(self, *_fields):
                return self

            def filter(self, **_filters):
                return [recipient]

        associates_filter.return_value = RecipientQuery()
        atomic.return_value = nullcontext()
        request = RequestFactory().post(reverse('email'), {
            'titulo': 'Aviso formatado',
            'conteudo': '<p>Olá <b>associados</b></p><script>alert(1)</script>',
            'associados': ['8'],
        })
        request.user = SimpleNamespace(is_authenticated=True)
        request.comissao = 1
        request.is_admin = True
        request.is_app_admin = False

        with patch('email_app.views.messages.success'):
            response = email(request)

        self.assertEqual(response.status_code, 302)
        expected_html = '<p>Olá <b>associados</b></p>alert(1)'
        create_email.assert_called_once()
        self.assertEqual(create_email.call_args.kwargs['conteudo'], expected_html)
        send_email.assert_called_once()
        self.assertEqual(
            send_email.call_args.kwargs['message_text'],
            'Olá associados\nalert(1)',
        )
        self.assertEqual(send_email.call_args.kwargs['html_message'], expected_html)


class EmailViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='sender', password='test')
        self.associado = tbAssociados.objects.create(
            uuid='sender-uuid', nome_responsavel='Remetente', email='sender@example.com',
            comissao=1, situacao=ATIVO, cpf='000', telefone='000',
            aluno='Aluno', nome_de_guerra='Guerra', codigo_associado='0001',
        )
        self.user.last_name = self.associado.uuid
        self.user.save()
        group = Group.objects.create(name='presidente')
        self.user.groups.add(group)

        self.recipient = tbAssociados.objects.create(
            uuid='recipient-uuid', nome_responsavel='Destinatário', email='dest@example.com',
            comissao=1, situacao=ATIVO, cpf='111', telefone='111',
            aluno='Aluno', nome_de_guerra='Guerra', codigo_associado='0002',
        )

    def _request(self, path, data=None):
        request = RequestFactory().post(path, data=data or {}) if data is not None else RequestFactory().get(path)
        request.user = self.user
        request.comissao = 1
        request.is_admin = True
        request.is_app_admin = False
        request.resolver_match = type('Resolver', (), {'url_name': 'email'})()
        request.session = {'user_data': {'sessao_id': 7, 'user_id': self.associado.id}}
        return request

    @patch('email_app.views.save_log', return_value=123)
    @patch('email_app.views.send_paraninfo_email', return_value={})
    def test_email_persists_distribution_and_sends(self, send_paraninfo_email, save_log):
        from email_app.views import email

        request = self._request(reverse('email'), {
            'titulo': 'Aviso', 'conteudo': 'Informação', 'associados': [str(self.recipient.id)],
        })
        response = email(request)

        self.assertEqual(response.status_code, 302)
        record = tbEmail.objects.get()
        self.assertEqual(record.titulo, 'Aviso')
        self.assertEqual(record.distribuicao, f'["{self.recipient.id}"]')
        self.assertEqual(record.log_id, 123)
        self.assertEqual(record.conteudo, 'Informação')
        send_paraninfo_email.assert_called_once()
        self.assertEqual(
            send_paraninfo_email.call_args.kwargs['html_message'],
            'Informação',
        )

    @patch('email_app.views.save_log', return_value=123)
    @patch('email_app.views.send_paraninfo_email', return_value={})
    def test_email_sanitizes_rich_content_before_storing_and_sending(
        self,
        send_paraninfo_email,
        _save_log,
    ):
        from email_app.views import email

        request = self._request(reverse('email'), {
            'titulo': 'Aviso formatado',
            'conteudo': '<p>Olá <b>associados</b></p><script>alert(1)</script>',
            'associados': [str(self.recipient.id)],
        })

        response = email(request)

        self.assertEqual(response.status_code, 302)
        record = tbEmail.objects.get(titulo='Aviso formatado')
        self.assertEqual(record.conteudo, '<p>Olá <b>associados</b></p>alert(1)')
        self.assertNotIn('<script>', record.conteudo)
        self.assertEqual(
            send_paraninfo_email.call_args.kwargs['html_message'],
            record.conteudo,
        )

    def test_email_detail_returns_distribution_and_sender(self):
        record = tbEmail.objects.create(
            titulo='Aviso', conteudo='Informação', distribuicao='[' + str(self.recipient.id) + ']', log_id=999,
        )
        request = self._request(reverse('email_detail', args=[record.id]))
        request.is_admin = True

        response = email_detail(request, record.id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['distribuicao'], ['Destinatário'])
        self.assertEqual(response.json()['conteudo_html'], 'Informação')
