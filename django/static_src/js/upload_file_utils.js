(() => {
    const MAX_IMAGE_SIZE = 5 * 1024 * 1024;
    const MAX_DOCUMENT_SIZE = 100 * 1024 * 1024;
    const IMAGE_EXTENSIONS = new Set(['jpg', 'jpeg', 'png', 'gif', 'webp']);

    const getExtension = (file) => file.name.split('.').pop().toLowerCase();
    const isImage = (file) => file.type.startsWith('image/') || IMAGE_EXTENSIONS.has(getExtension(file));

    const canvasToBlob = (canvas, type, quality) => new Promise((resolve, reject) => {
        canvas.toBlob((blob) => {
            if (!blob || blob.type !== type) {
                reject(new Error('O navegador não conseguiu compactar esta imagem.'));
                return;
            }
            resolve(blob);
        }, type, quality);
    });

    const compressImage = async (file) => {
        const extension = getExtension(file);
        const type = ['jpg', 'jpeg'].includes(extension) ? 'image/jpeg' : 'image/webp';
        const outputExtension = type === 'image/jpeg' ? extension : 'webp';
        const outputName = `${file.name.replace(/\.[^.]+$/, '')}.${outputExtension}`;
        const sourceUrl = URL.createObjectURL(file);
        const image = new Image();

        try {
            image.src = sourceUrl;
            await image.decode();
            let width = image.naturalWidth;
            let height = image.naturalHeight;
            if (!width || !height) throw new Error('A imagem selecionada não é válida.');

            const canvas = document.createElement('canvas');
            let quality = 0.9;
            while (true) {
                canvas.width = width;
                canvas.height = height;
                const context = canvas.getContext('2d');
                if (!context) throw new Error('O navegador não conseguiu preparar esta imagem.');
                context.drawImage(image, 0, 0, width, height);
                const blob = await canvasToBlob(canvas, type, quality);
                if (blob.size <= MAX_IMAGE_SIZE) {
                    return new File([blob], outputName, {
                        type,
                        lastModified: file.lastModified,
                    });
                }

                if (quality > 0.5) {
                    quality = Math.max(0.5, quality - 0.1);
                } else if (Math.max(width, height) > 1) {
                    width = Math.max(1, Math.round(width * 0.8));
                    height = Math.max(1, Math.round(height * 0.8));
                    quality = 0.85;
                } else {
                    throw new Error('Não foi possível reduzir a imagem para até 5 MB.');
                }
            }
        } finally {
            URL.revokeObjectURL(sourceUrl);
        }
    };

    const prepareFile = async (file) => {
        if (isImage(file)) {
            return file.size > MAX_IMAGE_SIZE ? compressImage(file) : file;
        }
        if (file.size > MAX_DOCUMENT_SIZE) {
            throw new Error('O documento excede o limite de 100 MB e não será enviado.');
        }
        return file;
    };

    const prepareFiles = async (files) => {
        const preparedFiles = [];
        for (const file of files) {
            preparedFiles.push(await prepareFile(file));
        }
        return preparedFiles;
    };

    const setInputFiles = (input, files) => {
        const transfer = new DataTransfer();
        files.forEach((file) => transfer.items.add(file));
        input.files = transfer.files;
    };

    window.uploadFileUtils = { prepareFile, prepareFiles, setInputFiles };
})();
