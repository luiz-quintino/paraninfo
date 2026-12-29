from pathlib import Path, PurePosixPath

from django.conf import settings
from django.urls import reverse

from products.models import tbMediaFiles


def get_comprovante_details(extrato):
	if not extrato.comprovante:
		return {'name': '', 'url': ''}

	media = tbMediaFiles.objects.filter(id=extrato.comprovante).first()
	if not media:
		return {'name': '', 'url': ''}

	original_name = (media.original_file_name or '').replace('\\', '/')
	return {
		'name': PurePosixPath(original_name).stem,
		'url': reverse('view_extrato_comprovante', kwargs={'extrato_id': extrato.id}),
	}


def get_media_file_path(media):
	"""Return a media path only when it stays inside MEDIA_ROOT."""
	folder = (media.folder or '').replace('\\', '/').strip('/')
	if folder.startswith('media/'):
		folder = folder[len('media/'):]

	media_root = Path(settings.MEDIA_ROOT).resolve()
	file_name = PurePosixPath((media.new_file_name or '').replace('\\', '/'))
	if not file_name.name or file_name.name != str(file_name):
		return None

	file_path = (media_root / folder / file_name.name).resolve()
	try:
		file_path.relative_to(media_root)
	except ValueError:
		return None
	return file_path