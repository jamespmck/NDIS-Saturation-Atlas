"""Render a community brief from supplied text without changing the evidence."""

from html import escape
from urllib.parse import urlsplit


_FOLLOW_UP = ('Agreed action', 'Responsible organisation', 'Review date')

_STYLE = """
* { box-sizing: border-box }
body { margin: 0; background: #FFFFFF; color: #324660; font: 1rem/1.62 'Segoe UI', system-ui, sans-serif }
main { max-width: 78ch; margin: 1.25rem auto; background: white;
       padding: clamp(1rem, 4vw, 2rem); overflow-wrap: anywhere }
header { border-top: .35rem solid #123965; background: #EDF3FA; padding: 1rem }
h1, h2 { font-weight: 600; letter-spacing: -.03em; color: #071A38; line-height: 1.2; margin: 0 }
h1 { font-size: 1.6rem }
h2 { font-size: 1.15rem; margin-top: 1.2rem }
p { margin: .35rem 0 0 }
a { color: #123965; text-decoration: underline }
a:focus-visible { outline: 3px solid #123965; outline-offset: 2px }
footer { margin-top: 1.3rem; border-top: 1px solid #C3CFDD }
.line { display: flex; gap: .6rem; align-items: end; flex-wrap: wrap; margin-top: .7rem }
.line span { flex: 1 1 7rem; min-height: 1.4em; border-bottom: 1px solid #657984 }
@media print {
  @page { size: A4 portrait; margin: 13mm }
  body { background: white; color: black; font-size: 10.5pt; line-height: 1.28 }
  main { max-width: none; padding: 0; margin: 0 }
  header { background: white; border-top: 0; border-bottom: 1pt solid black; padding: 0 0 5pt }
  h1 { font-size: 16pt }
  h2 { font-size: 12pt; margin-top: 8pt }
  p { margin-top: 3pt; orphans: 2; widows: 2 }
  header, h2 { break-after: avoid }
  footer { break-inside: avoid; margin-top: 9pt }
  .line { margin-top: 5pt }
  a { color: black }
}
"""


def _paragraph(text: str) -> str:
    """Link only a complete HTTPS source, leaving prose and unsafe input literal."""
    url = text.strip()
    if url.startswith('https://') and not any(c.isspace() or c in '"<>\\' for c in url):
        try:
            parsed = urlsplit(url)
            if parsed.hostname and parsed.username is None:
                safe = escape(url)
                return f'<p><a href="{safe}">{safe}</a></p>'
        except ValueError:
            pass
    return f'<p>{escape(text)}</p>'


def format_brief(title: str, subtitle: str, sections: list[tuple[str, list[str]]]) -> tuple[str, str]:
    """Return plain text and a self-contained HTML document in the same order."""
    blocks = [f'{title}\n{subtitle}']
    body = [f'<header><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></header>']
    for heading, paragraphs in sections:
        blocks.append('\n'.join([heading, *paragraphs]))
        content = ''.join(_paragraph(paragraph) for paragraph in paragraphs)
        body.append(f'<section><h2>{escape(heading)}</h2>{content}</section>')

    blocks.append('\n\n'.join(f'{label} ____________________________________' for label in _FOLLOW_UP))
    lines = ''.join(f'<p class="line"><strong>{label}</strong><span aria-hidden="true"></span></p>'
                    for label in _FOLLOW_UP)
    body.append(f'<footer>{lines}</footer>')
    document = f"""<!DOCTYPE html>
<html lang="en-AU"><head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{escape(title)}</title>
<style>{_STYLE}</style>
</head><body><main>{''.join(body)}</main></body></html>"""
    return '\n\n'.join(blocks) + '\n', document
