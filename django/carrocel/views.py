import logging
import uuid
import warnings
from pathlib import Path, PurePosixPath

from PIL import Image, UnidentifiedImageError
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import DatabaseError, transaction
from django.db.models import Case, F, IntegerField, Value, When
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from config.menus import MENU_VOLTAR
from utils import log_exception_and_save, user_display_name, user_role
from .forms import CarrocelForm
from .models import tbCarrocel, tbCarrocelLike, tbComentario, tbImg
from .rich_text import sanitize_rich_text
from .services import has_visible_carousels, visible_carousels
from enquetes.services import popup_enquetes
from upload_limits import image_size_error


logger = logging.getLogger(__name__)
IMAGE_FORMATS = {
    '.jpg': 'JPEG',
    '.jpeg': 'JPEG',
    '.png': 'PNG',
    '.webp': 'WEBP',
}
MAX_CAROUSEL_IMAGES = 10


def _require_carousel_staff(request):
    if not request.user.is_authenticated or not getattr(request, 'is_admin', False):
        raise PermissionDenied
    if not getattr(request, 'comissao', None):
        raise PermissionDenied


def _carousel_for_editor(request, carrocel_id):
    _require_carousel_staff(request)
    return get_object_or_404(
        tbCarrocel,
        id=carrocel_id,
        comissao_id=request.comissao,
    )


def _comment_name(comment):
    return ' '.join((comment.associado.nome_responsavel or '').split()[:2])


@login_required
def carrocel_home(request):
    if not has_visible_carousels(request):
        return redirect('home')

    apelido = user_display_name(request.user)
    funcao = user_role(request)
    request.session['apelido'] = apelido
    request.session['funcao'] = funcao

    carousels = visible_carousels(request).prefetch_related(
        'imagens',
        'comentarios__associado',
    )
    carousel_records = []
    for carousel in carousels:
        images = list(carousel.imagens.all())
        if images:
            carousel_records.append((carousel, images))

    carousel_ids = [carousel.id for carousel, _images in carousel_records]
    liked_ids = set(
        tbCarrocelLike.objects.filter(
            associado_id=request.user_id,
            carrocel_id__in=carousel_ids,
        ).values_list('carrocel_id', flat=True)
    )

    carousel_items = []
    for carousel, images in carousel_records:
        comments = sorted(
            carousel.comentarios.all(),
            key=lambda comment: (comment.data, comment.id),
            reverse=True,
        )
        carousel_items.append({
            'id': carousel.id,
            'titulo': carousel.titulo,
            'texto_html': sanitize_rich_text(carousel.texto),
            'images': [
                {
                    'url': reverse('carrocel:image', kwargs={'image_id': image.id}),
                    'alt': carousel.titulo,
                }
                for image in images
            ],
            'likes': carousel.likes,
            'liked': carousel.id in liked_ids,
            'like_url': reverse('carrocel:like', kwargs={'carrocel_id': carousel.id}),
            'comment_url': reverse('carrocel:comment', kwargs={'carrocel_id': carousel.id}),
            'comments': [
                {
                    'data': timezone.localtime(comment.data).strftime('%d/%m/%Y %H:%M'),
                    'name': _comment_name(comment),
                    'text': comment.comentario,
                }
                for comment in comments
            ],
        })
    if not carousel_items:
        return redirect('home')

    return render(request, 'carrocel/home.html', {
        'menu_options': [MENU_VOLTAR],
        'carousel_items': carousel_items,
        'apelido': apelido,
        'funcao': funcao,
        'comissao_title': getattr(request, 'comissao_title', ''),
        'poll_popup_queue': popup_enquetes(request),
        'show_enquete_messages': True,
    })


@never_cache
@login_required
def carrocel_image(request, image_id):
    image = get_object_or_404(
        tbImg.objects.select_related('carrocel'),
        id=image_id,
    )
    carousel = image.carrocel
    is_editor = (
        getattr(request, 'is_admin', False)
        and getattr(request, 'comissao', None) == carousel.comissao_id
    )
    if not is_editor and not visible_carousels(request).filter(id=carousel.id).exists():
        raise Http404('Imagem não encontrada.')

    stored_path = image.arquivo or ''
    path = PurePosixPath(stored_path)
    extension = path.suffix.lower()
    valid_path = (
        not path.is_absolute()
        and '..' not in path.parts
        and '\\' not in stored_path
        and len(path.parts) == 3
        and path.parts[0] == str(carousel.comissao_id)
        and path.parts[1] == 'img'
        and path.name.startswith('carrocel_')
        and extension in IMAGE_FORMATS
    )
    if not valid_path or not default_storage.exists(stored_path):
        raise Http404('Imagem não encontrada.')

    content_types = {
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.png': 'image/png',
        '.webp': 'image/webp',
    }
    return FileResponse(
        default_storage.open(stored_path, 'rb'),
        content_type=content_types[extension],
        filename=path.name,
        as_attachment=False,
    )


@login_required
@require_POST
def toggle_like(request, carrocel_id):
    if not getattr(request, 'user_id', None):
        raise PermissionDenied

    with transaction.atomic():
        carousel = get_object_or_404(
            visible_carousels(request).select_for_update(),
            id=carrocel_id,
        )
        like = tbCarrocelLike.objects.filter(
            carrocel=carousel,
            associado_id=request.user_id,
        ).first()
        if like:
            like.delete()
            tbCarrocel.objects.filter(id=carousel.id).update(
                likes=Case(
                    When(likes__gt=0, then=F('likes') - 1),
                    default=Value(0),
                    output_field=IntegerField(),
                )
            )
            liked = False
        else:
            tbCarrocelLike.objects.create(
                carrocel=carousel,
                associado_id=request.user_id,
            )
            tbCarrocel.objects.filter(id=carousel.id).update(likes=F('likes') + 1)
            liked = True

        likes = tbCarrocel.objects.values_list('likes', flat=True).get(id=carousel.id)

    return JsonResponse({'liked': liked, 'likes': likes})


@login_required
@require_POST
def add_comment(request, carrocel_id):
    if not getattr(request, 'user_id', None):
        raise PermissionDenied
    carousel = get_object_or_404(visible_carousels(request), id=carrocel_id)
    text = request.POST.get('comentario', '').strip()
    if not text:
        return JsonResponse({'error': 'Escreva um comentário.'}, status=400)
    if len(text) > 255:
        return JsonResponse({'error': 'O comentário deve ter no máximo 255 caracteres.'}, status=400)

    comment = tbComentario.objects.create(
        carrocel=carousel,
        data=timezone.now(),
        associado_id=request.user_id,
        comentario=text,
    )
    return JsonResponse({
        'data': timezone.localtime(comment.data).strftime('%d/%m/%Y %H:%M'),
        'name': _comment_name(comment),
        'text': comment.comentario,
    }, status=201)


def _validate_image(uploaded_file):
    extension = Path(uploaded_file.name).suffix.lower()
    expected_format = IMAGE_FORMATS.get(extension)
    if not expected_format:
        raise ValueError('Use imagens JPG, PNG ou WEBP.')
    size_error = image_size_error(uploaded_file)
    if size_error:
        raise ValueError(size_error)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            image = Image.open(uploaded_file)
            actual_format = image.format
            image.verify()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning,
            UnidentifiedImageError, OSError, ValueError) as error:
        raise ValueError(f'A imagem "{uploaded_file.name}" está inválida.') from error
    finally:
        uploaded_file.seek(0)

    if actual_format != expected_format:
        raise ValueError(f'A extensão de "{uploaded_file.name}" não corresponde ao formato da imagem.')


def _parse_keep_image_ids(values, current_images):
    try:
        keep_ids = [int(value) for value in values]
    except ValueError as error:
        raise ValueError('Lista de imagens inválida.') from error
    allowed_ids = {image.id for image in current_images}
    if len(set(keep_ids)) != len(keep_ids) or not set(keep_ids).issubset(allowed_ids):
        raise ValueError('Uma ou mais imagens não pertencem a este carrocel.')
    return set(keep_ids)


def _render_editor(request, form, carousel, existing_images):
    menu_options = [
        MENU_VOLTAR,
        # {'name': 'Carroceis', 'url': reverse('carrocel:list'), 'color': "#fab5bc"},
    ]
    return render(request, 'carrocel/editor.html', {
        'form': form,
        'carousel': carousel,
        'text_html': sanitize_rich_text(form['texto'].value() or ''),
        'existing_images': [
            {
                'id': image.id,
                'url': reverse('carrocel:image', kwargs={'image_id': image.id}),
            }
            for image in existing_images
        ],
        'menu_options': menu_options,
    })


@login_required
def carousel_list(request):
    _require_carousel_staff(request)
    carousels = tbCarrocel.objects.filter(
        comissao_id=request.comissao,
    ).annotate(
        is_expired=Case(
            When(validade__lt=timezone.now(), then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        ),
    ).order_by('is_expired', '-data', '-id')
    return render(request, 'carrocel/list.html', {
        'carousels': carousels,
        'menu_options': [
            MENU_VOLTAR,
            {'name': 'Incluir carrocel', 'url': '/carrocel/gerenciar/incluir/', 'color': "#fab5bc"},
        ],
    })


@login_required
def carousel_edit(request, carrocel_id=None):
    _require_carousel_staff(request)
    carousel = None
    if carrocel_id is not None:
        carousel = _carousel_for_editor(request, carrocel_id)
    current_images = list(carousel.imagens.order_by('id')) if carousel else []

    initial = {}
    if carousel:
        initial = {
            'titulo': carousel.titulo,
            'texto': sanitize_rich_text(carousel.texto),
            'inicio': timezone.localtime(carousel.inicio),
            'validade': timezone.localtime(carousel.validade),
            'privado': carousel.privado,
        }
    form = CarrocelForm(request.POST or None, initial=initial)
    if request.method != 'POST':
        return _render_editor(request, form, carousel, current_images)

    if not form.is_valid():
        return _render_editor(request, form, carousel, current_images)

    uploads = request.FILES.getlist('images')
    try:
        keep_ids = _parse_keep_image_ids(
            request.POST.getlist('keep_image_ids'),
            current_images,
        )
        if len(keep_ids) + len(uploads) > MAX_CAROUSEL_IMAGES:
            raise ValueError('Cada carrocel pode conter no máximo 10 imagens.')
        for uploaded_file in uploads:
            _validate_image(uploaded_file)
        if not keep_ids and not uploads:
            raise ValueError('Adicione pelo menos uma imagem ao carrocel.')
    except ValueError as error:
        form.add_error(None, str(error))
        return _render_editor(request, form, carousel, current_images)

    if carousel is None:
        carousel = tbCarrocel(comissao_id=request.comissao)
    carousel.data = timezone.localdate()
    carousel.titulo = form.cleaned_data['titulo']
    carousel.texto = form.cleaned_data['texto']
    carousel.inicio = form.cleaned_data['inicio']
    carousel.validade = form.cleaned_data['validade']
    carousel.privado = form.cleaned_data['privado']

    removed_images = [image for image in current_images if image.id not in keep_ids]
    saved_paths = []
    try:
        with transaction.atomic():
            carousel.save()
            for uploaded_file in uploads:
                extension = Path(uploaded_file.name).suffix.lower()
                relative_path = (
                    f'{request.comissao}/img/'
                    f'carrocel_{uuid.uuid4().hex}{extension}'
                )
                stored_path = default_storage.save(relative_path, uploaded_file)
                saved_paths.append(stored_path)
                tbImg.objects.create(carrocel=carousel, arquivo=stored_path)
            if removed_images:
                tbImg.objects.filter(
                    id__in=[image.id for image in removed_images],
                    carrocel=carousel,
                ).delete()
    except (DatabaseError, OSError) as error:
        error_log_ids = []
        for stored_path in saved_paths:
            try:
                default_storage.delete(stored_path)
            except OSError as cleanup_error:
                error_log_ids.extend(log_exception_and_save(
                    request,
                    cleanup_error,
                    logger,
                    f'Não foi possível remover upload incompleto: {stored_path}',
                ))
        error_log_ids.extend(log_exception_and_save(
            request,
            error,
            logger,
            'Falha ao salvar carrocel.',
        ))
        reference = (
            f' Informe ao administrador o ID do log: {", ".join(map(str, error_log_ids))}.'
            if error_log_ids
            else ' Procure o administrador para verificar o erro.'
        )
        messages.error(
            request,
            f'Não foi possível salvar o carrocel e suas imagens.{reference}',
        )
        return _render_editor(request, form, carousel, current_images)

    cleanup_failed = False
    cleanup_error_log_ids = []
    for image in removed_images:
        try:
            default_storage.delete(image.arquivo)
        except OSError as error:
            cleanup_failed = True
            cleanup_error_log_ids.extend(log_exception_and_save(
                request,
                error,
                logger,
                f'Não foi possível remover a imagem {image.arquivo}.',
            ))
    if cleanup_failed:
        reference = (
            f' Informe ao administrador o ID do log: '
            f'{", ".join(map(str, cleanup_error_log_ids))}.'
            if cleanup_error_log_ids
            else ' Procure o administrador para verificar o erro.'
        )
        messages.warning(
            request,
            f'O carrocel foi salvo, mas uma imagem removida não pôde ser apagada do disco.'
            f'{reference}',
        )

    messages.success(request, 'Carrocel salvo com sucesso.')
    return redirect('carrocel:list')
