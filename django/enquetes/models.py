from django.db import models

from paraninfo_admin.models import tbComissao
from users.models import tbAssociados


class tbEnquete(models.Model):
    id = models.AutoField(primary_key=True)
    data = models.DateField()
    comissao = models.ForeignKey(
        tbComissao,
        on_delete=models.DO_NOTHING,
        db_column='comissao_id',
        related_name='enquetes',
    )
    titulo = models.CharField(max_length=45)
    descricao = models.CharField(max_length=255)
    multiplas_respostas = models.BooleanField(default=False)
    tipo_de_votacao = models.PositiveSmallIntegerField()
    somente_staff = models.BooleanField(default=False)
    votacao_aberta = models.BooleanField(default=False)
    encerrada_por_maioria = models.BooleanField(default=False)
    inicio = models.DateTimeField()
    fim = models.DateTimeField()
    mostrar_popup = models.BooleanField(default=False, db_column='mostrar_popup')

    class Meta:
        db_table = 'tbenquete'
        managed = False


class tbOpcoes(models.Model):
    id = models.AutoField(primary_key=True)
    enquete = models.ForeignKey(
        tbEnquete,
        on_delete=models.CASCADE,
        db_column='enquete_id',
        related_name='opcoes',
    )
    opcao = models.CharField(max_length=45)
    votos = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'tbopcoes'
        managed = False


class tbVotos(models.Model):
    id = models.AutoField(primary_key=True)
    enquete = models.ForeignKey(
        tbEnquete,
        on_delete=models.CASCADE,
        db_column='enquete_id',
        related_name='votos',
    )
    associado = models.ForeignKey(
        tbAssociados,
        on_delete=models.CASCADE,
        db_column='associado_id',
        related_name='votos_enquetes',
    )
    data = models.DateTimeField()
    em_branco = models.BooleanField(default=False)

    class Meta:
        db_table = 'tbvotos'
        managed = False
        constraints = [
            models.UniqueConstraint(
                fields=('enquete', 'associado'),
                name='uq_tbvotos_enquete_associado',
            ),
        ]
