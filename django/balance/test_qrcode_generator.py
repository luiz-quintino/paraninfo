from django.test import SimpleTestCase

from qrcode_generator import gerar_payload_pix


class PixPayloadTests(SimpleTestCase):
    def test_formatted_cnpj_pix_key_is_encoded_as_digits_only(self):
        payload = gerar_payload_pix(
            pix_key='50.945.607/0001-12',
            merchant_name='Comissao de Formatura',
            merchant_city='Belo Horizonte',
            amount=200,
        )

        self.assertIn('011450945607000112', payload)
        self.assertNotIn('011850.945.607/0001-12', payload)
