import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class UIStaticTests(unittest.TestCase):
    def test_versions_are_manual_inputs_without_datalists(self):
        html = (ROOT / "app/templates/index.html").read_text()
        self.assertIn('name="rancher_version"', html)
        self.assertIn('name="rke2_version"', html)
        self.assertIn('value="v2.13.5"', html)
        self.assertIn('value="v1.34.7+rke2r1"', html)
        self.assertNotIn("rancher-versions", html)
        self.assertNotIn("rke2-versions", html)

    def test_frontend_no_longer_calls_version_apis(self):
        js = (ROOT / "app/static/app.js").read_text()
        self.assertNotIn("/api/versions/rancher", js)
        self.assertNotIn("/api/versions/rke2", js)
        self.assertNotIn("loadRancherVersions", js)
        self.assertNotIn("loadRke2Versions", js)

    def test_certificate_upload_fields_are_conditionally_hidden(self):
        html = (ROOT / "app/templates/index.html").read_text()
        js = (ROOT / "app/static/app.js").read_text()
        self.assertIn("cert-upload", html)
        self.assertIn("updateCertificateFields", js)
        self.assertIn('value("cert_mode") === "uploaded"', js)

    def test_prime_gc_default_version_is_available_in_frontend(self):
        js = (ROOT / "app/static/app.js").read_text()
        self.assertIn('"prime-gc": "v2.13.5-ent"', js)
        self.assertIn("rancherVersionTouched", js)


if __name__ == "__main__":
    unittest.main()
