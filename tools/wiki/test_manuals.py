"""Pruebas locales sobre los manuales de la versión en curso."""

import json
import re
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from edition import BOOKS, LABELS, RELEASES, chapter_link, edition, inventory, page_name, sha
from manuals import run
from review import chapters, import_article, restore_line, verify_tree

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
        cls.entry = cls.wiki / page_name("es", "manual")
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
        with self.assertRaisesRegex(ValueError, "Version or index"):
            edition(source, version)
        for file in [source / "README.md", *(source / "index").glob("*.md")]:
            file.write_text(file.read_text("utf-8").replace(VERSION, version), "utf-8")
        _, pages, manifest = edition(source, version)
        self.assertIn(page_name("es", "manual"), pages)
        self.assertNotEqual(manifest["edition"], self.initial["edition"])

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
                intro, *parts = chapters(pages[name])
                self.assertIn(labels["contents"], intro)
                self.assertEqual(intro.count("](#"), len(parts))
                self.assertEqual(len(parts), len(BOOKS[book]))
        with substitute(self.wiki / "_Sidebar.md", "x"), self.assertRaises(ValueError):
            self.compare("bad-menu")

    def test_two_chapters_one_guide(self):
        path = self.wiki / page_name("es", "installation")
        before = path.read_text("utf-8")
        parts = chapters(before)
        for number in [2, 4]:
            rows = parts[number].splitlines(keepends=True)
            index = next(i for i, row in enumerate(rows) if row[0].isalpha() and "](" not in row)
            rows[index] = "Prueba. " + rows[index]
            parts[number] = "".join(rows)
        with substitute(path, "".join(parts)):
            self.compare("two")
            out = self.work / "two"
            report = json.loads((out / "report.json").read_text("utf-8"))
            self.assertEqual(report["files"], ["installation/es.md"])
            self.assertEqual(
                [x["id"] for x in report["changes"]], ["installation.platform", "installation.compose"]
            )
            replay = self.compare("two-replay", source=out / "docs/help", base=out / "manifest.json")
            self.assertEqual(replay["status"], "unchanged")
        for conflict in [before.replace("## 2.", "## 1.", 1), "".join(parts[:-1]), "".join(parts[::-1])]:
            self.assertNotEqual(conflict, before)
            with substitute(path, conflict), self.assertRaises(ValueError):
                self.compare("bad-chapters")

    def test_language_scope(self):
        other = self.wiki / page_name("en", "manual")
        with (
            substitute(self.entry, self.entry.read_text("utf-8") + " "),
            substitute(other, other.read_text("utf-8") + " "),
            self.assertRaisesRegex(ValueError, "only one locale"),
        ):
            self.compare("mixed", kind="language")
        self.assertFalse((self.work / "mixed").exists())

    def test_roundtrip(self):
        self.assertEqual(self.initial["articles"], 280)
        self.assertEqual(self.initial["pages"], 22)
        self.assertEqual(self.initial["assets"], 326)
        self.assertEqual(hashes(self.wiki), self.manifest["wiki"])
        result = self.compare("same", base=self.wiki)
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(hashes(SOURCE), hashes(self.work / "same/docs/help"))
        self.assertEqual((self.work / "same/changes.diff").stat().st_size, 0)
        self.assertEqual((self.work / "same/manifest.json").read_bytes(), self.base.read_bytes())

    def test_all_articles_and_release_links(self):
        articles, pages, _ = edition(SOURCE, VERSION)
        for (locale, key), article in articles.items():
            name = page_name(locale, article["book"])
            page = chapters(pages[name])[article["number"]]
            with self.subTest(page=name):
                self.assertNotIn("](/?", page)
                if key == "installation.requirements":
                    self.assertIn(RELEASES, page)
                lines = (SOURCE / article["source"]).read_text("utf-8").split("\n")
                original = lines.copy()
                import_article(articles, locale, article, page, page, lines, "language")
                self.assertEqual(lines, original)

    def test_language_edit_and_replay(self):
        before = self.entry.read_text("utf-8")
        with substitute(self.entry, before.replace("**Lirki**", "también **Lirki**", 1)):
            self.compare("language", kind="language")
            out = self.work / "language"
            report = json.loads((out / "report.json").read_text("utf-8"))
            self.assertEqual(report["files"], ["manual/es.md"])
            self.assertEqual(report["changes"][0]["translations"], [])
            original = (SOURCE / "manual/es.md").read_text("utf-8")
            self.assertEqual(
                (out / "docs/help/manual/es.md").read_text("utf-8"),
                original.replace("**Lirki**", "también **Lirki**", 1),
            )
            self.assertIn("section=ai", (out / "changes.diff").read_text("utf-8"))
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
        path = self.wiki / page_name("es", "installation")
        page = path.read_text("utf-8")
        for change in [page.replace("docker --version", "false", 1), page.replace("Home)", "Other)", 1)]:
            self.assertNotEqual(change, page)
            with substitute(path, change), self.assertRaises(ValueError):
                self.compare("modified")
        self.assertFalse((self.work / "modified").exists())


if __name__ == "__main__":
    unittest.main()
