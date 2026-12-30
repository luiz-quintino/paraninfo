from datetime import timedelta
from types import SimpleNamespace

from django.test import SimpleTestCase
from django.utils import timezone

from .forms import EnqueteForm
from .services import (
    is_visible_to_user,
    majority_threshold,
    results_are_available,
    voting_is_open,
)


class EnqueteRulesTests(SimpleTestCase):
    def setUp(self):
        now = timezone.now()
        self.request = SimpleNamespace(
            user=SimpleNamespace(is_authenticated=True),
            comissao=7,
            is_admin=False,
        )
        self.enquete = SimpleNamespace(
            comissao_id=7,
            votacao_aberta=True,
            encerrada_por_maioria=False,
            somente_staff=False,
            inicio=now - timedelta(minutes=1),
            fim=now + timedelta(minutes=1),
        )

    def test_visibility_respects_commission_and_enabled_flag(self):
        self.assertTrue(is_visible_to_user(self.enquete, self.request))

        self.enquete.comissao_id = 8
        self.assertFalse(is_visible_to_user(self.enquete, self.request))

        self.enquete.comissao_id = 7
        self.enquete.votacao_aberta = False
        self.assertFalse(is_visible_to_user(self.enquete, self.request))

    def test_staff_can_view_disabled_poll_only_in_their_commission(self):
        self.request.is_admin = True
        self.enquete.votacao_aberta = False
        self.assertTrue(is_visible_to_user(self.enquete, self.request))

        self.enquete.comissao_id = 8
        self.assertFalse(is_visible_to_user(self.enquete, self.request))

    def test_future_poll_is_not_visible_to_non_staff(self):
        self.enquete.inicio = timezone.now() + timedelta(minutes=1)
        self.assertFalse(is_visible_to_user(self.enquete, self.request))

    def test_majority_closed_poll_is_visible_before_deadline(self):
        self.enquete.encerrada_por_maioria = True
        self.assertFalse(voting_is_open(self.enquete))
        self.assertTrue(results_are_available(self.enquete))
        self.assertTrue(is_visible_to_user(self.enquete, self.request))

    def test_voting_closes_at_end_and_results_become_available(self):
        self.enquete.fim = timezone.now()
        self.assertFalse(voting_is_open(self.enquete))
        self.assertTrue(results_are_available(self.enquete))

    def test_majority_thresholds_include_the_required_extra_vote(self):
        self.assertEqual(majority_threshold(10, 1), 6)
        self.assertEqual(majority_threshold(10, 2), 7)
        self.assertIsNone(majority_threshold(10, 0))

    def test_form_rejects_duplicate_options_and_invalid_deadline(self):
        start = timezone.localtime(timezone.now() + timedelta(days=1))
        end = start - timedelta(hours=1)
        form = EnqueteForm(data={
            'titulo': 'Assembleia',
            'descricao': 'Escolha uma opção.',
            'opcoes_texto': 'Sim\nsim',
            'tipo_de_votacao': '0',
            'inicio': start.strftime('%Y-%m-%dT%H:%M'),
            'fim': end.strftime('%Y-%m-%dT%H:%M'),
        })

        self.assertFalse(form.is_valid())
        self.assertIn('opcoes_texto', form.errors)
        self.assertIn('fim', form.errors)

    def test_new_form_defaults_to_current_start_and_popup_enabled(self):
        before = timezone.localtime()
        form = EnqueteForm()
        after = timezone.localtime()

        self.assertGreaterEqual(form.initial['inicio'], before)
        self.assertLessEqual(form.initial['inicio'], after)
        self.assertTrue(form['mostrar_popup'].value())

    def test_edit_form_preserves_existing_popup_setting_and_start(self):
        start = timezone.localtime() - timedelta(days=1)
        form = EnqueteForm(initial={
            'inicio': start,
            'mostrar_popup': False,
        })

        self.assertEqual(form.initial['inicio'], start)
        self.assertFalse(form['mostrar_popup'].value())
