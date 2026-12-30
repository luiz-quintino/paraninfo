from django import forms
from django.utils.html import strip_tags
from html import unescape

from .rich_text import sanitize_rich_text


class CarrocelForm(forms.Form):
    titulo = forms.CharField(max_length=45, label='Título')
    texto = forms.CharField(widget=forms.HiddenInput())
    inicio = forms.DateTimeField(
        input_formats=['%Y-%m-%dT%H:%M'],
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local'},
        ),
        label='Início',
    )
    validade = forms.DateTimeField(
        input_formats=['%Y-%m-%dT%H:%M'],
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local'},
        ),
        label='Validade',
    )
    privado = forms.BooleanField(required=False, label='Privado')

    def clean_titulo(self):
        return self.cleaned_data['titulo'].strip()

    def clean_texto(self):
        safe_text = sanitize_rich_text(self.cleaned_data['texto'])
        if not strip_tags(unescape(safe_text)).strip():
            raise forms.ValidationError('Informe o texto do carrocel.')
        return safe_text

    def clean(self):
        cleaned_data = super().clean()
        inicio = cleaned_data.get('inicio')
        validade = cleaned_data.get('validade')
        if inicio and validade and validade <= inicio:
            self.add_error('validade', 'A validade deve ser posterior ao início.')
        return cleaned_data
