"""Pruebas locales sobre los manuales de la versión en curso."""

import json
import re
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from edition import BOOKS, LABELS, RELEASES, chapter_link, check_linux_command, edition, inventory, page_name, sha
from manuals import run
from edition import ORDER, WIKI, index_name, validate_tasks, validate_output, validate_navigation
from review import import_article, restore_line, verify_tree

SOURCE = Path(__file__).resolve().parents[2] / "docs/help"
VERSION = re.search(r"\d+\.\d+\.\d+", (SOURCE / "README.md").read_text("utf-8")).group()


def hashes(directory):
    return {path: sha((directory / path).read_bytes()) for path in inventory(directory)}


@contextmanager
def substitute(file, content):
    original = file.read_bytes()
    try:
        file.write_text(content, "utf-8")
        yield
    finally:
        file.write_bytes(original)


class Wiki(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name).resolve()
        cls.export = cls.work / "export"
        cls.wiki = cls.export / "wiki"
        cls.base = cls.export / "manifest.json"
        cls.articles, cls.pages, _ = edition(SOURCE, VERSION)
        cls.entry = cls.wiki / chapter_link(cls.articles, "es", "manual.lirki")
        cls.initial = run(SimpleNamespace(action="export", source=SOURCE, version=VERSION, out=cls.export))
        cls.manifest = json.loads(cls.base.read_text("utf-8"))

    def compare(self, name, **params):
        args = {
            "action": "review",
            "version": VERSION,
            "source": SOURCE,
            "base": self.base,
            "wiki": self.wiki,
            "revision": "1" * 40,
            "kind": "procedure",
            "out": self.work / name,
        }
        result = run(SimpleNamespace(**(args | params)))
        return result

    def test_new_version(self):
        version = "9.8.7" if VERSION != "9.8.7" else "9.8.6"
        source = self.work / "next"
        shutil.copytree(SOURCE, source)
        with self.assertRaisesRegex(ValueError, "Mismatched release"):
            edition(source, version)
        for file in [*(source / "installation").glob("*.md"), source / "README.md", *(source / "index").glob("*.md")]:
            file.write_text(file.read_text("utf-8").replace(VERSION, version), "utf-8")
        _, pages, manifest = edition(source, version)
        self.assertIn(page_name("es", "manual"), pages)
        self.assertNotEqual(manifest["edition"], self.initial["edition"])

    def test_linux_release_assets(self):
        from edition import release_asset

        legacy = RELEASES + "/download/v1.0.0/"
        current = RELEASES + "/download/v1.1.0/"
        self.assertTrue(release_asset(legacy + "gateway-linux.tar.gz"))
        self.assertFalse(release_asset(current + "gateway-linux.tar.gz"))
        for arch in ("amd64", "arm64"):
            name = f"modulinkr-gateway_1.1.0_{arch}.deb"
            self.assertTrue(release_asset(current + name))
            for invalid in (
                legacy + name, current + name.replace("1.1.0", "1.1.1"),
                current + name.replace(arch, "armhf"), current + name + ".old",
                current.replace("github.com", "example.org") + name,
            ):
                with self.subTest(url=invalid):
                    self.assertFalse(release_asset(invalid))

    def test_linux_quick_install_and_manual_alternative(self):
        command = "curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&\nbash install.sh\n"
        for lang, labels in LABELS.items():
            article = self.articles[lang, "installation.platform"]
            page = self.pages[chapter_link(self.articles, lang, "installation.platform")]
            with self.subTest(lang=lang):
                title = labels["linuxManual"]
                main, manual = page.split("<details><summary>" + title + "</summary>")
                checks, following = manual.split("</details>", 1)
                self.assertIn(chr(96) * 3 + "bash\n" + command + chr(96) * 3, main)
                self.assertIn("openssl pkeyutl", checks)
                self.assertIn("--setup-code", following)
                lines = (SOURCE / article["source"]).read_text("utf-8").split("\n")
                incoming = page.replace(manual, manual.replace("</details>", "</summary>", 1))
                with self.assertRaisesRegex(ValueError, "Protected disclosure"):
                    import_article(self.articles, lang, article, page, incoming, lines, "procedure")
                body = article["body"]
                for old, new in (("https://github.com/", "https://example.org/"),
                                 ("/latest/download/", "/download/v1.1.0/"),
                                 ("&&", ""), ("bash install.sh", "sudo bash install.sh")):
                    bad = body.replace(command, command.replace(old, new))
                    with self.subTest(change=old), self.assertRaisesRegex(ValueError, "Linux quick command"):
                        check_linux_command(bad, VERSION, lang)
                heading = "### " + title + "\n"
                previous = body.split(heading)[1].replace(VERSION, "1.1.0")
                check_linux_command(previous, "1.1.0", lang)
                with self.assertRaisesRegex(ValueError, "Linux command block"):
                    check_linux_command(previous, VERSION, lang)
                with self.assertRaisesRegex(ValueError, "Linux command block"):
                    check_linux_command(body, "1.1.0", lang)
                with self.assertRaisesRegex(ValueError, "Linux manual heading"):
                    check_linux_command(body.replace(heading, ""), VERSION, lang)
                with self.assertRaisesRegex(ValueError, "Linux manual section"):
                    check_linux_command(heading + body.replace(heading, ""), VERSION, lang)

    def test_linux_guide_requires_both_packages_and_verification_before_sudo(self):
        key = ("es", "installation.platform")
        article = self.articles[key]
        for arch in ("amd64", "arm64"):
            links = [url for url in article["links"] if not url.endswith("_" + arch + ".deb")]
            with self.subTest(arch=arch), self.assertRaisesRegex(ValueError, "Missing download"):
                validate_tasks(self.articles | {key: article | {"links": links}}, VERSION)
        for old, new, error in (
            ("version=" + VERSION, "version=0.0.0", "Linux release command"),
            (RELEASES + "/download/v$version/", "https://example.org/", "Linux release command"),
            ("$arch.deb", "amd64.deb", "Linux release command"),
            ("debian:arm64", "debian:armhf", "Linux release command"),
            ('SHA256SUMS.sig "$file"; do', 'SHA256SUMS.sig; do', "Linux release command"),
            ("sudo /usr/lib/modulinkr-gateway/install.sh", "", "Linux installation command"),
            ("--no-remove ", "", "Linux installation command"),
            ("set -eu", "set -u", "Linux release command"),
            ("sha256sum --strict -c -", "sha256sum -c -", "Missing verification"),
            ("openssl pkeyutl", "sudo apt-get update\n  openssl pkeyutl", "Linux installation command"),
            ("set -eu", "set -eu\n" + chr(96) * 3 + "\n" + chr(96) * 3 + "bash", "Linux command block"),
        ):
            body = article["body"].replace(old, new, 1)
            self.assertNotEqual(body, article["body"])
            with self.subTest(change=old), self.assertRaisesRegex(ValueError, error):
                validate_tasks(self.articles | {key: article | {"body": body}}, VERSION)

        update = "sudo apt-get update"
        body = article["body"].replace(update, "").replace("openssl pkeyutl", update + "\n  openssl pkeyutl")
        with self.assertRaisesRegex(ValueError, "Linux verification order"):
            validate_tasks(self.articles | {key: article | {"body": body}}, VERSION)

    def test_guide_navigation(self):
        _, pages, _ = edition(SOURCE, VERSION)
        menu = pages["_Sidebar.md"]
        self.assertEqual(menu.count("<details>"), 7)
        for locale, labels in LABELS.items():
            for book, title in zip(BOOKS, labels["books"]):
                name = page_name(locale, book)
                self.assertEqual(name[:-3].replace("-", " "), labels["name"] + " · " + title)
                self.assertIn(name[:-3] + ")", menu)
                self.assertIn(name[:-3] + ")", pages["Home.md"])
                self.assertIn(index_name(locale, VERSION)[:-3], pages[name])
                for key in BOOKS[book]:
                    self.assertIn(chapter_link(self.articles, locale, book + "." + key)[:-3], pages[name])
        with substitute(self.wiki / "_Sidebar.md", "x"), self.assertRaises(ValueError):
            self.compare("bad-menu")

    def test_short_indexes_and_version_placement(self):
        titles = {
            "es": "Índice", "en": "Contents", "ca": "Índex", "ca-valencia": "Índex",
            "eu": "Aurkibidea", "gl": "Índice", "oc-aranes": "Indèx",
        }
        version_line = f"ModuLinkr {VERSION}"
        self.assertTrue(self.pages["Home.md"].startswith(f"**{version_line}**\n"))
        for lang, title in titles.items():
            name = index_name(lang, VERSION)
            self.assertEqual(name, f"{LABELS[lang]['name']}-·-{title}.md")
            self.assertNotIn(index_name(lang, "1.0.0"), self.pages)
            source = (SOURCE / "index" / f"{lang}.md").read_text("utf-8")
            self.assertEqual(source.splitlines()[:3], ["# " + title, "", version_line])
            destination = f"[{title}]({WIKI}{name[:-3]})"
            for nav in ("Home.md", "_Sidebar.md"):
                self.assertIn(destination, self.pages[nav])
            for other in titles.keys() - {lang}:
                target = index_name(other, VERSION)
                self.assertIn(f"[{LABELS[other]['name']}]({WIKI}{target[:-3]})", self.pages[name])
            guides = [page_name(lang, book) for book in BOOKS]
            articles = [chapter_link(self.articles, lang, key) for key in ORDER]
            for page in [*guides, *articles]:
                self.assertEqual(self.pages[page].split("</details>\n\n", 1)[1].splitlines()[0], destination)
        for name, page in self.pages.items():
            with self.subTest(page=name):
                self.assertNotRegex(page, r"(?m)^ModuLinkr \d+\.\d+\.\d+(?: · |$)")

    def test_legacy_index_navigation(self):
        from edition import render_article, render_cover, render_guide, render_index, sidebar

        old = "1.0.0"
        for lang, labels in LABELS.items():
            name = index_name(lang, old)
            index = render_index(old, lang, self.articles, False)
            self.assertIn("</details>\n\nModuLinkr 1.0.0\n", index)
            target = f"[{labels['legacyIndex']}]({name})"
            self.assertIn(target, sidebar(old))
            self.assertIn(target, render_cover(old, self.articles))
            heading = "ModuLinkr 1.0.0 · " + target
            self.assertIn(heading, render_guide(old, lang, "manual", self.articles))
            key = "manual.lirki"
            self.assertIn(heading, render_article(lang, key, self.articles[lang, key], self.articles, old))

    def test_reject_edited_index_and_article_navigation(self):
        name = index_name("es", VERSION)
        for path in (self.wiki / name, self.entry):
            text = path.read_text("utf-8")
            edited = text.replace("</details>", f"</details>\n\nModuLinkr {VERSION}", 1)
            self.assertNotEqual(text, edited)
            with self.subTest(page=path.name), substitute(path, edited), self.assertRaises(ValueError):
                self.compare("bad-header")
        self.assertFalse((self.work / "bad-header").exists())

    def test_two_articles_one_source(self):
        def changed(key):
            path = self.wiki / chapter_link(self.articles, "es", "installation." + key)
            before = path.read_text("utf-8")
            line = next(row for row in before.splitlines() if row[0:1].isalpha() and "](" not in row)
            return substitute(path, before.replace(line, "Prueba. " + line, 1))

        with changed("platform"), changed("compose"):
            self.compare("two")
            out = self.work / "two"
            report = json.loads((out / "report.json").read_text("utf-8"))
            self.assertEqual(report["files"], ["installation/es.md"])
            self.assertEqual({x["id"] for x in report["changes"]}, {"installation.platform", "installation.compose"})
            replay = self.compare("two-replay", source=out / "docs/help", base=out / "manifest.json")
            self.assertEqual(replay["status"], "unchanged")

    def test_invalid_tasks(self):
        key = ("es", "installation.raspberry-pi")
        old = self.articles[key]
        for update, error in [
            (dict(title="3. " + old["title"]), "Numbered heading"),
            (dict(body=old["body"] + "\n### 1. Instalación"), "Numbered heading"),
            (dict(body=old["body"] + " Aún no están disponibles para su descarga"), "Obsolete"),
            (dict(body=old["body"].replace("pkeyutl", "invalid")), "Missing verification"),
            (dict(body=old["body"].replace("ModuLinkr " + VERSION, "ModuLinkr 0")), "Release command"),
            (dict(links=[u for u in old["links"] if not u.endswith(".sig")]), "Missing download"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                validate_tasks(self.articles | {key: old | update}, VERSION)
        from unittest.mock import patch
        with patch.dict(LABELS, {k: LABELS[k] for k in LABELS if k != "eu"}, clear=True):
            with self.assertRaisesRegex(ValueError, "Missing language"):
                validate_tasks(self.articles, VERSION)
        with patch("edition.ORDER", ORDER[:-1]), self.assertRaisesRegex(ValueError, "Task coverage"):
            validate_tasks(self.articles, VERSION)

    def test_invalid_destinations(self):
        articles = self.articles
        from edition import render_article
        pages = {chapter_link(articles, lang, key): render_article(lang, key, a, articles, VERSION)
                 for (lang, key), a in articles.items()}
        name = self.entry.name
        page = pages[name]
        for change, error in [
            (page.replace("<details>", ""), "Language selector"),
            (page.replace(chapter_link(articles, "eu", "manual.lirki"),
                          chapter_link(articles, "eu", "manual.nodes")), "Translation target"),
            (page + "\n# Lirki", "Repeated title"),
            (page.rsplit("---", 1)[0].split("**Temas relacionados")[0], "Task footer"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                validate_output(articles, pages | {name: change})
        with self.assertRaisesRegex(ValueError, "Unresolved page"):
            validate_navigation({"Home.md": "[A](absent.md)", "_Sidebar.md": ""}, {})

    def test_localised_media(self):
        from edition import description_parts, image_path, RAW
        for locale in LABELS:
            pi = self.pages[chapter_link(self.articles, locale, "installation.raspberry-pi")]
            self.assertIn(RAW + image_path("installation", locale, "screen", "installation-imager-os"), pi)
            self.assertNotIn("imager-os-mobile", pi)
            heltec = self.pages[chapter_link(self.articles, locale, "setup.code")]
            self.assertIn(f"screens/{locale}/setup-heltec-mobile.png", heltec)
            self.assertIn("![", heltec)
        with self.assertRaisesRegex(ValueError, "Unsupported Imager"):
            image_path("setup", "en", "screen", "installation-imager-os")
        for text in ["Text | ", " | Alt", "Text | <a>", "Text | Alt | Extra"]:
            with self.assertRaisesRegex(ValueError, "Invalid caption"):
                description_parts(text)

    def test_protected_disclosure(self):
        path = self.wiki / chapter_link(self.articles, "es", "installation.raspberry-pi")
        page = path.read_text("utf-8")
        for change in [page.replace("</details>\n\n##", "</summary>\n\n##", 1),
                       page.replace("SHA256SUMS.sig", "another.sig", 1),
                       page.replace("microSD", "microSD\n", 1)]:
            self.assertNotEqual(change, page)
            with substitute(path, change), self.assertRaises(ValueError):
                self.compare("bad-disclosure")
        self.assertFalse((self.work / "bad-disclosure").exists())

    def test_language_scope(self):
        other = self.wiki / chapter_link(self.articles, "en", "manual.lirki")
        with (
            substitute(self.entry, self.entry.read_text("utf-8") + " "),
            substitute(other, other.read_text("utf-8") + " "),
            self.assertRaisesRegex(ValueError, "only one locale"),
        ):
            self.compare("mixed", kind="language")
        self.assertFalse((self.work / "mixed").exists())

    def test_roundtrip(self):
        self.assertEqual(self.initial["articles"], 287)
        self.assertEqual(self.initial["pages"], 316)
        self.assertGreaterEqual(self.initial["assets"], 326)
        self.assertEqual(hashes(self.wiki), self.manifest["wiki"])
        result = self.compare("same", base=self.wiki)
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(hashes(SOURCE), hashes(self.work / "same/docs/help"))
        self.assertEqual((self.work / "same/changes.diff").stat().st_size, 0)
        self.assertEqual((self.work / "same/manifest.json").read_bytes(), self.base.read_bytes())

    def test_all_articles_and_release_links(self):
        articles, pages, _ = edition(SOURCE, VERSION)
        for (locale, key), article in articles.items():
            name = chapter_link(articles, locale, key)
            page = pages[name]
            with self.subTest(page=name):
                self.assertNotIn("](/?", page)
                if key in {"installation.raspberry-pi", "installation.platform", "installation.compose"}:
                    self.assertIn(RELEASES, page)
                lines = (SOURCE / article["source"]).read_text("utf-8").split("\n")
                original = lines.copy()
                import_article(articles, locale, article, page, page, lines, "language")
                self.assertEqual(lines, original)

    def test_language_edit_and_replay(self):
        before = self.entry.read_text("utf-8")
        with substitute(self.entry, before.replace("Abre **Lirki**", "Consulta **Lirki**", 1)):
            self.compare("language", kind="language")
            out = self.work / "language"
            report = json.loads((out / "report.json").read_text("utf-8"))
            self.assertEqual(report["files"], ["manual/es.md"])
            self.assertEqual(report["changes"][0]["translations"], [])
            original = (SOURCE / "manual/es.md").read_text("utf-8")
            self.assertEqual(
                (out / "docs/help/manual/es.md").read_text("utf-8"),
                "Consulta **Lirki**".join(original.rsplit("Abre **Lirki**", 1)),
            )
            self.assertIn("Consulta **Lirki**", (out / "changes.diff").read_text("utf-8"))
            result = self.compare("replay", source=out / "docs/help", base=out / "manifest.json")
            self.assertEqual(result["status"], "unchanged")
            with self.assertRaisesRegex(ValueError, "baseline"):
                self.compare("stale", source=out / "docs/help")
            self.assertFalse((self.work / "stale").exists())

    def test_procedure_impact(self):
        before = self.entry.read_text("utf-8")
        with substitute(self.entry, before.replace("**Lirki**", "primero **Lirki**", 1)):
            result = self.compare("procedure")
            self.assertEqual(result["status"], "pending-review")
            report = json.loads((self.work / "procedure/report.json").read_text("utf-8"))
            edit = report["changes"][0]
            articles, _, _ = edition(SOURCE, VERSION)
            self.assertEqual(
                set(edit["translations"]),
                {chapter_link(articles, loc, edit["id"]) for loc in LABELS if loc != "es"},
            )
            self.assertTrue(edit["related"])
            self.assertIn("screens/eu/manual-lirki-mobile.png", edit["resources"])

    def test_rename_and_delete(self):
        renamed = self.entry.with_name("renamed.md")
        self.entry.rename(renamed)
        try:
            with self.assertRaisesRegex(ValueError, "Missing 1, added 1"):
                verify_tree(self.wiki, self.manifest["wiki"], set())
            hidden = renamed.read_bytes()
            renamed.unlink()
            with self.assertRaisesRegex(ValueError, "Missing 1, added 0"):
                verify_tree(self.wiki, self.manifest["wiki"], set())
            renamed.write_bytes(hidden)
        finally:
            renamed.rename(self.entry)

    def test_reject_links_and_unknown_content(self):
        with tempfile.TemporaryDirectory(dir=self.work) as path:
            root = Path(path)
            link = root / "foreign"
            for target in [self.entry, self.wiki, root / "missing"]:
                link.symlink_to(target)
                with self.assertRaises(ValueError):
                    inventory(root)
                link.unlink()
            link.write_text("unknown", "utf-8")
            with self.assertRaises(ValueError):
                verify_tree(root, {}, set())

    def test_changed_picture_blocked(self):
        image = self.wiki / "screens/es/manual-lirki.png"
        with substitute(image, "invalid"), self.assertRaisesRegex(ValueError, "protected file"):
            verify_tree(self.wiki, self.manifest["wiki"], {self.entry.name})

    def test_reject_unsafe_edits(self):
        raw = "1. Consulta el [manual](/?screen=help)."
        shown = "1. Consulta el **manual**."
        for item in [
            "<script>",
            "![texto](file:///invalid)",
            "[texto](/invalid)",
            "javascript:void(0)",
            "https://example.invalid",
            "../../invalid",
            "~~~",
            "{{variable}}",
            "[[page]]",
            "\x00",
            "\u202e",
            "token=" + "x" * 12,
        ]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                restore_line(raw, shown, shown + " " + item, "procedure")
        with self.assertRaises(ValueError):
            restore_line(raw, shown, "2." + shown[2:], "procedure")
        with self.assertRaises(ValueError):
            restore_line(raw, shown, shown + " 12", "language")

    def test_invalid_page_leaves_no_candidate(self):
        before = self.entry.read_text("utf-8")
        with (
            substitute(self.entry, before.replace("**Lirki**", "<b>Lirki</b>", 1)),
            self.assertRaises(ValueError),
        ):
            self.compare("unsafe")
        self.assertFalse((self.work / "unsafe").exists())
        with self.assertRaises(ValueError):
            self.compare("export")
        self.assertEqual(hashes(self.wiki), self.manifest["wiki"])

    def test_code_and_navigation_protected(self):
        path = self.wiki / chapter_link(self.articles, "es", "installation.compose")
        page = path.read_text("utf-8")
        for change in [page.replace("docker --version", "false", 1), page.replace(WIKI, "https://example.invalid/", 1)]:
            self.assertNotEqual(change, page)
            with substitute(path, change), self.assertRaises(ValueError):
                self.compare("modified")
        self.assertFalse((self.work / "modified").exists())


if __name__ == "__main__":
    unittest.main()
