"""Edición local de la ayuda. Solo se leen fuentes. Las salidas siempre son nuevas."""

import hashlib
import json
import os
import re
import stat
import struct
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

LABELS = json.loads(Path(__file__).with_name("labels.json").read_text("utf-8"))
# El orden corresponde a los capítulos del lector. Cada clave es estable aunque se corrija el título.
BOOKS = {
    "installation": [
        "requirements",
        "platform",
        "raspberry-pi",
        "compose",
        "radio",
        "power",
        "wizard",
        "troubleshooting",
    ],
    "setup": [
        "start",
        "restore",
        "gateway",
        "code",
        "server",
        "existing-server",
        "ssh",
        "certificates",
        "administrator",
        "two-factor",
        "activation",
        "troubleshooting",
    ],
    "manual": [
        "first-reading",
        "overview",
        "topology",
        "gateway",
        "server",
        "nodes",
        "radio",
        "modbus",
        "controls",
        "history",
        "alarms",
        "integrations",
        "users",
        "security",
        "preferences",
        "updates",
        "backups",
        "diagnostics",
        "troubleshooting",
        "reference",
    ],
}
TASKS = (
    "installation.requirements manual.first-reading",
    "installation.platform installation.raspberry-pi installation.compose installation.radio installation.power installation.wizard installation.troubleshooting",
    "setup.*",
    "manual.overview manual.topology manual.nodes manual.radio manual.modbus manual.controls manual.history manual.alarms",
    "manual.gateway manual.server manual.users manual.security manual.preferences manual.integrations",
    "manual.diagnostics manual.troubleshooting manual.updates manual.backups",
    "manual.reference",
)
# Son referencias de lectura, no una secuencia. Por ejemplo, usar Imager y desplegar
# por Docker Compose son alternativas y la restauración no sigue a una instalación nueva.
RELATED = {
    "installation.requirements": "installation.platform",
    "installation.platform": "installation.requirements",
    "installation.raspberry-pi": "installation.radio installation.power installation.troubleshooting",
    "installation.compose": "installation.radio installation.power installation.troubleshooting",
    "installation.radio": "installation.power installation.troubleshooting",
    "installation.power": "installation.wizard installation.troubleshooting",
    "installation.wizard": "setup.start installation.troubleshooting",
    "installation.troubleshooting": "installation.radio installation.wizard setup.code",
    "setup.start": "setup.gateway setup.code setup.restore",
    "setup.restore": "setup.gateway setup.code setup.ssh setup.troubleshooting",
    "setup.gateway": "setup.code setup.troubleshooting",
    "setup.code": "setup.server setup.restore setup.troubleshooting",
    "setup.server": "setup.ssh setup.certificates",
    "setup.existing-server": "setup.certificates setup.administrator setup.troubleshooting",
    "setup.ssh": "setup.certificates setup.restore setup.troubleshooting",
    "setup.certificates": "setup.administrator setup.troubleshooting",
    "setup.administrator": "setup.two-factor setup.troubleshooting",
    "setup.two-factor": "setup.activation setup.troubleshooting",
    "setup.activation": "manual.first-reading setup.troubleshooting",
    "setup.troubleshooting": "setup.gateway setup.code setup.ssh",
    "manual.first-reading": "manual.overview manual.troubleshooting",
    "manual.overview": "manual.topology manual.diagnostics",
    "manual.topology": "manual.overview manual.controls",
    "manual.gateway": "manual.security manual.diagnostics",
    "manual.server": "manual.security manual.integrations manual.diagnostics",
    "manual.nodes": "manual.radio manual.modbus manual.controls",
    "manual.radio": "manual.nodes manual.modbus manual.diagnostics",
    "manual.modbus": "manual.nodes manual.controls manual.troubleshooting",
    "manual.controls": "manual.modbus manual.history manual.troubleshooting",
    "manual.history": "manual.controls manual.alarms manual.troubleshooting",
    "manual.alarms": "manual.users manual.troubleshooting",
    "manual.integrations": "manual.users manual.security manual.diagnostics",
    "manual.users": "manual.security manual.alarms",
    "manual.security": "manual.gateway manual.server manual.diagnostics",
    "manual.preferences": "manual.users manual.updates",
    "manual.updates": "manual.backups manual.diagnostics",
    "manual.backups": "setup.restore setup.ssh manual.security",
    "manual.diagnostics": "manual.controls manual.troubleshooting",
    "manual.troubleshooting": "manual.diagnostics manual.reference",
    "manual.reference": "manual.first-reading manual.troubleshooting",
}
HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
MEDIA = re.compile(r"^<!-- (screen|figure):([a-zA-Z0-9-]+) \| (.+) -->$", re.MULTILINE)
LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\n]+)\)")
RELEASES = "https://github.com/sloaiza86/modulinkr/releases"
WIKI = "https://github.com/sloaiza86/modulinkr/wiki/"
RAW = "https://raw.githubusercontent.com/wiki/sloaiza86/modulinkr/"
PRIVATE = re.compile(
    r"/(?:Users|home|private|var/tmp)/|file://|\.git/|localhost:\d+|127\.0\.0\.1:(?!5432\b)\d+|"
    r"-----BEGIN [\w ]*PRIVATE KEY|(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{16,}|"
    r"(?i:\b(?:password|passwd|secret|api[_-]?key|token|contraseña)\s*[:=]\s*\S{4,}|"
    r"bearer\s+[a-z0-9._-]{12,}|https?://[^/\s]+:[^/\s]+@)",
    re.IGNORECASE,
)
VERSION = re.compile(r"\d+\.\d+\.\d+")
FENCE = chr(96) * 3


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def dump(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def link(label, target):
    return "[" + label.replace("[", r"\[").replace("]", r"\]") + "](" + target + ")"


def slug(heading):
    return "".join(c for c in heading.lower() if c in " _-" or unicodedata.category(c)[0] in "LNM").replace(
        " ", "-"
    )


def inventory(root):
    # Se examina el árbol antes de leer los archivos. Los metadatos de Git no forman parte del manual.
    require(root.is_dir() and not root.is_symlink(), "Invalid tree")
    files = set()
    remaining = [root]
    total = 0
    count = 0
    while remaining:
        folder = remaining.pop()
        for path in folder.iterdir():
            info = path.lstat()
            mode = info.st_mode
            require(not stat.S_ISLNK(mode), "Symbolic link in tree")
            if path.parent == root and path.name == ".git":
                continue
            count += 1
            require(count <= 1600 and len(path.relative_to(root).parts) <= 5, "Tree exceeds limits")
            if stat.S_ISDIR(mode):
                remaining.append(path)
                continue
            require(stat.S_ISREG(mode) and info.st_nlink == 1, "Expected a regular file")
            size = info.st_size
            total += size
            require(
                size <= (512000 if path.suffix == ".md" else 16 * 1024**2) and total <= 128 * 1024**2,
                "Content exceeds limits",
            )
            # macOS puede devolver un nombre acentuado con los signos separados.
            name = unicodedata.normalize("NFC", path.relative_to(root).as_posix())
            require(name not in files, "Duplicate file name")
            files.add(name)
    return files


def read_file(root, name):
    # Cada directorio se abre desde el descriptor anterior sin resolver enlaces.
    parts = Path(name).parts
    require(parts and not Path(name).is_absolute() and ".." not in parts, "Invalid source")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        for folder in parts[:-1]:
            child = os.open(folder, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        with os.fdopen(os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            require(
                stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 16 * 1024**2,
                "Invalid file",
            )
            return stream.read(info.st_size)
    finally:
        os.close(directory)


def image_path(book, lang, kind, key):
    if kind == "screen":
        key = key.replace("installation-open-setup", "setup-entry")
        return f"screens/{lang}/{key}.png"
    suffix = f".{lang}" if book == "setup" else ""
    return f"figures/{book}/{key}{suffix}.svg"


def inspect_image(root, name):
    data = read_file(root, name)
    info = {"sha256": sha(data), "bytes": len(data)}
    if name.endswith(".png"):
        require(data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR", name)
        info["width"], info["height"] = struct.unpack(">II", data[16:24])
        require(info["width"] and info["height"] and b"IEND" in data[-12:], name)
    else:
        text = data.decode()
        require(not PRIVATE.search(text) and "<!ENTITY" not in text and "<!DOCTYPE" not in text, name)
        svg = ET.fromstring(text)
        require(svg.tag.endswith("}svg"), name)
        for node in svg.iter():
            require(
                node.tag.split("}")[-1]
                in {
                    "svg",
                    "title",
                    "defs",
                    "g",
                    "path",
                    "circle",
                    "use",
                    "clipPath",
                    "ellipse",
                    "rect",
                    "desc",
                },
                name,
            )
            for attr, value in node.attrib.items():
                key = attr.split("}")[-1].lower()
                require(
                    key not in ("style", "base")
                    and not re.search(r"url\((?!#)", value, re.IGNORECASE)
                    and not key.startswith("on")
                    and (key != "href" or value.startswith("#")),
                    name,
                )
    return info


def read_books(root):
    articles, files, assets, structures = {}, {}, {}, {}

    for lang in LABELS:
        for book, names in BOOKS.items():
            name = f"{book}/{lang}.md"
            data = read_file(root, name)
            text = data.decode()
            require(
                text.startswith("# ")
                and not PRIVATE.search(text.replace(RELEASES, ""))
                and "\r" not in text,
                name,
            )
            require(text.count(FENCE) % 2 == 0, f"Unclosed code block: {name}")
            files[name] = sha(data)
            matches = list(HEADING.finditer(text))
            require([int(m[1]) for m in matches] == list(range(1, len(names) + 1)), f"Bad chapters: {name}")
            intro = text[: matches[0].start()].split("\n", 1)[1].strip()
            for n, (heading, label) in enumerate(zip(matches, names), 1):
                key = f"{book}.{label}"
                body = text[heading.end() : matches[n].start() if n < len(names) else None].strip()
                if n == 1 and intro:
                    body = intro + "\n\n" + body
                require(body and body.count("<!--") == len(MEDIA.findall(body)), f"Media: {name} {n}")
                titles = re.findall(r"^### (.+)", body, re.MULTILINE)
                media = []
                for kind, asset, caption in MEDIA.findall(body):
                    path = image_path(book, lang, kind, asset)
                    if path not in assets:
                        assets[path] = inspect_image(root, path)
                    require(caption.strip() and not re.search(r"[<>\[\]]", caption), f"Caption: {path}")
                    item = {"kind": kind, "id": asset, "path": path, "caption": caption}
                    if kind == "screen":
                        require(not asset.endswith("-mobile"), f"Duplicate mobile reference: {asset}")
                        variant = path[:-4] + "-mobile.png"
                        if variant not in assets:
                            assets[variant] = inspect_image(root, variant)
                        item["mobile"] = variant
                    media.append(item)
                links = [dest for title, dest in LINK.findall(body)]
                for dest in links:
                    url = urlsplit(dest)
                    require(
                        book != "setup"
                        and (
                            dest == "/recover-server"
                            or re.fullmatch(r"/\?screen=[\w-]+(?:&[\w-]+=[\w-]+)*", dest)
                            or dest == RELEASES
                            or (
                                url.scheme == "https"
                                and url.netloc in {"docs.heltec.org", "heltec.org", "docs.m5stack.com"}
                                and dest.startswith("https://")
                            )
                            or dest in {f"#chapter-{i}" for i in range(1, len(names) + 1)}
                        ),
                        f"Link: {name} {dest}",
                    )
                structure = (len(titles), [(i["kind"], i["id"]) for i in media], sorted(set(links)))
                require(
                    structures.setdefault(key, structure) == structure,
                    f"Translation mismatch: {name} {n}: {structure}",
                )
                articles[(lang, key)] = {
                    "book": book,
                    "source": name,
                    "number": n,
                    "title": heading[2],
                    "anchor": slug(heading[0][3:]),
                    "sections": titles,
                    "media": media,
                    "links": links,
                    "sourceLine": text.count("\n", 0, heading.start()) + 1,
                    "body": body,
                }
    return articles, files, assets


def page_name(lang, book):
    """GitHub muestra el nombre del archivo como título y los guiones como espacios."""
    labels = LABELS[lang]
    title = labels["name"] + " · " + labels["books"][list(BOOKS).index(book)]
    return title.replace(" ", "-") + ".md"


def chapter_link(articles, lang, key):
    article = articles[lang, key]
    return page_name(lang, article["book"]) + "#" + article["anchor"]


def guide_links(lang):
    return [link(title, page_name(lang, book)) for book, title in zip(BOOKS, LABELS[lang]["books"])]


def sidebar():
    rows = []
    for lang, labels in LABELS.items():
        rows.extend(["<details>", "<summary><strong>" + labels["name"] + "</strong></summary>", ""])
        rows.extend("- " + item for item in guide_links(lang))
        rows.extend(["", "</details>", ""])
    return "\n".join(rows)


def render_cover(version, articles):
    languages = [link(row["name"], "#" + slug(row["name"])) for row in LABELS.values()]
    rows = [f"# Ayuda de ModuLinkr {version}", "", " · ".join(languages), ""]
    for lang, labels in LABELS.items():
        rows.extend(["## " + labels["name"], "", " · ".join(guide_links(lang)), ""])
        rows.extend(["<details>", "<summary><strong>" + labels["index"] + "</strong></summary>", ""])
        rows.extend([render_index(version, lang, articles, False), "</details>", ""])
    return "\n".join(rows)


def render_home(version):
    lines = [
        f"# Ayuda de ModuLinkr {version}",
        "",
        "Elige tu idioma para consultar el índice de tareas o abre directamente una de las tres guías.",
        "",
        "| Índice por idioma | Instalación | Puesta en marcha | Uso y mantenimiento |",
        "| --- | --- | --- | --- |",
    ]
    for lang, labels in LABELS.items():
        cell = [link(labels["name"], f"index/{lang}.md")]
        for book, title in zip(BOOKS, labels["books"]):
            href = f"{book}/{lang}.md"
            cell.append(link(title, href))
        lines.append("| " + " | ".join(cell) + " |")
    return "\n".join(lines) + "\n"


def numbered(article, title=None):
    return str(article["number"]) + ". " + (title or article["title"])


def render_index(version, lang, articles, repo):
    labels = LABELS[lang]
    home = link(labels["home"], "../README.md")

    def destination(key):
        a = articles[lang, key]
        return "../" + a["source"] + "#" + a["anchor"] if repo else chapter_link(articles, lang, key)

    start = labels["start"].format(
        requirements=destination("installation.requirements"),
        setup="#" + slug(labels["tasks"][2]) if repo else destination("setup.start"),
        reading=destination("manual.first-reading"),
    )
    lines = [f"# {labels['index']} · ModuLinkr {version}", "", home, ""] if repo else []
    if repo:
        lines.extend([labels["note"], "", link(labels["images"], "#" + slug(labels["images"])), ""])
    groups = list(zip(labels["tasks"], TASKS))
    if not repo:
        server, integrations, maintenance, recovery, troubleshooting = labels["sections"]
        groups = [
            groups[0],
            (
                groups[1][0],
                "installation.platform installation.raspberry-pi installation.compose installation.radio installation.power installation.wizard",
            ),
            (
                groups[2][0],
                "setup.start setup.gateway setup.code setup.certificates setup.administrator setup.two-factor setup.activation",
            ),
            ("Gateway", "manual.gateway"),
            (server, "setup.server setup.existing-server setup.ssh manual.server"),
            groups[3],
            (groups[4][0], "manual.users manual.security manual.preferences"),
            (integrations, "manual.integrations"),
            (maintenance, "manual.updates"),
            (recovery, "setup.restore manual.backups"),
            (
                troubleshooting,
                "installation.troubleshooting setup.troubleshooting manual.diagnostics manual.troubleshooting",
            ),
            groups[-1],
        ]
    seen = set()
    for title, group in groups:
        lines.extend(["## " + title if repo else "**" + title + "**", ""])
        if title == labels["tasks"][0]:
            lines.extend([start, ""])
            seen.update(group.split())
            continue
        for key in group.split():
            keys = (
                [k for l, k in articles if l == lang and k.startswith(key[:-1])]
                if key.endswith("*")
                else [key]
            )
            for k in keys:
                a = articles[lang, k]
                href = destination(k)
                name = numbered(a, labels["methods"].get(k))
                tip = {
                    "installation.raspberry-pi": "image",
                    "installation.compose": "compose",
                    "setup.restore": "restore",
                }.get(k)
                lines.append("- " + link(name, href) + (". " + labels[tip] if tip else ""))
                require(k not in seen, "Duplicate task: " + k)
                seen.add(k)
                for section in a["sections"]:
                    base = href.split("#")[0]
                    tip = (
                        ". " + labels["linux"]
                        if k == "installation.platform" and "linux" in section.lower()
                        else ""
                    )
                    lines.append("  - " + link(section, base + "#" + slug(section)) + tip)
        lines.append("")
    if repo:
        lines.extend(["## " + labels["images"], ""])
        for (locale, key), entry in articles.items():
            if locale == lang and entry["media"]:
                lines.append("### " + numbered(entry))
                lines.append("")
                for m in entry["media"]:
                    if "mobile" in m:
                        lines.append(
                            "- "
                            + m["caption"]
                            + " · "
                            + link(labels["desktop"], "../" + m["path"])
                            + " · "
                            + link(labels["mobile"], "../" + m["mobile"])
                        )
                    else:
                        lines.append("- " + link(m["caption"], "../" + m["path"]))
                lines.append("")
    require(seen == {k for l, k in articles if l == lang}, "Incomplete index")
    return "\n".join(lines)


def render_body(articles, lang, a):
    labels = LABELS[lang]

    def target(match):
        title, href = match.groups()
        if href.startswith("#chapter-"):
            chapter = BOOKS[a["book"]][int(href.split("-")[1]) - 1]
            return link(title, "#" + articles[lang, a["book"] + "." + chapter]["anchor"])
        if href.startswith("/"):
            return title if title.startswith("**") else "**" + title + "**"
        return match[0]

    def photo(match):
        kind, asset, caption = match.groups()
        href = image_path(a["book"], lang, kind, asset)
        alternatives = next(item for item in a["media"] if item["path"] == href)
        description = caption
        if "mobile" in alternatives:
            description += " · " + link(labels["mobile"], alternatives["mobile"])
        return "!" + link(caption, href) + "\n\n" + description

    return MEDIA.sub(photo, LINK.sub(target, a["body"]))


def render_article(lang, key, a, articles):
    labels = LABELS[lang]
    body = render_body(articles, lang, a)
    require("<!--" not in body and "](/" not in body and "](#chapter-" not in body, key)
    # Se enlazan las alternativas desde el paso donde se escoge el método.
    if key in ("installation.platform", "setup.server"):
        more = (
            ["installation.raspberry-pi", "installation.compose"]
            if key == "installation.platform"
            else ["setup.existing-server", "setup.restore"]
        )
        choices = [link(title, "#" + slug(title)) for title in a["sections"]]
        choices.extend(
            link(numbered(articles[lang, k], labels["methods"].get(k)), chapter_link(articles, lang, k))
            for k in more
        )
        body = " · ".join(choices) + "\n\n" + body
    related = []
    for other in RELATED[key].split():
        dest = articles[lang, other]
        label = numbered(dest, labels["methods"].get(other))
        if dest["book"] != a["book"]:
            label = labels["books"][list(BOOKS).index(dest["book"])] + " · " + label
        related.append("- " + link(label, chapter_link(articles, lang, other)))
    footer = "**" + labels["related"] + "**\n\n" + "\n".join(related)
    contents = link(labels["contents"], page_name(lang, a["book"]))
    languages = [
        link(row["name"], chapter_link(articles, other, key))
        for other, row in LABELS.items()
        if other != lang
    ]
    return "\n\n".join(["## " + numbered(a), body, footer, " · ".join([contents, *languages])])


def render_guide(version, lang, book, articles):
    labels = LABELS[lang]
    tasks = link(labels["index"], "Home.md#" + slug(labels["name"]))
    nav = f"ModuLinkr {version} · " + tasks + " · " + link(labels["home"], "Home.md")
    rows = [nav, "", "<details>", "<summary><strong>" + labels["contents"] + "</strong></summary>", ""]
    keys = [book + "." + chapter for chapter in BOOKS[book]]
    for key in keys:
        article = articles[lang, key]
        rows.append("- " + link(numbered(article), "#" + article["anchor"]))
    rows.extend(["", "</details>", ""])
    for key in keys:
        rows.extend([render_article(lang, key, articles[lang, key], articles), ""])
    return "\n".join(rows)


def repository_pages(version, articles):
    return {
        "README.md": render_home(version),
        **{f"index/{lang}.md": render_index(version, lang, articles, True) for lang in LABELS},
    }


def wiki_links(text):
    """En GitHub cada artículo se abre por su nombre sin extensión."""

    def rewrite(match):
        label, target = match.groups()
        name, sep, fragment = target.partition("#")
        if name.endswith(".md"):
            target = WIKI + name[:-3] + sep + fragment
        elif name.startswith(("figures/", "screens/")):
            target = RAW + target
        return "[" + label + "](" + target + ")"

    return LINK.sub(rewrite, text)


def validate_navigation(pages, assets):
    reached = set()
    todo = ["Home.md", "_Sidebar.md"]
    anchors = {
        file: Counter(slug(h) for h in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE))
        for file, text in pages.items()
    }
    while todo:
        current = todo.pop()
        if current in reached:
            continue
        reached.add(current)
        for _, target in LINK.findall(pages[current]):
            if target.startswith("https://"):
                continue
            name, _, fragment = target.partition("#")
            name = name or current
            if name in assets:
                reached.add(name)
                continue
            require(name in pages, "Unresolved page in " + current)
            if fragment:
                require(anchors[name].get(fragment) == 1, "Unknown section in " + current)
            todo.append(name)
    require(reached == set(pages) | set(assets), "Unreachable page or illustration")


def edition(root, version):
    require(VERSION.fullmatch(version), "Expected x.y.z")
    files = inventory(root)
    articles, sources, assets = read_books(root)
    index = repository_pages(version, articles)
    require(files == set(sources) | set(assets) | set(index), "Unexpected or missing help files")
    for name, text in index.items():
        require(read_file(root, name) == text.encode(), "Version or index mismatch: " + name)
        sources[name] = sha(text)
    pages = {"Home.md": render_cover(version, articles), "_Sidebar.md": sidebar()}
    for lang in LABELS:
        for book in BOOKS:
            name = page_name(lang, book)
            require(name not in pages, "Duplicate guide title")
            pages[name] = render_guide(version, lang, book, articles)
    validate_navigation(pages, assets)
    pages = {name: wiki_links(text) for name, text in pages.items()}
    hashes = {name: sha(text) for name, text in pages.items()}
    hashes.update({name: a["sha256"] for name, a in assets.items()})
    manifest = {"version": version, "sources": sources, "wiki": hashes}
    manifest["edition"] = sha(dump(manifest))
    return articles, pages, manifest
