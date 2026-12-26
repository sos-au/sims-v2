from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROOT_COMPOSE = ROOT / "docker-compose.yml"
COMPOSE = ROOT / "deploy" / "compose.yml"
CADDYFILE = ROOT / "deploy" / "Caddyfile"
CADDY_DOCKERFILE = ROOT / "deploy" / "caddy" / "Dockerfile"
ENV_EXAMPLE = ROOT / "deploy" / ".env.example"
FRONTEND_DOCKERFILE = ROOT / "apps" / "frontend" / "Dockerfile"
MDNS_COMPOSE = COMPOSE
SYSTEMD = ROOT / "deploy" / "systemd"
TOUR_EOI_SETTINGS = {
    "TOUR_EOI_API_URL": "",
    "TOUR_EOI_API_KEY": "",
    "TOUR_EOI_SYNC_ENABLED": "false",
    "TOUR_EOI_INTERVAL_MINUTES": "180",
    "TOUR_EOI_LOCATION_CENTRES": "",
    "TOUR_EOI_INCLUDE_GUESTS": "false",
    "TOUR_EOI_LOCATION": "melbourne",
    "TOUR_EOI_CENTRE_CODE": "MEL",
}


class DeploymentConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compose = COMPOSE.read_text(encoding="utf-8")
        cls.caddy = CADDYFILE.read_text(encoding="utf-8")
        cls.caddy_dockerfile = CADDY_DOCKERFILE.read_text(encoding="utf-8")
        cls.env_example = ENV_EXAMPLE.read_text(encoding="utf-8")
        cls.frontend_dockerfile = FRONTEND_DOCKERFILE.read_text(encoding="utf-8")

    def test_frontend_build_uses_frontend_and_contract_contexts(self) -> None:
        frontend = self.compose.split("\n  frontend:\n", 1)[1].split(
            "\n  backend:\n", 1
        )[0]
        self.assertIn("context: ../apps/frontend", frontend)
        self.assertIn("api_contracts: ../packages/api-contracts", frontend)
        self.assertIn(
            "NEXT_PUBLIC_APP_ORIGIN: https://${SIMS_CANONICAL_HOST:?Set SIMS_CANONICAL_HOST}",
            frontend,
        )
        self.assertIn("ARG NEXT_PUBLIC_APP_ORIGIN", self.frontend_dockerfile)
        self.assertIn(
            "NEXT_PUBLIC_APP_ORIGIN=${NEXT_PUBLIC_APP_ORIGIN}", self.frontend_dockerfile
        )


    def test_canonical_caddy_site_uses_dns01_and_routes_api_first(self) -> None:
        self.assertIn("email {$SIMS_ACME_EMAIL}", self.caddy)
        self.assertIn("acme_ca {$SIMS_ACME_CA}", self.caddy)
        self.assertIn("acme_dns cloudflare {env.CLOUDFLARE_API_TOKEN}", self.caddy)
        canonical = self.caddy.split("https://{$SIMS_CANONICAL_HOST} {", 1)[1]
        self.assertIn(
            "\ttls {\n\t\tresolvers 1.1.1.1 8.8.8.8\n\t}", canonical
        )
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
        backup = self.compose.split("  backup:\n", 1)[1].split("\nnetworks:\n", 1)[0]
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
        self.assertNotEqual(secret, "replace-with-a-unique-32-character-secret")
        self.assertIn(
            "SECRET_KEY: ${SIMS_SECRET_KEY:?Set SIMS_SECRET_KEY}", self.compose
        )

    def test_only_backend_receives_application_secret(self) -> None:
        # The secret now protects only the saved Tour EOI feed key.
        backend = self.compose.split("\n  backend:\n", 1)[1].split("\n  migrate:\n", 1)[0]
        self.assertEqual(self.compose.count("${SIMS_SECRET_KEY"), 1)
        self.assertIn("      SECRET_KEY: ${SIMS_SECRET_KEY:?Set SIMS_SECRET_KEY}\n", backend)

    def test_avahi_privilege_drop_capabilities_are_available(self) -> None:
        mdns = self.compose.split("  legacy-mdns:\n", 1)[1].split("  frontend:\n", 1)[0]
        for capability in ("NET_RAW", "SETUID", "SETGID", "SETPCAP"):
            self.assertIn(f"      - {capability}", mdns)
        self.assertIn("no-new-privileges:true", mdns)

    def test_production_migration_service_uses_current_data_and_head(self) -> None:
        migrate = self.compose.split("  migrate:\n", 1)[1].split("  backup:\n", 1)[0]
        self.assertIn("      - maintenance", migrate)
        self.assertIn("DB_URL: sqlite:////data/database.sqlite", migrate)
        self.assertIn("      - type: bind", migrate)
        self.assertIn(
            "        source: ${SIMS_DATA_DIR:?Set SIMS_DATA_DIR}/current",
            migrate,
        )
        self.assertIn("        target: /data", migrate)
        self.assertIn("python", migrate)
        self.assertIn("alembic", migrate)
        self.assertIn("upgrade", migrate)
        self.assertIn("head", migrate)
        self.assertIn("network_mode: none", migrate)
        self.assertIn('restart: "no"', migrate)

    def test_production_services_use_health_gated_startup(self) -> None:
        caddy = self.compose.split("  caddy:\n", 1)[1].split("  legacy-mdns:\n", 1)[0]
        frontend = self.compose.split("\n  frontend:\n", 1)[1].split(
            "\n  backend:\n", 1
        )[0]
        for service in (caddy, frontend):
            self.assertIn("depends_on:", service)
            self.assertIn("condition: service_healthy", service)

    def test_production_configuration_has_no_release_schema_setting(self) -> None:
        self.assertNotIn("SIMS_SCHEMA_REVISION", self.compose)
        self.assertNotIn("SIMS_SCHEMA_REVISION", self.env_example)

    def test_tour_eoi_settings_reach_backend_as_optional_defaults(self) -> None:
        backend = self.compose.split("\n  backend:\n", 1)[1].split(
            "\n  migrate:\n", 1
        )[0]
        for setting, default in TOUR_EOI_SETTINGS.items():
            self.assertIn(
                f"      {setting}: ${{SIMS_{setting}:-{default}}}\n", backend
            )
        self.assertNotIn("SIMS_TOUR_EOI_API_URL:?", self.compose)
        self.assertNotIn("SIMS_TOUR_EOI_API_KEY:?", self.compose)

    def test_tour_eoi_settings_stay_out_of_one_shot_services(self) -> None:
        migrate = self.compose.split("  migrate:\n", 1)[1].split("  backup:\n", 1)[0]
        backup = self.compose.split("  backup:\n", 1)[1].split("\nnetworks:\n", 1)[0]
        for service in (migrate, backup):
            self.assertNotIn("TOUR_EOI", service)

    def test_tour_eoi_example_leaves_integration_unconfigured(self) -> None:
        values = dict(
            line.split("=", 1)
            for line in self.env_example.splitlines()
            if line.startswith("SIMS_TOUR_EOI_")
        )
        self.assertEqual(
            values,
            {f"SIMS_{key}": value for key, value in TOUR_EOI_SETTINGS.items()},
        )

    def test_tour_eoi_timer_runs_public_command_often_and_catches_up(self) -> None:
        timer = (SYSTEMD / "sims-tour-eoi-sync.timer").read_text(encoding="utf-8")
        service = (SYSTEMD / "sims-tour-eoi-sync.service").read_text(
            encoding="utf-8"
        )
        backup_service = (SYSTEMD / "sims-backup.service").read_text(
            encoding="utf-8"
        )
        for line in (
            "OnCalendar=*:0/15",
            "Persistent=yes",
            "RandomizedDelaySec=60",
            "AccuracySec=1s",
            "Unit=sims-tour-eoi-sync.service",
            "WantedBy=timers.target",
        ):
            self.assertIn(f"{line}\n", timer)
        self.assertIn("Type=oneshot\n", service)
        self.assertIn("ExecStart=/opt/sims/deploy/simsctl tour-eoi-sync\n", service)
        self.assertNotIn("--force", service)
        # A tick stands down when the operator lock is busy; it never waits.
        self.assertNotIn("SIMSCTL_LOCK_WAIT", service)
        # The timer alone schedules the sync; enabling the service must not
        # add a boot-time run.
        self.assertNotIn("[Install]", service)
        for directive in (
            "Requires=docker.service",
            "NoNewPrivileges=yes",
            "PrivateTmp=yes",
            "ProtectSystem=full",
            "ProtectHome=yes",
            "ReadWritePaths=",
        ):
            line = next(
                line for line in backup_service.splitlines() if line.startswith(directive)
            )
            self.assertIn(f"{line}\n", service)

    def test_unattended_backup_waits_out_a_short_operation(self) -> None:
        backup_service = (SYSTEMD / "sims-backup.service").read_text(
            encoding="utf-8"
        )
        service_section = backup_service.split("[Service]\n", 1)[1].split(
            "\n[", 1
        )[0]
        # A tour EOI sync tick that holds the operator lock must delay the
        # nightly backup, not fail it.
        self.assertIn("Environment=SIMSCTL_LOCK_WAIT=600\n", service_section)
        self.assertIn("ExecStart=/opt/sims/deploy/simsctl backup\n", service_section)
        # The wait covers a whole sync run, which systemd stops after 10 minutes.
        sync_service = (SYSTEMD / "sims-tour-eoi-sync.service").read_text(
            encoding="utf-8"
        )
        self.assertIn("TimeoutStartSec=10min\n", sync_service)

    def test_developer_compose_remains_a_distinct_stack(self) -> None:
        developer = ROOT_COMPOSE.read_text(encoding="utf-8")
        self.assertNotIn("SIMS_CANONICAL_HOST", developer)
        self.assertNotIn("CLOUDFLARE_API_TOKEN", developer)
        self.assertIn("seed demo", developer)


if __name__ == "__main__":
    unittest.main()
