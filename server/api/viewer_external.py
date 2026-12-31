"""Recoge una hoja externa o solicita a ACME la firma de la CSR del visor."""

from pathlib import Path
import stat
import subprocess
import tempfile
import threading

from .errors import ApiError
from .identities import valid_uid
from .viewer_issuer import ViewerCertificate

CONFIG_DIRECTORY = Path('/etc/modulinkr/viewer-certificates')
CERTBOT = '/usr/bin/certbot'
MAX_PEM_BYTES = 32768
RESERVED_SUFFIXES = ('.local', '.localhost', '.test', '.invalid', '.example', '.onion')


def _regular_file(path, *, owner, maximum):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_mode & 0o022
            or not 0 < info.st_size <= maximum):
        raise ValueError('viewer_external_file_invalid')
    return path


def _issued_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_PEM_BYTES:
        raise ValueError('viewer_external_response_invalid')
    return path.read_text(encoding='ascii')


class ExternalViewerIssuer:
    def __init__(self, settings, *, directory=CONFIG_DIRECTORY, owner=0, run=subprocess.run):
        self.directory = Path(directory)
        self.work = Path(settings.registry_path).parent / 'viewer-acme'
        self.owner = owner
        self.run = run
        self.lock = threading.Lock()

    def _deployment(self, deployment_id):
        if not valid_uid(deployment_id):
            raise ApiError(400, 'viewer_deployment_invalid')
        path = self.directory / deployment_id
        for directory in (self.directory, path):
            info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != self.owner or info.st_mode & 0o022:
                raise ValueError('viewer_external_directory_invalid')
        return path

    def issue(self, request_id, csr_pem, policy):
        if policy.mode == 'organization':
            return self._organization(policy)
        if policy.mode == 'public_acme':
            with self.lock:
                return self._acme(csr_pem, policy)
        raise ApiError(400, 'viewer_certificate_mode_invalid')

    def _organization(self, policy):
        try:
            directory = self._deployment(policy.deployment_id)
            leaf = _regular_file(directory / 'organization-chain.pem', owner=self.owner, maximum=MAX_PEM_BYTES)
            root = directory / 'organization-root.pem'
            trust = (_regular_file(root, owner=self.owner, maximum=MAX_PEM_BYTES).read_text(encoding='ascii')
                     if root.exists() or root.is_symlink() else None)
            return ViewerCertificate(leaf.read_text(encoding='ascii'), trust)
        except FileNotFoundError:
            raise ApiError(409, 'viewer_organization_certificate_pending') from None
        except (OSError, ValueError):
            raise ApiError(503, 'viewer_organization_material_unavailable') from None

    def _acme(self, csr_pem, policy):
        if (policy.ip_addresses or not policy.dns_names or
                any('.' not in name or name.endswith(RESERVED_SUFFIXES) for name in policy.dns_names)):
            raise ApiError(409, 'viewer_acme_public_dns_required')
        try:
            directory = self._deployment(policy.deployment_id)
            config = _regular_file(directory / 'certbot.ini', owner=self.owner, maximum=8192)
            self.work.mkdir(mode=0o700, exist_ok=True)
            if self.work.is_symlink() or self.work.stat().st_mode & 0o077:
                raise ValueError('viewer_acme_workspace_invalid')
            with tempfile.TemporaryDirectory(prefix='request-', dir=self.work) as temporary:
                request = Path(temporary)
                csr = request / 'viewer.csr'
                csr.write_text(csr_pem, encoding='ascii')
                chain = request / 'fullchain.pem'
                result = self.run([
                    CERTBOT, 'certonly', '--non-interactive', '--preferred-challenges', 'dns',
                    '--config', str(config), '--csr', str(csr),
                    '--cert-path', str(request / 'leaf.pem'), '--chain-path', str(request / 'chain.pem'),
                    '--fullchain-path', str(chain), '--config-dir', str(self.work / 'accounts'),
                    '--work-dir', str(self.work / 'work'), '--logs-dir', str(self.work / 'logs'),
                ], capture_output=True, timeout=100, check=False)
                if result.returncode:
                    raise ApiError(503, 'viewer_acme_issuance_failed')
                return ViewerCertificate(_issued_file(chain), None)
        except FileNotFoundError:
            raise ApiError(503, 'viewer_acme_provider_unconfigured') from None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise ApiError(503, 'viewer_acme_issuance_failed') from None
