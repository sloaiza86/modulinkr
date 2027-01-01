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
        "lirki",
    ],
}
TASKS = (
    "installation.requirements manual.first-reading",
    "installation.raspberry-pi installation.platform installation.compose installation.radio installation.power installation.wizard",
    "setup.start setup.gateway setup.code setup.server setup.existing-server setup.ssh setup.certificates setup.administrator setup.two-factor setup.activation",
    "manual.nodes manual.radio manual.modbus manual.controls",
    "manual.overview manual.topology manual.history manual.alarms manual.lirki",
    "manual.integrations",
    "manual.gateway manual.server manual.users manual.security manual.preferences",
    "manual.updates manual.backups setup.restore manual.diagnostics",
    "installation.troubleshooting setup.troubleshooting manual.troubleshooting",
    "manual.reference",
)
LEGACY = json.loads(Path(__file__).with_name("legacy-anchors.json").read_text("utf-8"))
ORDER = " ".join(TASKS).split()
ROUTES = {
    "installation.requirements": ("manual.reference", "installation.raspberry-pi"),
    "installation.raspberry-pi": ("installation.requirements", "setup.start"),
    "installation.compose": ("installation.requirements", "setup.start"),
    "installation.platform": ("installation.requirements", "setup.start"),
    "installation.radio": ("installation.requirements", "installation.wizard"),
    "installation.power": ("installation.raspberry-pi", "installation.wizard"),
    "installation.wizard": ("installation.requirements", "setup.start"),
    "installation.troubleshooting": ("installation.requirements", "setup.start"),
    "setup.start": ("installation.requirements", "setup.gateway"),
    "setup.server": ("setup.code", "setup.ssh"),
    "setup.existing-server": ("setup.server", "setup.certificates"),
    "setup.restore": ("setup.code", "manual.diagnostics"),
    "setup.activation": ("setup.two-factor", "manual.first-reading"),
    "manual.first-reading": ("setup.activation", "manual.nodes"),
    "manual.nodes": ("manual.first-reading", "manual.radio"),
    "manual.controls": ("manual.modbus", "manual.overview"),
    "manual.backups": ("manual.updates", "manual.diagnostics"),
    "manual.diagnostics": ("manual.backups", "manual.troubleshooting"),
}


def route(key):
    i = ORDER.index(key)
    return ROUTES.get(key, (ORDER[i - 1], ORDER[(i + 1) % len(ORDER)]))


# Son referencias de lectura, no una secuencia. Por ejemplo, usar Imager y desplegar
# por Docker Compose son alternativas y la restauración no sigue a una instalación nueva.
RELATED = {
    "installation.requirements": "installation.raspberry-pi installation.platform installation.compose installation.radio",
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
    "manual.lirki": "manual.controls manual.alarms manual.security",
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


# Raspberry Pi Imager es una aplicación de escritorio. Las capturas compartidas indican su idioma.
IMAGER_LOCALES = {"ca-valencia": "ca", "oc-aranes": "es", "eu": "es", "gl": "es"}


def description_parts(description):
   caption, separator, alt = description.partition(" | ")
   if not separator:
       alt = caption
   require(caption.strip() and alt.strip() and not re.search(r"[<>\[\]|]", caption + alt),
           "Invalid caption or alternative text")
   return caption, alt


def image_path(book, lang, kind, key):
    if kind == "screen":
        if key.startswith("installation-imager-"):
            require(book == "installation" and key in {
                "installation-imager-device", "installation-imager-os", "installation-imager-storage"
            }, "Unsupported Imager capture")
            lang = IMAGER_LOCALES.get(lang, lang)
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


def legacy_edition(version):
    return tuple(map(int, version.split("."))) < (1, 1, 0)


def linux_packages(version):
    if legacy_edition(version):
        return ["gateway-linux.tar.gz"]
    return [f"modulinkr-gateway_{version}_{arch}.deb" for arch in ("amd64", "arm64")]


def release_asset(dest):
    match = re.fullmatch(re.escape(RELEASES) + r"/download/v([0-9]+\.[0-9]+\.[0-9]+)/([^/]+)", dest)
    if not match:
        return False
    version, name = match.groups()
    return name in {
        "modulinkr-gateway.img.xz", "imager.json", "SHA256SUMS", "SHA256SUMS.sig",
        "compose-arm64.tar.gz", "compose-amd64.tar.gz", *linux_packages(version),
    }


LINUX_INSTALL = f"curl -fsSLO {RELEASES}/latest/download/install.sh &&\nbash install.sh\n"


def check_linux_command(text, version, lang):
    # La orden breve instala la última versión estable. La alternativa manual fija la edición.
    blocks = re.findall(rf"^{FENCE}bash\n(.*?)^{FENCE}$", text, re.M | re.S)
    quick = tuple(map(int, version.split("."))) >= (1, 2, 0)
    require(len(blocks) == (2 if quick else 1), "Linux command block: " + lang)
    if quick:
        require(blocks[0] == LINUX_INSTALL and text.count(FENCE) == 4, "Linux quick command: " + lang)
        heading = "### " + LABELS[lang]["linuxManual"] + "\n"
        require(text.count(heading) == 1, "Linux manual heading: " + lang)
        main, rest = text.split(heading)
        manual, boundary, _ = rest.partition("\n### ")
        require(boundary and LINUX_INSTALL in main and blocks[1] in manual
                and f"**ModuLinkr {version}**" in manual and RELEASES not in main.replace(LINUX_INSTALL, "", 1),
                "Linux manual section: " + lang)
    lines = [line.strip() for line in blocks[-1].splitlines()]
    steps = [
        "set -eu",
        ". /etc/os-release",
        "arch=$(dpkg --print-architecture)",
        'case "$ID:$arch" in debian:amd64|debian:arm64|ubuntu:amd64|ubuntu:arm64) ;; *) echo "$ID $arch" >&2; exit 1 ;; esac',
        'key="$PWD/update-catalog.pub"',
        f"version={version}",
        'file="modulinkr-gateway_${version}_$arch.deb"',
        'for f in SHA256SUMS SHA256SUMS.sig "$file"; do',
        f'curl -q -fsSLO --proto \'=https\' "{RELEASES}/download/v$version/$f"',
        'openssl pkeyutl -verify -rawin -pubin -inkey "$key" -in SHA256SUMS -sigfile SHA256SUMS.sig',
        """awk -v f="$file" '$2 == f {print $1 "  " f}' SHA256SUMS | sha256sum --strict -c -""",
    ]
    require(all(lines.count(step) == 1 for step in steps), "Linux release command: " + lang)
    positions = [lines.index(step) for step in steps]
    sudo = [i for i, line in enumerate(lines) if line.startswith("sudo ")]
    require([lines[i] for i in sudo] == [
        "sudo apt-get update",
        'sudo apt-get install --no-install-recommends --no-remove --reinstall "./$file"',
        "sudo /usr/lib/modulinkr-gateway/install.sh",
    ], "Linux installation command: " + lang)
    require(positions == sorted(positions) and positions[-1] < sudo[0],
            "Linux verification order: " + lang)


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
                    caption, alt = description_parts(caption)
                    item = {"kind": kind, "id": asset, "path": path, "caption": caption, "alt": alt}
                    if kind == "screen" and not asset.startswith("installation-imager-"):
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
                        reference_key(book, lang, dest)
                        or (book != "setup" and (
                            dest == "/recover-server"
                            or re.fullmatch(r"/\?screen=[\w-]+(?:&[\w-]+=[\w-]+)*", dest)
                            or dest in {RELEASES, "https://www.raspberrypi.com/software/"}
                            or release_asset(dest)
                            or (url.scheme == "https" and url.netloc in {
                                "docs.heltec.org", "heltec.org", "docs.m5stack.com"
                            } and dest.startswith("https://"))
                        )),
                        f"Link: {name} {dest}",
                    )
                structure = (len(titles), [(i["kind"], i["id"]) for i in media], sorted({reference_key(book, lang, x) or x for x in links}))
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
    # La ruta no depende del texto de los pasos. Cambiar títulos exige revisar los enlaces externos.
    title = articles[lang, key]["title"]
    clean = re.sub(r"[^\w’·., -]", " ", title)
    return LABELS[lang]["name"] + "-·-" + "-".join(clean.split()) + ".md"


def index_title(lang, version):
    return LABELS[lang]["legacyIndex" if legacy_edition(version) else "index"]


def index_name(lang, version):
    return LABELS[lang]["name"] + "-·-" + index_title(lang, version).replace(" ", "-") + ".md"


def index_link(lang, version):
    return link(index_title(lang, version), index_name(lang, version))


def guide_navigation(lang, version):
    prefix = f"ModuLinkr {version} · " if legacy_edition(version) else ""
    return prefix + index_link(lang, version)


def selector(lang, destination):
    labels = LABELS[lang]
    rows = ["<details>", "<summary><strong>" + labels["language"] + " · " + labels["name"] + "</strong></summary>", ""]
    for code, other in LABELS.items():
        name = other["name"]
        rows.append("- " + ("**" + name + "**" if code == lang else link(name, destination(code))))
    return "\n".join([*rows, "", "</details>"])


def guide_links(lang):
    return [link(title, page_name(lang, book)) for book, title in zip(BOOKS, LABELS[lang]["books"])]


def sidebar(version):
    rows = [link("ModuLinkr", "Home.md"), ""]
    for lang, labels in LABELS.items():
        rows.extend(["<details>", "<summary><strong>" + labels["name"] + "</strong></summary>", ""])
        rows.append("- " + index_link(lang, version))
        rows.extend("- " + item for item in guide_links(lang))
        rows.extend(["", "</details>", ""])
    return "\n".join(rows)


def render_cover(version, articles):
    languages = [link(row["name"], index_name(lang, version)) for lang, row in LABELS.items()]
    rows = [f"**ModuLinkr {version}**", "", " · ".join(languages), ""]
    for lang, labels in LABELS.items():
        rows.extend(["## " + labels["name"], "", index_link(lang, version), ""])
        rows.extend("- " + item for item in guide_links(lang))
        rows.append("")
    return "\n".join(rows)


def render_home(version):
    lines = [
        f"# Ayuda de ModuLinkr {version}", "",
        "Elige un idioma para buscar una tarea o abre directamente una guía.", "",
        "| Idioma | Instalación | Puesta en marcha | Uso y mantenimiento |",
        "| --- | --- | --- | --- |",
    ]
    for lang, labels in LABELS.items():
        cell = [link(labels["name"], f"index/{lang}.md")]
        for book, title in zip(BOOKS, labels["books"]):
            cell.append(link(title, f"{book}/{lang}.md"))
        lines.append("| " + " | ".join(cell) + " |")
    return "\n".join(lines) + "\n"


def index_target(article, lang):
    return f"../{article['book']}/{lang}.md#{article['anchor']}"


def render_index(version, lang, articles, repo):
    labels = LABELS[lang]
    if repo:
        opening = "# " + index_title(lang, version)
    else:
        opening = selector(lang, lambda code: index_name(code, version))
    rows = [opening, ""]
    # La comprobación de la distribución requiere la versión en la tercera línea del índice local.
    if repo or legacy_edition(version):
        rows.extend([f"ModuLinkr {version}", ""])
    for group, keys in zip(labels["groups"], TASKS, strict=True):
        rows.extend(["## " + group, ""])
        for key in keys.split():
            article = articles[lang, key]
            href = index_target(article, lang) if repo else chapter_link(articles, lang, key)
            rows.append("- " + link(article["title"], href))
        rows.append("")
    return "\n".join(rows)


def reference_key(book, lang, href):
    match = re.fullmatch(r"(?:(?:\.\./)?(installation|manual|setup)/" + re.escape(lang) +
                         r"\.md)?#chapter-([1-9]\d*)", href)
    if not match:
        return None
    target = match[1] or book
    number = int(match[2])
    require(number <= len(BOOKS[target]), "Unknown help reference")
    return target + "." + BOOKS[target][number - 1]


def render_body(articles, lang, a):
    labels = LABELS[lang]

    def target(match):
        title, href = match.groups()
        key = reference_key(a["book"], lang, href)
        if key:
            return link(title, chapter_link(articles, lang, key))
        if href.startswith("/"):
            return title if title.startswith("**") else "**" + title + "**"
        return match[0]

    def photo(match):
        kind, asset, caption = match.groups()
        href = image_path(a["book"], lang, kind, asset)
        alternatives = next(item for item in a["media"] if item["path"] == href)
        description, alt = description_parts(caption)
        if "mobile" in alternatives:
            description += " · " + link(labels["mobile"], alternatives["mobile"])
        return "!" + link(alt, href) + "\n\n" + description

    text = MEDIA.sub(photo, LINK.sub(target, a["body"]))
    # Se conserva una línea de origen por línea de texto editable. El resumen sustituye al subtítulo.
    if a["book"] == "installation" and a["number"] in (2, 3):
        summary = labels["verification"] if a["number"] == 3 else labels["linuxManual"]
        heading = "### " + summary + "\n"
        if a["number"] == 3 or heading in text:
            require(text.count(heading) == 1, "Missing verification instructions")
            before, steps = text.split(heading, 1)
            checks, marker, following = steps.partition("\n### ")
            require(marker and "pkeyutl" in checks, "Missing verification boundary")
            text = (before + "<details><summary>" + summary + "</summary>\n"
                    + checks.rstrip() + "\n\n</details>\n\n### " + following)
    return re.sub(r"^### ", "## ", text, flags=re.MULTILINE)


def render_article(lang, key, a, articles, version):
    labels = LABELS[lang]
    body = render_body(articles, lang, a)
    require("<!--" not in body and "](/" not in body and "](#chapter-" not in body, key)
    rows = [selector(lang, lambda code: chapter_link(articles, code, key)), "",
            guide_navigation(lang, version), "", body, ""]
    def jump(k):
        return link(articles[lang, k]["title"], chapter_link(articles, lang, k))
    prev, nxt = route(key)
    related = [k for k in RELATED[key].split() if k not in {prev, nxt}]
    if related:
        rows.extend(["**" + labels["related"] + "**", ""])
        rows.extend("- " + jump(k) for k in related)
        rows.append("")
    rows.extend(["---", "", "**" + labels["previous"] + "** · " + jump(prev), "",
                 "**" + labels["next"] + "** · " + jump(nxt), ""])
    return "\n".join(rows)


def render_guide(version, lang, book, articles):
    # Los marcadores de la edición anterior conservan los enlaces guardados sin numerar el menú.
    names = {f"{book}.{key}" for key in BOOKS[book]}
    rows = [selector(lang, lambda code: page_name(code, book)), "",
            guide_navigation(lang, version), ""]
    for group, keys in zip(LABELS[lang]["groups"], TASKS, strict=True):
        selected = [key for key in keys.split() if key in names]
        if selected:
            rows.extend(["## " + group, ""])
            for key in selected:
                old = LEGACY[lang].get(key)
                anchor = f'<a name="{old}"></a>' if old else ""
                rows.append("- " + anchor + link(articles[lang, key]["title"], chapter_link(articles, lang, key)))
            rows.append("")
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
        if name.endswith(".md") and not name.startswith("https://"):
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


STALE = re.compile(
    r"aún no están disponibles para su descarga|not yet available for public download|"
    r"encara no es poden descarregar públicament|oraindik ez daude publikoki deskargatzeko|"
    r"aínda non están dispoñibles para a descarga|encara non se pòden descargar publicament", re.I
)


def validate_output(articles, pages):
    for (lang, key), article in articles.items():
        name = chapter_link(articles, lang, key)
        page = pages[name]
        header, marker, body = page.partition("</details>")
        require(marker and header.startswith("<details>") and
                f"<strong>{LABELS[lang]['language']} · {LABELS[lang]['name']}</strong>" in header,
                "Language selector: " + name)
        expected = {(LABELS[other]["name"], chapter_link(articles, other, key))
                    for other in LABELS if other != lang}
        require(len(LINK.findall(header)) == 6 and set(LINK.findall(header)) == expected,
                "Translation target: " + name)
        require(not re.search(r"^# ", body, re.M), "Repeated title: " + name)
        for target in route(key):
            require(link(articles[lang, target]["title"], chapter_link(articles, lang, target))
                    in body.rsplit("\n---\n", 1)[-1], "Task footer: " + name)


def validate_tasks(articles, version):
    require(set(LABELS) == {"es", "en", "ca", "ca-valencia", "gl", "eu", "oc-aranes"}, "Missing language")
    require(Counter(ORDER) == Counter(f"{b}.{k}" for b in BOOKS for k in BOOKS[b]), "Task coverage")
    for (lang, key), article in articles.items():
        title, text = article["title"], article["body"]
        require(not re.match(r"^\d+[.) ]", title) and not re.search(r"^### +\d+[.) ]", text, re.M),
                "Numbered heading: " + title)
        require(not STALE.search(text), "Obsolete release notice: " + lang)
        if article["book"] != "installation":
            continue
        urls = set(re.findall(re.escape(RELEASES) + r"/download/v([0-9.]+)/", text))
        require(not urls or urls == {version}, "Mismatched release: " + lang)
        method = {
            "installation.raspberry-pi": ["modulinkr-gateway.img.xz", "imager.json"],
            "installation.platform": linux_packages(version),
            "installation.compose": ["compose-amd64.tar.gz", "compose-arm64.tar.gz"],
        }.get(key)
        if method:
            for file in [*method, "SHA256SUMS", "SHA256SUMS.sig"]:
                require(f"{RELEASES}/download/v{version}/{file}" in article["links"], "Missing download: " + file)
            require("pkeyutl -verify" in text and "sha256sum --strict -c -" in text,
                    "Missing verification: " + lang)
            require(f"**ModuLinkr {version}**" in text, "Release command or label: " + lang)
            if key == "installation.platform" and method[0].endswith(".deb"):
                check_linux_command(text, version, lang)
            elif key != "installation.raspberry-pi":
                require(f"base={RELEASES}/download/v{version}\n" in text, "Release command or label: " + lang)


def edition(root, version):
    require(VERSION.fullmatch(version), "Expected x.y.z")
    files = inventory(root)
    articles, sources, assets = read_books(root)
    validate_tasks(articles, version)
    index = repository_pages(version, articles)
    require(files == set(sources) | set(assets) | set(index), "Unexpected or missing help files")
    for name, text in index.items():
        require(read_file(root, name) == text.encode(), "Version or index mismatch: " + name)
        sources[name] = sha(text)
    pages = {"Home.md": render_cover(version, articles), "_Sidebar.md": sidebar(version)}
    for lang in LABELS:
        for book in BOOKS:
            name = page_name(lang, book)
            require(name not in pages, "Duplicate guide title")
            pages[name] = render_guide(version, lang, book, articles)
        name = index_name(lang, version)
        require(name not in pages, "Duplicate index title")
        pages[name] = render_index(version, lang, articles, False)
        for key in ORDER:
            name = chapter_link(articles, lang, key)
            require(name not in pages and len(name.encode()) < 240, "Duplicate or long title: " + name)
            pages[name] = render_article(lang, key, articles[lang, key], articles, version)
    validate_output(articles, pages)
    validate_navigation(pages, assets)
    pages = {name: wiki_links(text) for name, text in pages.items()}
    hashes = {name: sha(text) for name, text in pages.items()}
    hashes.update({name: a["sha256"] for name, a in assets.items()})
    manifest = {"version": version, "sources": sources, "wiki": hashes}
    manifest["edition"] = sha(dump(manifest))
    return articles, pages, manifest
