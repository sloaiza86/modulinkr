"""Genera la Wiki, una propuesta de actualización o los PDF de los manuales."""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from edition import dump, edition, read_file, require, sha
from review import review


def export(source, version, output):
    articles, pages, manifest = edition(source, version)
    for name, digest in manifest["wiki"].items():
        target = output / "wiki" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        data = pages[name].encode() if name in pages else read_file(source, name)
        require(sha(data) == digest, "Source changed during export")
        target.write_bytes(data)
    (output / "manifest.json").write_text(dump(manifest), "utf-8")
    return {
        "edition": manifest["edition"],
        "articles": len(articles),
        "pages": len(pages.keys() - {"_Sidebar.md"}),
        "assets": len(manifest["wiki"]) - len(pages),
    }


def safe_path(value):
    # Se rechazan enlaces, incluso en los componentes intermedios del argumento.
    require(".." not in value.parts, "Use direct paths")
    absolute = value.absolute()
    for part in [*reversed(absolute.parents), absolute]:
        require(not part.is_symlink(), "Symbolic path not allowed")
    return absolute


def run(args):
    source = safe_path(args.source)
    out = safe_path(args.out)
    inputs = [source]
    if args.action == "review":
        base, wiki = safe_path(args.base), safe_path(args.wiki)
        inputs.extend([base, wiki])
    require(
        not out.exists() and all(path not in out.parents for path in inputs),
        "Use a new, separate output directory",
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        staging = Path(temp) / "result"
        staging.mkdir()
        if args.action == "export":
            result = export(source, args.version, staging)
        elif args.action == "review":
            result = review(source, args.version, base, wiki, args.revision, args.kind, staging)
        else:
            from printable import generate

            result = generate(source, args.version, staging, args.chromium)
        require(not os.path.lexists(out), "Output already exists")
        staging.rename(out)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ["export", "review", "pdf"]:
        cmd = commands.add_parser(name)
        cmd.add_argument("--source", required=True, type=Path)
        cmd.add_argument("--out", required=True, type=Path)
        cmd.add_argument("--version", required=True)
        if name == "review":
            cmd.add_argument("--wiki", required=True, type=Path)
            cmd.add_argument("--revision", required=True)
            cmd.add_argument("--base", required=True, type=Path)
            cmd.add_argument("--kind", choices=("language", "procedure"), default="procedure")
        if name == "pdf":
            cmd.add_argument("--chromium", type=Path)
    try:
        result = run(parser.parse_args())
    except (ValueError, OSError) as exc:
        message = str(exc) if type(exc) is ValueError else type(exc).__name__
        print("Blocked: " + message, file=sys.stderr)
        return 2
    print(dump(result), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
