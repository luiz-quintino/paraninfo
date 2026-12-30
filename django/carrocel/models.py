from django.db import models

from paraninfo_admin.models import tbComissao
from users.models import tbAssociados


class tbCarrocel(models.Model):
    id = models.AutoField(primary_key=True)
    data = models.DateField()
    titulo = models.CharField(max_length=45)
    texto = models.TextField()
    likes = models.PositiveIntegerField(default=0)
    inicio = models.DateTimeField()
    validade = models.DateTimeField()
    privado = models.BooleanField(default=False)
    comissao = models.ForeignKey(
        tbComissao,
        on_delete=models.DO_NOTHING,
        db_column='comissao_id',
        related_name='carroceis',
    )

    class Meta:
        db_table = 'tbcarrocel'
        managed = False


class tbImg(models.Model):
    id = models.AutoField(primary_key=True)
    carrocel = models.ForeignKey(
        tbCarrocel,
        on_delete=models.CASCADE,
        db_column='carrocel_id',
        related_name='imagens',
    )
    arquivo = models.CharField(max_length=100)

    class Meta:
        db_table = 'tbimg'
        managed = False


class tbComentario(models.Model):
    id = models.AutoField(primary_key=True)
    carrocel = models.ForeignKey(
        tbCarrocel,
        on_delete=models.CASCADE,
        db_column='carrocel_id',
        related_name='comentarios',
    )
    data = models.DateTimeField()
    associado = models.ForeignKey(
        tbAssociados,
        on_delete=models.CASCADE,
        db_column='associado',
        related_name='comentarios_carrocel',
    )
    comentario = models.CharField(max_length=255)

    class Meta:
        db_table = 'tbcomentario'
        managed = False


class tbCarrocelLike(models.Model):
    id = models.AutoField(primary_key=True)
    carrocel = models.ForeignKey(
        tbCarrocel,
        on_delete=models.CASCADE,
        db_column='carrocel_id',
        related_name='likes_individuais',
    )
    associado = models.ForeignKey(
        tbAssociados,
        on_delete=models.CASCADE,
        db_column='associado',
        related_name='likes_carrocel',
    )

    class Meta:
        db_table = 'tbcarrocel_like'
        managed = False
        constraints = [
            models.UniqueConstraint(
                fields=('carrocel', 'associado'),
                name='uq_carrocel_like_associado',
            ),
        ]
