from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from home.views import home_view
from .forms import CarrocelForm
from .rich_text import sanitize_rich_text
from .views import _parse_keep_image_ids, _validate_image
from utils import user_display_name


class CarrocelSchemaAndUrlTests(SimpleTestCase):
    def test_carousel_routes_reverse(self):
        self.assertEqual(reverse('carrocel:home'), '/carrocel/')
        self.assertEqual(reverse('carrocel:list'), '/carrocel/gerenciar/')
        self.assertEqual(reverse('carrocel:create'), '/carrocel/gerenciar/incluir/')
        self.assertEqual(
            reverse('carrocel:edit', kwargs={'carrocel_id': 7}),
            '/carrocel/gerenciar/7/',
        )


class CarrocelHomeIntegrationTests(SimpleTestCase):
    def test_home_redirects_when_an_authenticated_user_has_visible_carousels(self):
        request = RequestFactory().get('/')
        request.user = SimpleNamespace(
            is_authenticated=True,
            first_name='Ana Silva',
            last_name='user-uuid',
            username='ana',
        )
        request.session = {}

        with patch('home.views.has_visible_carousels', return_value=True):
            with patch('home.views.user_role', return_value='sys_admin'):
                response = home_view(request)

        self.assertRedirects(
            response,
            reverse('carrocel:home'),
            fetch_redirect_response=False,
        )
        self.assertEqual(request.session['apelido'], 'Ana Silva')


class UserDisplayNameTests(SimpleTestCase):
    def test_short_first_name_keeps_second_name(self):
        user = User(first_name='Ana Silva', username='ana')
        self.assertEqual(user_display_name(user), 'Ana Silva')

    def test_missing_first_name_falls_back_to_username(self):
        user = User(first_name='', username='admin@example.com')
        self.assertEqual(user_display_name(user), 'admin@example.com')


class CarrocelRichTextTests(SimpleTestCase):
    def test_initial_datetime_values_render_in_datetime_local_format(self):
        form = CarrocelForm(initial={
            'inicio': datetime(2026, 12, 30, 14, 5),
            'validade': datetime(2026, 12, 30, 15, 10),
        })

        self.assertIn('value="2026-12-30T14:05"', str(form['inicio']))
        self.assertIn('value="2026-12-30T15:10"', str(form['validade']))

    def test_sanitizer_keeps_requested_formatting_and_removes_unsafe_links(self):
        sanitized = sanitize_rich_text(
            '<b>forte</b><i>inclinado</i><u>sublinhado</u>'
            '<a href="javascript:alert(1)">ruim</a>'
            '<a href="https://example.org/path">seguro</a>'
            '<img src=x onerror="alert(1)">'
        )

        self.assertIn('<b>forte</b>', sanitized)
        self.assertIn('<i>inclinado</i>', sanitized)
        self.assertIn('<u>sublinhado</u>', sanitized)
        self.assertIn('ruim', sanitized)
        self.assertNotIn('javascript:', sanitized)
        self.assertIn('href="https://example.org/path"', sanitized)
        self.assertNotIn('<img', sanitized)
        self.assertNotIn('onerror', sanitized)

    def test_sanitizer_preserves_rich_text_line_breaks(self):
        sanitized = sanitize_rich_text(
            '<div>Primeira linha</div><div>Segunda linha<br>continuação</div>'
        )

        self.assertEqual(
            sanitized,
            '<div>Primeira linha</div><div>Segunda linha<br>continuação</div>',
        )

    def test_sanitizer_preserves_plain_text_newlines(self):
        self.assertEqual(
            sanitize_rich_text('Primeira linha\nSegunda linha'),
            'Primeira linha\nSegunda linha',
        )

    def test_editor_form_validates_period_and_sanitizes_text(self):
        form = CarrocelForm({
            'titulo': ' Aviso ',
            'texto': '<p><b>Conteúdo seguro</b></p><script>alert(1)</script>',
            'inicio': '2026-12-30T10:00',
            'validade': '2026-12-30T11:00',
        })

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['titulo'], 'Aviso')
        self.assertNotIn('<script>', form.cleaned_data['texto'])
        self.assertIn('<b>Conteúdo seguro</b>', form.cleaned_data['texto'])
        self.assertFalse(form.cleaned_data['privado'])

    def test_editor_form_rejects_expiry_before_start(self):
        form = CarrocelForm({
            'titulo': 'Aviso',
            'texto': 'Conteúdo',
            'inicio': '2026-12-30T11:00',
            'validade': '2026-12-30T10:00',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('validade', form.errors)


class CarrocelImageValidationTests(SimpleTestCase):
    def test_image_extension_must_match_actual_image_format(self):
        uploaded = SimpleUploadedFile(
            'imagem.jpg',
            b'\x89PNG\r\n\x1a\n' + b'not-a-complete-image',
            content_type='image/jpeg',
        )

        with self.assertRaises(ValueError):
            _validate_image(uploaded)

    def test_keep_image_ids_must_be_owned_and_unique(self):
        images = [SimpleNamespace(id=1), SimpleNamespace(id=2)]

        self.assertEqual(_parse_keep_image_ids(['1'], images), {1})
        with self.assertRaises(ValueError):
            _parse_keep_image_ids(['3'], images)
        with self.assertRaises(ValueError):
            _parse_keep_image_ids(['1', '1'], images)
