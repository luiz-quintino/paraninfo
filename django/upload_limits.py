MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_DOCUMENT_SIZE = 100 * 1024 * 1024
IMAGE_SIZE_ERROR = 'A imagem deve ter no máximo 5 MB.'
DOCUMENT_SIZE_ERROR = 'O documento excede o limite de 100 MB e não será enviado.'


def image_size_error(uploaded_file):
    if uploaded_file.size > MAX_IMAGE_SIZE:
        return IMAGE_SIZE_ERROR
    return None


def document_size_error(uploaded_file):
    if uploaded_file.size > MAX_DOCUMENT_SIZE:
        return DOCUMENT_SIZE_ERROR
    return None
