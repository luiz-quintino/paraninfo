document.addEventListener('DOMContentLoaded', () => {
    const form = document.querySelector('.carousel-editor-form');
    const editor = document.getElementById('carousel-text-editor');
    const textInput = form?.querySelector('[name="texto"]');
    const imageInput = document.getElementById('carousel-image-input');
    const addImagesButton = document.getElementById('add-carousel-images');
    const previews = document.querySelector('[data-carousel-image-previews]');
    const compressionStatus = document.querySelector('[data-image-compression-status]');
    if (!form || !editor || !textInput || !imageInput || !addImagesButton || !previews || !compressionStatus) return;
    addImagesButton.addEventListener('click', () => imageInput.click());

    document.querySelectorAll('[data-format]').forEach((button) => {
        button.addEventListener('mousedown', (event) => event.preventDefault());
        button.addEventListener('click', () => {
            editor.focus();
            const command = button.dataset.format;
            if (command === 'link') {
                const selection = window.getSelection();
                if (!selection || selection.isCollapsed) {
                    window.alert('Selecione o texto que será transformado em link.');
                    return;
                }
                const href = window.prompt('Informe o endereço do link (http, https ou mailto):');
                if (href) document.execCommand('createLink', false, href);
                return;
            }
            document.execCommand(command, false);
        });
    });

    let newFiles = [];
    let previewObjectUrls = [];
    let isProcessingImages = false;
    const existingCount = () => previews.querySelectorAll('[data-existing-image]').length;

    const renderNewImages = () => {
        previewObjectUrls.forEach((url) => URL.revokeObjectURL(url));
        previewObjectUrls = [];
        previews.querySelectorAll('[data-new-image]').forEach((node) => node.remove());
        const transfer = new DataTransfer();
        newFiles.forEach((file, index) => {
            transfer.items.add(file);
            const preview = document.createElement('div');
            preview.className = 'carousel-image-preview';
            preview.dataset.newImage = '';
            const image = document.createElement('img');
            image.src = URL.createObjectURL(file);
            previewObjectUrls.push(image.src);
            image.alt = 'Prévia da nova imagem';
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.textContent = 'X';
            remove.setAttribute('aria-label', 'Remover imagem');
            remove.addEventListener('click', () => {
                newFiles.splice(index, 1);
                renderNewImages();
            });
            preview.append(image, remove);
            previews.append(preview);
        });
        imageInput.files = transfer.files;
    };

    imageInput.addEventListener('change', async () => {
        const selectedFiles = [...imageInput.files];
        const combinedFiles = [...newFiles, ...selectedFiles];
        if (existingCount() + combinedFiles.length > 10) {
            window.alert('Cada carrocel pode conter no máximo 10 imagens.');
            renderNewImages();
            return;
        }
        isProcessingImages = true;
        addImagesButton.disabled = true;
        form.querySelector('[type="submit"]').disabled = true;
        compressionStatus.textContent = 'Preparando imagens; arquivos acima de 5 MB serão compactados...';
        try {
            const compressedFiles = await window.uploadFileUtils.prepareFiles(selectedFiles);
            newFiles = [...newFiles, ...compressedFiles];
            renderNewImages();
        } catch (error) {
            window.alert(error.message || 'Não foi possível preparar as imagens selecionadas.');
            renderNewImages();
        } finally {
            isProcessingImages = false;
            addImagesButton.disabled = false;
            form.querySelector('[type="submit"]').disabled = false;
            compressionStatus.textContent = '';
        }
    });

    previews.querySelectorAll('[data-remove-existing-image]').forEach((button) => {
        button.addEventListener('click', () => {
            button.closest('[data-existing-image]')?.remove();
        });
    });

    form.addEventListener('submit', (event) => {
        if (isProcessingImages) {
            event.preventDefault();
            return;
        }
        textInput.value = editor.innerHTML;
    });
});
