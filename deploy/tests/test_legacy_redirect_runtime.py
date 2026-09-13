from __future__ import annotations

import http.client
import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CADDYFILE = ROOT / "deploy" / "Caddyfile"
IMAGE = os.environ.get("SIMS_CADDY_RUNTIME_IMAGE", "sims-caddy:2.11.4-cloudflare")
LEGACY_HOST = "sims.sots.local"
CANONICAL_HOST = "test-mel-sims.sosau.org"
TOKEN = "A" * 28

PADDED_TOKEN = "A" * 26 + "=="


class CaddyLegacyRedirectRuntimeTests(unittest.TestCase):
    container: str
    port: int

    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("docker") is None:
            raise RuntimeError("docker is required for Caddy runtime tests")

        image = subprocess.run(
            ["docker", "image", "inspect", IMAGE],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if image.returncode != 0:
            raise RuntimeError(f"Caddy runtime image is unavailable: {IMAGE}")

        cls.container = f"sims-caddy-legacy-test-{os.getpid()}"
        command = [
            "docker",
            "run",
            "--detach",
            "--rm",
            "--name",
            cls.container,
            "--publish",
            "127.0.0.1::80",
            "--env",
            "SIMS_ACME_EMAIL=ops@example.com",
            "--env",
            "SIMS_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory",
            "--env",
            "CLOUDFLARE_API_TOKEN=" + "A" * 40,
            "--env",
            f"SIMS_LEGACY_HOST={LEGACY_HOST}",
            "--env",
            f"SIMS_CANONICAL_HOST={CANONICAL_HOST}",
            "--volume",
            f"{CADDYFILE}:/etc/caddy/Caddyfile:ro",
            IMAGE,
            "caddy",
            "run",
            "--config",
            "/etc/caddy/Caddyfile",
            "--adapter",
            "caddyfile",
        ]
        try:
            subprocess.run(
                command, check=True, capture_output=True, text=True, timeout=20
            )
            port = subprocess.run(
                ["docker", "port", cls.container, "80/tcp"],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            cls.port = int(port.stdout.strip().rsplit(":", 1)[1])
            cls._wait_until_ready()
        except Exception:
            cls._remove_container()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls._remove_container()

    @classmethod
    def _remove_container(cls) -> None:
        if not getattr(cls, "container", ""):
            return
        subprocess.run(
            ["docker", "rm", "--force", cls.container],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    @classmethod
    def _request(
        cls,
        method: str,
        target: str,
        body: bytes | None = None,
        *,
        host: str = LEGACY_HOST,
    ) -> tuple[int, dict[str, str]]:
        connection = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=5)
        try:
            connection.request(
                method,
                target,
                body=body,
                headers={"Host": host},
            )
            response = connection.getresponse()
            headers = {key: value for key, value in response.getheaders()}
            response.read()
            return response.status, headers
        finally:
            connection.close()

    @classmethod
    def _wait_until_ready(cls) -> None:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                cls._request("GET", "/")
                return
            except OSError:
                time.sleep(0.2)
        raise AssertionError("Caddy did not accept HTTP requests within 20 seconds")

    def assert_redirect(
        self, method: str, target: str, location: str, *, host: str = LEGACY_HOST
    ) -> None:
        status, headers = self._request(method, target, host=host)
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("Location"), location)
        self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_exact_qr_redirects_for_get_and_head(self) -> None:
        cases = (
            (TOKEN, f"/qr_code/{TOKEN}/"),
            (PADDED_TOKEN, f"/qr_code/{PADDED_TOKEN}"),
        )
        for token, target in cases:
            location = f"https://{CANONICAL_HOST}/check-in?token={token}"
            for method in ("GET", "HEAD"):
                with self.subTest(method=method, token=token):
                    self.assert_redirect(method, target, location)

    def test_qr_scope_rejects_encoded_and_malformed_paths(self) -> None:
        targets = (
            "/qr_code/%41AAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "/qr_code%2FAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "/q%72_code/AAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "/qr_code/../foo",
            "/qr_code/%2e%2e/foo",
            "/qr_code/not-valid",
            "/qr_code?x=1",
        )
        for target in targets:
            with self.subTest(target=target):
                status, headers = self._request("GET", target)
                self.assertEqual(status, 404)
                self.assertNotIn("Location", headers)

    def test_non_get_qr_scope_returns_not_found(self) -> None:
        for method in ("POST", "PUT", "DELETE", "OPTIONS"):
            with self.subTest(method=method):
                status, headers = self._request(method, f"/qr_code/{TOKEN}", b"")
                self.assertEqual(status, 404)
                self.assertNotIn("Location", headers)

    def test_other_paths_redirect_with_raw_path_and_query(self) -> None:
        cases = (
            ("/", "https://test-mel-sims.sosau.org/"),
            (
                "/legacy/page?next=%2Fcheck-in",
                "https://test-mel-sims.sosau.org/legacy/page?next=%2Fcheck-in",
            ),
            ("/qr_codefoo", "https://test-mel-sims.sosau.org/qr_codefoo"),
            ("/QR_CODE/foo", "https://test-mel-sims.sosau.org/QR_CODE/foo"),
            (
                f"/foo/../qr_code/{TOKEN}",
                f"https://test-mel-sims.sosau.org/foo/../qr_code/{TOKEN}",
            ),
        )
        for target, location in cases:
            with self.subTest(target=target):
                self.assert_redirect("GET", target, location)

    def test_http_host_scope(self) -> None:
        status, headers = self._request(
            "GET", "/legacy/page", host="unexpected.example"
        )
        self.assertEqual(status, 404)
        self.assertNotIn("Location", headers)

        self.assert_redirect(
            "GET",
            "/legacy/page?next=%2Fcheck-in",
            f"https://{CANONICAL_HOST}/legacy/page?next=%2Fcheck-in",
            host=CANONICAL_HOST,
        )


if __name__ == "__main__":
    unittest.main()
