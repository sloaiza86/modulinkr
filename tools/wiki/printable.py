"""PDF de la copia aprobada, con navegación interna e imágenes locales."""

from base64 import b64encode
from html import escape

from edition import (
    BOOKS,
    WIKI,
    chapter_link,
    description_parts,
    reference_key,
    LABELS,
    LINK,
    MEDIA,
    dump,
    edition,
    image_path,
    read_file,
    require,
    sha,
)
from markdown_it import MarkdownIt
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

CSS = """
@page {size: A4; margin: 20mm 19mm 22mm}
* {box-sizing:border-box}
body {font:11pt/1.5 "DejaVu Sans",Arial,sans-serif; color:#192734; margin:0; overflow-wrap:anywhere}
header {border-top:5px solid #185a9d; padding-top:9mm}
header b,header span {font-size:11pt; color:#185a9d}
header span {float:right}
h1 {font-size:24pt; line-height:1.16; margin:10mm 0}
h2 {font-size:18pt; line-height:1.23; color:#104771; margin:0 0 7mm}
h3 {font-size:14pt}
table {border-collapse:collapse; width:100%; table-layout:fixed; margin-block:3mm}
th,td {padding:2mm; text-align:left; vertical-align:top; border:1px solid #c5d1dc}
tr,blockquote {break-inside:avoid}
th {background:#edf3f7}
blockquote {margin:3mm 0; border-left:3px solid #965000; background:#fff8e9; padding:1mm 4mm}
blockquote p {margin:1mm 0}
h2,h3,h4 {break-after:avoid}
nav {font-size:10pt; line-height:1.4}
nav a {display:block; padding:1.4mm 0; border-bottom:1px solid #d7dfe7; text-decoration:none}
a {color:#185a9d}
section {break-before:page}
ol,ul {padding-left:6mm}
li {margin:1.6mm 0}
pre,code {font:9.5pt/1.45 monospace; background:#edf3f7}
pre {padding:3mm; white-space:pre-wrap; overflow-wrap:anywhere; break-inside:avoid}
section[data-topic="installation.platform"] > pre:first-of-type code {font-size:8.5pt}
p,li {orphans:3; widows:3}
figure {break-inside:avoid; margin:5mm 0}
img {display:block; width:100%; max-height:154mm; object-fit:contain; border:1px solid #d7dfe7}
figcaption {font-size:9.5pt; margin-top:2mm; color:#405365}
"""


def document(root, version, lang, book, articles):
    parser = MarkdownIt("commonmark", {"html": False}).enable("table").disable(["image", "autolink"])
    title = read_file(root, book + "/" + lang + ".md").decode().splitlines()[0][2:]
    header = f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
    <title>{escape(title)}</title><style>{CSS}</style></head>
    <body><header><span>{escape(LABELS[lang]["name"])}</span>
    <b>ModuLinkr {version}</b><h1>{escape(title)}</h1></header>"""
    contents, chapters = [], []

    def target(match):
        label, href = match.groups()
        key = reference_key(book, lang, href)
        if key and articles[lang, key]["book"] != book:
            return f"[{label}]({WIKI}{chapter_link(articles, lang, key)[:-3]})"
        if key:
            return f"[{label}](#chapter-{articles[lang, key]['number']})"
        return label if href.startswith("/") else match[0]

    def photo(match):
        kind, key, caption = match.groups()
        caption, alt = description_parts(caption)
        name = image_path(book, lang, kind, key)
        mime = "image/png" if kind == "screen" else "image/svg+xml"
        data = b64encode(read_file(root, name)).decode("ascii")
        return f'<figure><img alt="{escape(alt)}" src="data:{mime};base64,{data}"><figcaption>{escape(caption)}</figcaption></figure>'

    for number, key in enumerate(BOOKS[book], 1):
        a = articles[lang, book + "." + key]
        label = escape(a["title"])
        contents.append(f'<a href="#chapter-{number}">{label}</a>')
        chunks = [f'<section id="chapter-{number}" data-topic="{book}.{key}"><h2>{label}</h2>']
        start = 0
        for match in MEDIA.finditer(a["body"]):
            chunks.append(parser.render(LINK.sub(target, a["body"][start : match.start()])))
            chunks.append(photo(match))
            start = match.end()
        chunks.append(parser.render(LINK.sub(target, a["body"][start:])))
        chapters.append("".join(chunks) + "</section>")
    return header + "<nav>" + "".join(contents) + "</nav>" + "".join(chapters) + "</body></html>"


def generate(source, version, output, chromium):
    articles, _, manifest = edition(source, version)
    files = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=str(chromium) if chromium else None)
        context = browser.new_context(java_script_enabled=False, offline=True, service_workers="block")
        context.route("**/*", lambda route: route.abort())
        for lang in LABELS:
            for book in BOOKS:
                name = f"modulinkr-{version}-{lang}-{book}.pdf"
                page = context.new_page()
                page.set_content(document(source, version, lang, book, articles))
                expected = sum(len(articles[lang, book + "." + key]["media"]) for key in BOOKS[book])
                require(
                    page.locator("img").count() == expected
                    and page.locator("img").evaluate_all(
                        "(imgs)=>imgs.every(i=>i.complete && i.naturalWidth>0)"
                    ),
                    "Image failed in " + name,
                )
                require(
                    page.locator("a").evaluate_all("""links=>links.every(a=>{
                   const h=a.getAttribute('href')
                   return h.startsWith('https://') || (h.startsWith('#chapter-') && document.getElementById(h.slice(1)))
                })"""),
                    "Unexpected PDF link",
                )
                footer = f"""<div style="width:100%;padding:0 19mm;color:#405365;font:9pt sans-serif">
                ModuLinkr {version} · {escape(LABELS[lang]["name"])}
                <span style="float:right"><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>"""
                data = page.pdf(
                    path=output / name,
                    prefer_css_page_size=True,
                    print_background=True,
                    display_header_footer=True,
                    header_template="<span></span>",
                    footer_template=footer,
                    tagged=True,
                    outline=True,
                )
                page.close()
                with PdfReader(output / name) as pdf:
                    count = len(pdf.pages)
                    require(count > len(BOOKS[book]) and pdf.metadata.title, "Incomplete PDF: " + name)
                files[name] = {"sha256": sha(data), "bytes": len(data), "pages": count, "images": expected}
        browser.close()
    (output / "manifest.json").write_text(
        dump({"edition": manifest["edition"], "version": version, "files": files}), "utf-8"
    )
    return {
        "pdf": len(files),
        "pages": sum(x["pages"] for x in files.values()),
        "edition": manifest["edition"],
    }
