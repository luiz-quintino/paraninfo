from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.test import RequestFactory
from django.urls import resolve, reverse

from .views import (
    analise_movimentacao_view,
    parse_duplicate_ids,
    view_extrato_comprovante,
)


class ParseDuplicateIdsTests(SimpleTestCase):
    def test_parses_form_pairs(self):
        self.assertEqual(
            parse_duplicate_ids('12:4,13:7'),
            {12: 4, 13: 7},
        )

    def test_empty_value_returns_empty_mapping(self):
        self.assertEqual(parse_duplicate_ids(''), {})

    def test_rejects_malformed_or_executable_input(self):
        values = (
            '12',
            '12:4,',
            "1:__import__('os').system('whoami')",
            '0:4',
            '12:4,12:5',
        )
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_duplicate_ids(value)


class FinancialAccessTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_non_finance_user_cannot_post_to_analysis(self):
        request = self.factory.post('/transaction/analise-movimentacao', {'confirm_reject': '1'})
        request.user = SimpleNamespace(is_authenticated=True)

        with (
            patch('transaction.views.is_app_admin', return_value=False),
            patch('transaction.views.user_role', return_value='associado'),
        ):
            response = analise_movimentacao_view(request)

        self.assertEqual(response.status_code, 403)

    def test_non_finance_user_cannot_download_comprovante(self):
        request = self.factory.get('/transaction/comprovantes/12/')
        request.user = SimpleNamespace(is_authenticated=True)

        with (
            patch('transaction.views.is_app_admin', return_value=False),
            patch('transaction.views.user_role', return_value='associado'),
        ):
            response = view_extrato_comprovante(request, 12)

        self.assertEqual(response.status_code, 403)

    def test_private_media_paths_are_not_served_by_debug_media_route(self):
        for path in (
            '/media/12/comprovantes/receipt.pdf',
            '/media/12/documentos/identity.pdf',
        ):
            with self.subTest(path=path):
                match = resolve(path)
                self.assertEqual(match.func.__name__, 'private_media_not_found')

    def test_comprovante_url_uses_authorized_view(self):
        self.assertEqual(
            reverse('view_extrato_comprovante', kwargs={'extrato_id': 12}),
            '/transaction/comprovantes/12/',
        )
