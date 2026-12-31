document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-rich-text-editor]').forEach((editor) => {
        const container = editor.closest('[data-rich-text-container]');
        const form = editor.closest('form');
        const toolbar = container?.querySelector('[data-rich-text-toolbar]');
        const fieldName = editor.dataset.richTextInput;
        const input = fieldName ? form?.elements.namedItem(fieldName) : null;

        if (!form || !toolbar || !input || !('value' in input)) return;

        toolbar.querySelectorAll('[data-format]').forEach((button) => {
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

        form.addEventListener('submit', () => {
            input.value = editor.innerHTML;
        });
    });
});
