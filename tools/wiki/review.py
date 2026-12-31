"""Comparación de una revisión de la Wiki con la última edición incorporada."""

import difflib
import re

from edition import (
    BOOKS,
    FENCE,
    HEADING,
    LABELS,
    MEDIA,
    PRIVATE,
    RELATED,
    chapter_link,
    dump,
    edition,
    inventory,
    page_name,
    read_file,
    render_body,
    require,
    sha,
    wiki_links,
)

# Al editar prosa se conservan los destinos del visor, el formato y el código.
TOKEN = re.compile(r"(\[[^\]\n]+\]\([^)]+\)|\*\*[^*\n]+\*\*|`[^`\n]+`)")
PREFIX = re.compile(r"^\s*(?:(?:\d+[.)]|[-*+])\s+)?")
UNSAFE = re.compile(
    r"[<>\[\]{}\\|*`\x00-\x1f\u202a-\u202e\u2066-\u2069]|"
    r"(?i:\b[a-z][\w+.-]*://|www\.|[\w.-]+@[\w.-]+\.|&(?:#|[a-z]+\x3b)|"
    r"(?:file|javascript|data|mailto|vbscript)\s*:|(?:^|\s)(?:\.\.?/|/|#|~|::))"
)
MAX_DIFF = 256_000


def verify_tree(root, expected, editable):
    actual = inventory(root)
    missing = expected.keys() - actual
    extra = actual - expected.keys()
    if missing or extra:
        # Se evita reproducir nombres arbitrarios de la entrada en los registros.
        example = min(missing) if missing else ""
        raise ValueError(
            f"Unexpected Wiki layout. Missing {len(missing)}, added {len(extra)}. Check renames. {example}"
        )
    changes = {}
    total = 0
    for name in sorted(actual):
        data = read_file(root, name)
        if sha(data) != expected[name]:
            require(name in editable, "Conflict in protected file: " + name)
            total += len(data)
            require(total <= 4_000_000, "Review batch too large")
            changes[name] = data.decode("utf-8")
    return changes


def restore_line(raw, shown, proposed, kind):
    require(proposed.strip() and len(proposed) <= 8192, "Invalid paragraph")
    require(PREFIX.match(shown)[0] == PREFIX.match(proposed)[0], "Step order or indentation changed")
    require(not re.search(r"!\[|^\s*[-=_]{3,}|^\s*\|", proposed), "New markup")
    parts = TOKEN.split(proposed)
    before = TOKEN.split(shown)
    original = TOKEN.split(raw)
    require(
        before[1::2] == parts[1::2] and len(original) == len(parts),
        "Protected link, control or code changed",
    )
    for index in range(0, len(parts), 2):
        text = parts[index]
        if text != before[index]:
            require(
                not UNSAFE.search(text) and not PRIVATE.search(text), "Unsafe notation or sensitive data"
            )
            if kind == "language":
                require(
                    re.findall(r"\d+", text) == re.findall(r"\d+", before[index]),
                    "Numeric changes require procedure review",
                )
    parts[1::2] = original[1::2]
    restored = "".join(parts)
    require(not PRIVATE.search(restored), "Sensitive data")
    return restored


def import_article(articles, lang, article, page, incoming, lines, kind):
    # La introducción se muestra en el primer capítulo. En el libro precede al encabezado.
    body = wiki_links(render_body(articles, lang, article))
    prefix, found, suffix = page.partition("\n\n" + body + "\n\n")
    require(found, "Missing chapter")
    prefix += "\n\n"
    suffix = "\n\n" + suffix
    require(
        incoming.startswith(prefix) and incoming.endswith(suffix), "Protected heading or navigation changed"
    )
    rows = incoming[len(prefix) : -len(suffix)].split("\n")
    visible = body.split("\n")
    require(len(rows) == len(visible), "Paragraph structure changed")
    headings = [i for i, line in enumerate(lines) if HEADING.match(line)]
    start = headings[article["number"] - 1]
    end = headings[article["number"]] if article["number"] < len(headings) else len(lines)
    indices = list(range(start + 2, end))
    if article["number"] == 1:
        indices = list(range(2, start)) + indices
    fenced = False
    offset = 0
    for n, raw in enumerate(article["body"].split("\n")):
        i = indices[n]
        require(lines[i] == raw, "Unexpected source layout")
        if MEDIA.fullmatch(raw):
            require(
                rows[offset : offset + 3] == visible[offset : offset + 3], "Illustration or caption changed"
            )
            offset += 3
            continue
        if raw.lstrip().startswith(FENCE):
            fenced = not fenced
        shown, new = visible[offset], rows[offset]
        if shown != new:
            require(
                not fenced and raw and not raw.lstrip().startswith(("#", FENCE)),
                "Code or structure changed",
            )
            require(new not in visible, "Repeated or reordered paragraph")
            if PREFIX.match(shown)[0].strip():
                reordered = any(
                    PREFIX.sub("", other) == PREFIX.sub("", new) for other in visible if other != shown
                )
                require(not reordered, "Repeated or reordered step")
            lines[i] = restore_line(raw, shown, new, kind)
        offset += 1
    require(offset == len(rows) and not fenced, "Incomplete article")


def impact(articles, lang, key, kind):
    locales = [lang] if kind == "language" else list(LABELS)
    assets = {
        item[field]
        for locale in locales
        for item in articles[locale, key]["media"]
        for field in ("path", "mobile")
        if field in item
    }
    return {
        "id": key,
        "locale": lang,
        "source": articles[lang, key]["source"],
        "translations": [chapter_link(articles, l, key) for l in locales if l != lang],
        "related": [chapter_link(articles, lang, k) for k in RELATED[key].split()],
        "resources": sorted(assets),
    }


def chapters(text):
    """Se separa la navegación inicial y se conserva el encabezado dentro de cada capítulo."""
    bounds = [0, *(m.start() for m in HEADING.finditer(text)), len(text)]
    return [text[start:end] for start, end in zip(bounds, bounds[1:])]


def review(source, version, base, wiki, revision, kind, output):
    require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision), "Expected full Wiki commit ID")
    articles, pages, manifest = edition(source, version)
    if base.is_dir():
        verify_tree(base, manifest["wiki"], set())
    else:
        require(
            base.is_file()
            and base.stat().st_size <= 2_000_000
            and read_file(base.parent, base.name) == dump(manifest).encode(),
            "Conflicting baseline",
        )
    names = {page_name(lang, book): (lang, book) for lang in LABELS for book in BOOKS}
    changes = verify_tree(wiki, manifest["wiki"], names)
    if kind == "language":
        require(len({names[p][0] for p in changes}) <= 1, "Language review must cover only one locale")
    books, details = {}, []
    for name, incoming in changes.items():
        lang, book = names[name]
        original = chapters(pages[name])
        proposed = chapters(incoming)
        require(len(original) == len(proposed) == len(BOOKS[book]) + 1, "Chapter count changed")
        require(proposed[0] == original[0], "Guide navigation changed")
        for number, chapter in enumerate(BOOKS[book], 1):
            if original[number] == proposed[number]:
                continue
            key = book + "." + chapter
            article = articles[lang, key]
            path = article["source"]
            if path not in books:
                books[path] = read_file(source, path).decode().split("\n")
            import_article(articles, lang, article, original[number], proposed[number], books[path], kind)
            details.append(impact(articles, lang, key, kind))

    dest = output / "docs/help"
    patches = []
    for path in sorted(inventory(source)):
        data = read_file(source, path)
        require(
            sha(data) == manifest["sources"].get(path, manifest["wiki"].get(path)),
            "Source changed during comparison",
        )
        if path in books:
            updated = "\n".join(books[path]).encode()
            patches.extend(
                difflib.unified_diff(
                    data.decode().splitlines(True),
                    updated.decode().splitlines(True),
                    "a/docs/help/" + path,
                    "b/docs/help/" + path,
                )
            )
            data = updated
        item = dest / path
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_bytes(data)
    patch = "".join(patches)
    require(len(patch.encode()) <= MAX_DIFF, "Diff exceeds review limit")
    # La propuesta vuelve a producir exactamente la revisión recibida, incluidas las imágenes.
    _, _, candidate = edition(dest, version)
    verify_tree(wiki, candidate["wiki"], set())
    require(bool(patch) == bool(changes), "Empty or inconsistent change")
    report = {
        "status": "pending-review" if changes else "unchanged",
        "version": version,
        "revision": revision,
        "kind": kind,
        "base": manifest["edition"],
        "edition": candidate["edition"],
        "changes": details,
        "files": sorted(books),
    }
    (output / "changes.diff").write_text(patch, "utf-8")
    (output / "report.json").write_text(dump(report), "utf-8")
    (output / "manifest.json").write_text(dump(candidate), "utf-8")
    return {
        "status": report["status"],
        "files": len(books),
        "articles": len(details),
        "edition": candidate["edition"],
    }
