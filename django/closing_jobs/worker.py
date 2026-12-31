import logging
from types import SimpleNamespace

from django.db import close_old_connections, transaction
from django.utils import timezone

from balance.services.balance_calc import month_enclosed
from utils import save_erro_log
from paraninfo_admin.models import tbComissao
from transaction.models import tbExtrato

from .models import BalanceClosingJob


logger = logging.getLogger(__name__)


def _update_job_message(job_id, message, request=None):
    """Persist progress without allowing a status write to interrupt accounting work."""
    try:
        BalanceClosingJob.objects.filter(
            id=job_id,
            status=BalanceClosingJob.RUNNING,
        ).update(message=str(message)[:4000])
    except Exception as error:
        logger.exception('Não foi possível atualizar a mensagem do fechamento #%s.', job_id)
        if request is not None:
            try:
                save_erro_log(request, {'update_job_message': error})
            except Exception:
                logger.exception('Não foi possível registrar o erro de progresso do fechamento.')


def claim_next_job():
    """Atomically claim the oldest pending job. Run a single worker initially."""
    with transaction.atomic():
        job = (
            BalanceClosingJob.objects.select_for_update()
            .filter(status=BalanceClosingJob.PENDING)
            .order_by('created_at', 'id')
            .first()
        )
        if job is None:
            return None

        job.status = BalanceClosingJob.RUNNING
        job.started_at = timezone.now()
        job.message = 'Fechamento iniciado.'
        job.save(update_fields=['status', 'started_at', 'message'])
        return job.id


def process_job(job_id):
    close_old_connections()
    job = BalanceClosingJob.objects.get(id=job_id, status=BalanceClosingJob.RUNNING)
    current_phase = 'iniciando o processamento'
    error_log_ids = []
    execution_context = SimpleNamespace(
        user_id=job.requested_by_user_id,
        session={'user_data': {'sessao_id': job.session_id}},
        resolver_match=SimpleNamespace(url_name='fechar_balanco'),
    )

    def report_progress(message):
        nonlocal current_phase
        current_phase = message
        _update_job_message(job_id, message, execution_context)

    try:
        report_progress('Validando comissão e período do fechamento...')
        comissao_db = tbComissao.objects.get(id=job.comissao_id)
        if (comissao_db.ano, comissao_db.mes, comissao_db.sequence) != (
            job.year, job.month, job.sequence
        ):
            raise RuntimeError(
                'A comissão mudou desde a solicitação. O fechamento não foi executado; '
                'revise o estado antes de tentar novamente.'
            )

        comissao = {
            'sequence': job.sequence,
            'title': comissao_db.nome_comissao,
            'inscricao': comissao_db.inscricao,
            'cnpj': comissao_db.cnpj,
            'comissao_id': job.comissao_id,
            'year': job.year,
            'month': job.month,
        }
        extratos = tbExtrato.objects.filter(
            comissao_id=job.comissao_id,
            data__year=job.year,
            data__month=job.month,
            status=2,
        ).select_related('transacao').order_by('id')
        if not extratos.exists():
            raise RuntimeError('Não há movimentações com status 2 para fechar neste período.')
        report_progress(
            f'Período validado. Preparando fechamento de {extratos.count()} movimentações...'
        )

        errors, error_log_ids = month_enclosed(
            execution_context,
            comissao,
            extratos,
            progress_callback=report_progress,
        )

        report_progress('Conferindo atualização da sequência do fechamento...')
        comissao_db.refresh_from_db()
        if comissao_db.sequence != job.sequence + 1:
            failed_stages = ', '.join((errors or {}).keys())
            raise RuntimeError(
                failed_stages
                or 'O fechamento terminou sem avançar a sequência da comissão.'
            )

        if errors:
            job.status = BalanceClosingJob.COMPLETED_WITH_WARNINGS
            failed_stages = ', '.join(errors.keys())
            log_reference = (
                f'Procure o administrador e informe o ID do log: '
                f'{", ".join(map(str, error_log_ids))}.'
                if error_log_ids
                else f'Procure o administrador e informe o ID da tarefa: {job.id}.'
            )
            warning = (
                f'O fechamento avançou, mas houve avisos nas etapas: {failed_stages}.'
                if failed_stages
                else 'O fechamento avançou, mas houve avisos.'
            )
            job.message = f'{warning} {log_reference}'
        else:
            job.status = BalanceClosingJob.SUCCEEDED
            job.message = 'Fechamento concluído com sucesso.'
    except Exception as error:
        logger.exception('Falha no fechamento #%s durante %s.', job_id, current_phase)
        if not error_log_ids:
            try:
                error_log_ids = save_erro_log(
                    execution_context,
                    {current_phase: error},
                )
            except Exception:
                logger.exception('Não foi possível registrar o erro do fechamento no banco.')
        log_reference = (
            f'Procure o administrador e informe o ID do log: '
            f'{", ".join(map(str, error_log_ids))}.'
            if error_log_ids
            else f'Procure o administrador e informe o ID da tarefa: {job.id}.'
        )
        job.status = BalanceClosingJob.FAILED
        job.message = (
            f'Falha durante {current_phase}. '
            f'{log_reference}'
        )[:4000]
    finally:
        job.finished_at = timezone.now()
        try:
            job.save(update_fields=['status', 'message', 'finished_at'])
        except Exception as error:
            logger.exception('Não foi possível salvar o resultado do fechamento #%s.', job_id)
            try:
                save_erro_log(execution_context, {'save_closing_job': error})
            except Exception:
                logger.exception('Não foi possível registrar a falha ao salvar a tarefa.')
        close_old_connections()
