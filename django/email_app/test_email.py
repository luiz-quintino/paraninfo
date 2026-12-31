from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from email_app.manage_email import purchase_approved_mail, purchase_mail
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
    @patch('email_app.views.send_mail')
    def test_email_persists_distribution_and_sends(self, send_mail, save_log):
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
        send_mail.assert_called_once()

    def test_email_detail_returns_distribution_and_sender(self):
        record = tbEmail.objects.create(
            titulo='Aviso', conteudo='Informação', distribuicao='[' + str(self.recipient.id) + ']', log_id=999,
        )
        request = self._request(reverse('email_detail', args=[record.id]))
        request.is_admin = True

        response = email_detail(request, record.id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['distribuicao'], ['Destinatário'])
