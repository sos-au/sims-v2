from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "compose.yml"
CADDYFILE = ROOT / "deploy" / "Caddyfile"
CADDY_DOCKERFILE = ROOT / "deploy" / "caddy" / "Dockerfile"
ENV_EXAMPLE = ROOT / "deploy" / ".env.example"
FRONTEND_DOCKERFILE = ROOT / "apps" / "frontend" / "Dockerfile"
MDNS_COMPOSE = COMPOSE


class DeploymentConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compose = COMPOSE.read_text(encoding="utf-8")
        cls.caddy = CADDYFILE.read_text(encoding="utf-8")
        cls.caddy_dockerfile = CADDY_DOCKERFILE.read_text(encoding="utf-8")
        cls.env_example = ENV_EXAMPLE.read_text(encoding="utf-8")
        cls.frontend_dockerfile = FRONTEND_DOCKERFILE.read_text(encoding="utf-8")

    def test_frontend_build_uses_frontend_and_contract_contexts(self) -> None:
        frontend = self.compose.split("  frontend:\n", 1)[1].split(
            "  backend:\n", 1
        )[0]
        self.assertIn("context: ../apps/frontend", frontend)
        self.assertIn("api_contracts: ../packages/api-contracts", frontend)
        self.assertIn(
            "NEXT_PUBLIC_APP_ORIGIN: https://${SIMS_CANONICAL_HOST:?Set SIMS_CANONICAL_HOST}",
            frontend,
        )
        self.assertIn("ARG NEXT_PUBLIC_APP_ORIGIN", self.frontend_dockerfile)
        self.assertIn("NEXT_PUBLIC_APP_ORIGIN=${NEXT_PUBLIC_APP_ORIGIN}", self.frontend_dockerfile)

    def test_canonical_caddy_site_uses_dns01_and_routes_api_first(self) -> None:
        self.assertIn("email {$SIMS_ACME_EMAIL}", self.caddy)
        self.assertIn("acme_ca {$SIMS_ACME_CA}", self.caddy)
        self.assertIn(
            "acme_dns cloudflare {env.CLOUDFLARE_API_TOKEN}", self.caddy
        )
        canonical = self.caddy.split("https://{$SIMS_CANONICAL_HOST} {", 1)[1]
        self.assertIn("@api path /api/*", canonical)
        self.assertLess(
            canonical.index("reverse_proxy backend:8000"),
            canonical.index("reverse_proxy frontend:3000"),
        )
        self.assertIn('Referrer-Policy "no-referrer"', canonical)
        self.assertIn('header @checkIn Cache-Control "no-store"', canonical)

    def test_certificate_storage_mode_selects_matching_volume_names(self) -> None:
        self.assertIn(
            "caddy_${SIMS_ACME_STORAGE_MODE:?Set SIMS_ACME_STORAGE_MODE}_data:/data",
            self.compose,
        )
        self.assertIn(
            "caddy_${SIMS_ACME_STORAGE_MODE:?Set SIMS_ACME_STORAGE_MODE}_config:/config",
            self.compose,
        )
        self.assertIn("caddy_staging_data:", self.compose)
        self.assertIn("caddy_staging_config:", self.compose)
        self.assertIn("caddy_production_data:", self.compose)
        self.assertIn("caddy_production_config:", self.compose)
        self.assertIn("SIMS_ACME_STORAGE_MODE=production", self.env_example)
        self.assertIn(
            "SIMS_ACME_CA=https://acme-v02.api.letsencrypt.org/directory",
            self.env_example,
        )

    def test_backup_current_database_mount_allows_sqlite_checkpoint(self) -> None:
        backup = self.compose.split("  backup:\n", 1)[1].split(
            "\nnetworks:\n", 1
        )[0]
        self.assertIn(
            "      - ${SIMS_DATA_DIR:?Set SIMS_DATA_DIR}/current:/data:rw",
            backup,
        )

    def test_production_example_secret_is_not_validator_accepted(self) -> None:
        secret = next(
            line.split("=", 1)[1]
            for line in self.env_example.splitlines()
            if line.startswith("SIMS_SECRET_KEY=")
        )
        self.assertLess(len(secret), 32)
        self.assertNotEqual(
            secret, "replace-with-a-unique-32-character-secret"
        )
        self.assertIn("SECRET_KEY: ${SIMS_SECRET_KEY:?Set SIMS_SECRET_KEY}", self.compose)

    def test_avahi_privilege_drop_capabilities_are_available(self) -> None:
        mdns = self.compose.split("  legacy-mdns:\n", 1)[1].split(
            "  frontend:\n", 1
        )[0]
        for capability in ("NET_RAW", "SETUID", "SETGID", "SETPCAP"):
            self.assertIn(f"      - {capability}", mdns)
        self.assertIn("no-new-privileges:true", mdns)


if __name__ == "__main__":
    unittest.main()
