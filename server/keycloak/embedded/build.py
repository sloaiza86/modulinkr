"""Compila la extensión contra los JAR de la distribución nativa fijada."""
from pathlib import Path
import argparse
import json
import shutil
import subprocess


SOURCE = Path(__file__).resolve().parent


def build(java_home, keycloak_home, output):
    release = json.loads(SOURCE.parent.joinpath('release.json').read_text())
    if keycloak_home.name != 'keycloak-' + release['version']:
        raise ValueError('embedded_keycloak_version_mismatch')
    output.mkdir(parents=True, exist_ok=True)
    classes = output / 'classes'
    if classes.exists():
        shutil.rmtree(classes)
    classes.mkdir()
    jars = sorted((keycloak_home / 'lib/lib/main').glob('*.jar'))
    subprocess.run([str(java_home / 'bin/javac'), '--release', '21', '-cp', ':'.join(map(str, jars)),
                    '-d', str(classes), *map(str, SOURCE.joinpath('java').rglob('*.java'))], check=True)
    shutil.copytree(SOURCE / 'resources', classes, dirs_exist_ok=True)
    target = output / 'modulinkr-embedded.jar'
    subprocess.run([str(java_home / 'bin/jar'), '--create', '--date=2026-10-31T00:00:00Z', '--file', str(target), '-C', str(classes), '.'], check=True)
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--java-home', type=Path, required=True)
    parser.add_argument('--keycloak-home', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(build(args.java_home, args.keycloak_home, args.output))
