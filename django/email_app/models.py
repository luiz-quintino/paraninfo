from django.db import models


class tbEmail(models.Model):
    id = models.AutoField(
        auto_created=True,
        primary_key=True,
        serialize=False,
        verbose_name='ID',
    )
    data = models.DateTimeField(auto_now_add=True)
    titulo = models.CharField(max_length=255)
    conteudo = models.TextField()
    distribuicao = models.CharField(max_length=255)
    log_id = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = 'tbemail'
        ordering = ['-data']
