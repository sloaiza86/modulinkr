"""Configuración del nodo con credenciales sintéticas para las pruebas locales."""
import json
from pathlib import Path


def example(node_id=1, deployment_id=None):
    source = Path(__file__).resolve().parents[3] / 'nodo/tests/fixtures/sensor.json'
    config = json.loads(source.read_text())
    config['node']['id'] = node_id
    config['transport']['lora']['security']['key'] = 'a5' * 16
    if deployment_id:
        config['node']['deployment_id'] = deployment_id
    return config


def encode(config, length=None):
    def compact():
        return json.dumps(config, ensure_ascii=False, separators=(',', ':'))

    if length:
        config['node']['description'] = 'á'
        config['node']['description'] += 'x' * (length - len(compact().encode()))
        assert len(compact().encode()) == length
    return compact()
