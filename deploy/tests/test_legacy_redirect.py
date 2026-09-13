from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CADDYFILE = ROOT / "deploy" / "Caddyfile"
LEGACY_PATH = re.compile(r"^/qr_code/([A-Za-z0-9=]{28})/?$")


class LegacyRedirectConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = CADDYFILE.read_text(encoding="utf-8")
        cls.legacy_site = cls.config.split("http://{$SIMS_LEGACY_HOST} {", 1)[1].split(
            "# Canonical HTTP", 1
        )[0]

    def test_raw_legacy_token_matches_and_percent_encoded_token_does_not(self) -> None:
        token = "A" * 28
        self.assertEqual(LEGACY_PATH.fullmatch(f"/qr_code/{token}").group(1), token)
        self.assertEqual(LEGACY_PATH.fullmatch(f"/qr_code/{token}/").group(1), token)
        self.assertIsNone(LEGACY_PATH.fullmatch(f"/qr_code/%41{token[1:]}"))
        self.assertIsNone(LEGACY_PATH.fullmatch(f"/qr_code/{token}A"))
        self.assertIsNone(LEGACY_PATH.fullmatch(f"/qr_code/{token[:27]}"))

        self.assertIn(
            "@encodedLegacyQr expression `{http.request.orig_uri}.matches("
            '"^[^?]*%[^?]*") && {http.request.orig_uri}.matches('
            '"^/(q|%71)(r|%72)(_|%5[fF])'
            '(c|%63)(o|%6[fF])(d|%64)(e|%65)(/|%)")`',
            self.legacy_site,
        )
        self.assertIn(
            "@legacyQrPath expression `{http.request.orig_uri}.matches("
            '"^/qr_code($|[/?%])")`',
            self.legacy_site,
        )
        self.assertIn(
            "method GET HEAD\n\t\tpath_regexp legacyQr ^/qr_code/([A-Za-z0-9=]{28})/?$",
            self.legacy_site,
        )
        self.assertIn(
            '\t}\n\theader Cache-Control "no-store"\n',
            self.legacy_site,
        )
        self.assertIn(
            "path_regexp legacyQr ^/qr_code/([A-Za-z0-9=]{28})/?$\n"
            "\t\texpression `{http.request.orig_uri}.matches("
            '"^/qr_code/[A-Za-z0-9=]{28}/?([?].*)?$")`',
            self.legacy_site,
        )
        self.assertIn(
            "route {\n\t\thandle @encodedLegacyQr {\n\t\t\trespond 404",
            self.legacy_site,
        )
        self.assertIn(
            "handle @legacyQr {\n"
            "\t\t\tredir https://{$SIMS_CANONICAL_HOST}/check-in?"
            "token={re.legacyQr.1} 308",
            self.legacy_site,
        )
        self.assertIn(
            "handle @legacyQrPath {\n"
            "\t\t\trespond 404\n"
            "\t\t}\n"
            "\t\tredir https://{$SIMS_CANONICAL_HOST}{uri} 308",
            self.legacy_site,
        )
        self.assertLess(
            self.legacy_site.index("handle @encodedLegacyQr"),
            self.legacy_site.index("handle @legacyQr"),
        )
        self.assertLess(
            self.legacy_site.index("handle @legacyQr"),
            self.legacy_site.index("handle @legacyQrPath"),
        )
        self.assertLess(
            self.legacy_site.index("handle @legacyQrPath"),
            self.legacy_site.index("redir https://{$SIMS_CANONICAL_HOST}{uri} 308"),
        )
        self.assertIn("respond 404", self.legacy_site)
        self.assertNotIn("reverse_proxy", self.legacy_site)

    def test_legacy_redirect_is_limited_to_safe_methods(self) -> None:
        matcher = self.legacy_site.split("@legacyQr {", 1)[1].split("}", 1)[0]
        self.assertIn("method GET HEAD", matcher)
        allowed_methods = set(matcher.split("method", 1)[1].splitlines()[0].split())
        self.assertEqual(allowed_methods, {"GET", "HEAD"})
        self.assertFalse(allowed_methods & {"POST", "PUT", "DELETE"})

    def test_canonical_http_redirect_is_not_cacheable(self) -> None:
        canonical_http = self.config.split("http://{$SIMS_CANONICAL_HOST} {", 1)[
            1
        ].split("\n}\n\n# Do not route", 1)[0]
        self.assertIn('header Cache-Control "no-store"', canonical_http)

    def test_legacy_and_canonical_access_logs_are_discarded(self) -> None:
        self.assertGreaterEqual(self.config.count("output discard"), 3)
        self.assertNotIn("{http.request.uri}", self.config)
        self.assertNotIn("{http.request.uri.path}", self.config)
        self.assertNotIn("{http.request.uri.query}", self.config)

    def test_http_host_fallback_is_explicit_and_legacy_is_http_only(self) -> None:
        self.assertIn(":80 {", self.config)
        self.assertIn(
            ":80 {\n\tlog {\n\t\toutput discard\n\t}\n\trespond 404", self.config
        )
        self.assertIn("http://{$SIMS_LEGACY_HOST} {", self.config)
        self.assertNotIn("https://sims.sots.local", self.config)
        self.assertNotIn("Strict-Transport-Security", self.config)

    def test_canonical_site_has_security_headers_and_is_the_only_proxy(self) -> None:
        canonical = self.config.split("https://{$SIMS_CANONICAL_HOST} {", 1)[1]
        self.assertIn('Referrer-Policy "no-referrer"', canonical)
        self.assertIn('header @checkIn Cache-Control "no-store"', canonical)
        self.assertEqual(self.config.count("reverse_proxy frontend:3000"), 1)
        self.assertIn("reverse_proxy frontend:3000", canonical)
        self.assertIn("http://{$SIMS_CANONICAL_HOST} {", self.config)


if __name__ == "__main__":
    unittest.main()
