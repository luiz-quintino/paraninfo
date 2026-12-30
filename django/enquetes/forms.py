from django import forms
from django.utils import timezone


VOTING_TYPE_CHOICES = (
    (0, 'Até o fim do prazo'),
    (1, 'Maioria simples (50% + 1)'),
    (2, 'Maioria de 2/3 + 1'),
)


class EnqueteForm(forms.Form):
    titulo = forms.CharField(max_length=45, label='Título')
    descricao = forms.CharField(
        max_length=255,
        label='Descrição',
        widget=forms.Textarea(attrs={'rows': 3}),
    )
    opcoes_texto = forms.CharField(
        label='Opções (uma por linha)',
        widget=forms.Textarea(attrs={'rows': 5}),
        help_text='Informe ao menos duas opções, uma em cada linha.',
    )
    multiplas_respostas = forms.BooleanField(
        required=False,
        label='Permitir selecionar mais de uma opção',
    )
    tipo_de_votacao = forms.TypedChoiceField(
        choices=VOTING_TYPE_CHOICES,
        coerce=int,
        label='Regra de encerramento',
    )
    somente_staff = forms.BooleanField(required=False, label='Somente staff')
    votacao_aberta = forms.BooleanField(required=False, label='Votação habilitada')
    inicio = forms.DateTimeField(
        input_formats=['%Y-%m-%dT%H:%M'],
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local'},
        ),
        label='Início',
    )
    fim = forms.DateTimeField(
        input_formats=['%Y-%m-%dT%H:%M'],
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local'},
        ),
        label='Fim do prazo',
    )
    mostrar_popup = forms.BooleanField(
        required=False,
        initial=True,
        label='Exibir popup no login',
    )

    def __init__(self, *args, **kwargs):
        initial = dict(kwargs.get('initial') or {})
        initial.setdefault('inicio', timezone.localtime())
        kwargs['initial'] = initial
        super().__init__(*args, **kwargs)

    def clean_titulo(self):
        return self.cleaned_data['titulo'].strip()

    def clean_descricao(self):
        return self.cleaned_data['descricao'].strip()

    def clean_opcoes_texto(self):
        options = [
            option.strip()
            for option in self.cleaned_data['opcoes_texto'].splitlines()
            if option.strip()
        ]
        if len(options) < 2:
            raise forms.ValidationError('Informe ao menos duas opções.')
        if any(len(option) > 45 for option in options):
            raise forms.ValidationError('Cada opção pode ter no máximo 45 caracteres.')
        if len({option.casefold() for option in options}) != len(options):
            raise forms.ValidationError('As opções não podem se repetir.')
        return options

    def clean(self):
        cleaned_data = super().clean()
        inicio = cleaned_data.get('inicio')
        fim = cleaned_data.get('fim')
        if inicio and fim and fim <= inicio:
            self.add_error('fim', 'O fim deve ser posterior ao início.')
        return cleaned_data
