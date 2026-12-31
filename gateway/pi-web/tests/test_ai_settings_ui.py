"""Configuración de proveedor, credenciales y permisos del visor vigente."""
import unittest
from pathlib import Path

PI_WEB = Path(__file__).resolve().parents[1]
GATEWAY = PI_WEB.parent


class AiSettingsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (PI_WEB / "assistant_api.py").read_text(encoding="utf-8")
        cls.setter = (GATEWAY / "pi-service" / "set_ai.sh").read_text(
            encoding="utf-8")
        cls.installer = (GATEWAY / "pi-service" / "installer" / "lib"
                         / "web.sh").read_text(encoding="utf-8")
        cls.helper_installer = (GATEWAY / "pi-service" / "install_web_helpers.sh").read_text(encoding="utf-8")

    def test_provider_screen_uses_authenticated_v2_api(self):
        interface = PI_WEB / "frontend/src/interface"
        provider = (interface / "provider.ts").read_text(encoding="utf-8")
        self.assertIn("const endpoint = '/api/ai/provider'", provider)
        self.assertIn("gatewayPost<ProviderState>(endpoint,", provider)
        self.assertIn("api_key: key", provider)
        for relative in ("settings/Assistant43.jsx", "controls/review/assistant-provider.jsx"):
            with self.subTest(form=relative):
                form = (interface / relative).read_text(encoding="utf-8")
                self.assertIn("await saveProvider(", form)
                self.assertIn('type="password"', form)
                self.assertIn('autoComplete="new-password"', form)
                self.assertIn("setKey('')", form)
                for storage in ("localStorage", "sessionStorage"):
                    self.assertNotIn(storage, form)
                    self.assertNotIn(storage, provider)
        service = (PI_WEB/"web_service.py").read_text()
        self.assertIn("app.include_router(assistant_api.router, dependencies=[Depends(require_auth)])", service)

    def test_check_and_persist_use_only_the_operational_setter(self):
        source = (PI_WEB/"assistant_api.py").read_text()
        self.assertLess(source.index("test_provider_connection(config, key"), source.index("self.persist(config, key)"))
        self.assertIn('if not security["security_ready"]',source)
        self.assertIn("credential_configured",source)
        setter = (PI_WEB.parent/"pi-service/set_ai.sh").read_text()
        for name in ("MODULINKR_AI_PROVIDER","MODULINKR_AI_MODEL","MODULINKR_AI_BASE_URL","MODULINKR_AI_API_KEY_B64","MODULINKR_AI_VERIFIED_SHA256"):
            self.assertIn(name,setter)

    def test_privileged_writer_has_a_closed_allowlist(self):
        for key in (
            "MODULINKR_AI_PROVIDER",
            "MODULINKR_AI_MODEL",
            "MODULINKR_AI_BASE_URL",
            "MODULINKR_AI_API_KEY_B64",
            "MODULINKR_AI_VERIFIED_SHA256",
        ):
            self.assertIn(key, self.setter)
        self.assertIn('subprocess.run(["sudo", "-n", str(SET_AI_SH)], input=', self.api)
        self.assertIn('/usr/local/libexec/modulinkr-web/set_ai.sh', self.api)
        self.assertIn('set_db.sh set_ai.sh get_net.sh', self.helper_installer)
        self.assertIn('NOPASSWD:NOSETENV', self.helper_installer)
        self.assertIn("MODULINKR_AI_VERIFIED_SHA256", self.installer)


if __name__ == "__main__":
    unittest.main()
