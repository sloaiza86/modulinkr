"""Adaptación de la edición 1.2.0 mientras se prepara docs/navigation.json."""

import html
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/wiki"))
import edition

articles, _, assets = edition.read_books(ROOT / "docs/help")
installation = {
    "installation.raspberry-pi": "install-raspberry-pi",
    "installation.platform": "install-linux",
    "installation.compose": "install-docker-compose",
}


def slug(key):
    return installation.get(key, key.replace(".", "-"))


def article(lang, key):
    item = articles[lang, key]
    media = {(entry["kind"], entry["id"]): entry for entry in item["media"]}

    def link(match):
        title, href = match.groups()
        target = edition.reference_key(item["book"], lang, href)
        if target:
            return f"[{title}](../{slug(target)}/)"
        if href.startswith("/"):
            return title if title.startswith("**") else f"**{title}**"
        return match[0]

    def picture(match):
        image = media[match[1], match[2]]
        path = "/docs/media/docs/help/" + image["path"]
        content = f'<img loading="lazy" src="{path}" alt="{html.escape(image["alt"])}">'
        if "mobile" in image:
            mobile = "/docs/media/docs/help/" + image["mobile"]
            content = f'<picture><source media="(max-width: 48rem)" srcset="{mobile}">{content}</picture>'
        elif path.endswith(".svg"):
            content = f'<a href="{path}">{content}</a>'
        return f'<figure>{content}<figcaption>{html.escape(image["caption"])}</figcaption></figure>'

    # El analizador comprueba que los apartados de las siete ediciones se corresponden.
    sections = iter(articles["en", key]["sections"])

    def heading(match):
        anchor = re.sub("[^a-z0-9]+", "-", next(sections).lower()).strip("-")
        return f"<!-- anchor:{anchor} -->\n## {match[1]}"

    def destination(target):
        return dict(label=articles[lang, target]["title"], link=f"../{slug(target)}/")

    text = edition.MEDIA.sub(picture, edition.LINK.sub(link, item["body"]))
    previous, following = edition.route(key)
    return dict(title=item["title"], body=re.sub("^### (.+)$", heading, text, flags=re.M),
                prev=destination(previous), next=destination(following))


groups = [
    dict(id=group.split()[0].replace(".", "-"), labels={lang: labels["groups"][i] for lang, labels in edition.LABELS.items()},
         articles=[dict(id=slug(key), translations={lang: article(lang, key) for lang in edition.LABELS})
                   for key in group.split()])
    for i, group in enumerate(edition.TASKS)
]
print(json.dumps(dict(help=groups, technical=[], media=list(assets)), ensure_ascii=False))
