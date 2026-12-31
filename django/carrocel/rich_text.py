from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit


ALLOWED_TAGS = {'b', 'strong', 'i', 'em', 'u', 'a', 'p', 'div', 'br'}


def _safe_href(value):
    href = (value or '').strip()
    scheme = urlsplit(href).scheme.lower()
    if scheme not in {'', 'http', 'https', 'mailto'} or href.startswith('//'):
        return None
    return href


class _RichTextSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output = []
        self.open_tags = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED_TAGS:
            return
        if tag == 'br':
            self.output.append('<br>')
            return
        if tag == 'a':
            href = _safe_href(dict(attrs).get('href'))
            if href is None:
                self.open_tags.append('')
                return
            self.output.append(
                f'<a href="{escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">'
            )
        else:
            self.output.append(f'<{tag}>')
        self.open_tags.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ALLOWED_TAGS and tag != 'br':
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag not in self.open_tags:
            return
        while self.open_tags:
            open_tag = self.open_tags.pop()
            if open_tag:
                self.output.append(f'</{open_tag}>')
            if open_tag == tag:
                break

    def handle_data(self, data):
        self.output.append(escape(data))

    def finish(self):
        while self.open_tags:
            open_tag = self.open_tags.pop()
            if open_tag:
                self.output.append(f'</{open_tag}>')
        return ''.join(self.output)


def sanitize_rich_text(value):
    parser = _RichTextSanitizer()
    parser.feed(value or '')
    parser.close()
    return parser.finish()
