from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

SCANNER = Path(__file__).resolve().parents[2] / "apps" / "kiosk" / "scanner.py"
WANTED = {"KIOSK_PAGE_LIMIT_SECONDS", "kiosk_check_in_url", "should_return_home"}


def load_scanner_rules() -> SimpleNamespace:
    """Run only the pure helpers: importing the script opens a log file under
    /home/scanner and needs Selenium and pyserial."""
    tree = ast.parse(SCANNER.read_text())
    body: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "urllib.parse":
            body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in WANTED:
            body.append(node)
        elif isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in WANTED for target in node.targets
        ):
            body.append(node)
    namespace: dict[str, object] = {}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(SCANNER), "exec"), namespace)
    missing = WANTED - namespace.keys()
    if missing:
        raise AssertionError(f"scanner.py lacks {sorted(missing)}")
    return SimpleNamespace(**{name: namespace[name] for name in WANTED})


class KioskCheckInUrlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_scanner_rules()

    def test_card_scans_open_on_the_kiosk_page(self) -> None:
        cases = {
            "https://sims-mel.sosau.org/check-in?token=abc%2Fdef%3D": (
                "https://sims-mel.sosau.org/kiosk/check-in?token=abc%2Fdef%3D"
            ),
            "http://sims.sots.local/check-in?token=x": (
                "http://sims.sots.local/kiosk/check-in?token=x"
            ),
        }
        for scanned, expected in cases.items():
            with self.subTest(scanned=scanned):
                self.assertEqual(self.rules.kiosk_check_in_url(scanned), expected)

    def test_other_scans_open_unchanged(self) -> None:
        for scanned in (
            "https://sims-mel.sosau.org/kiosk/check-in?token=x",
            "http://sims.sots.local/qr_code/NjU5NjoyMDIzMDkwNDEwNTM0Ng==",
            "https://example.org/check-in-list",
            "12345",
            "",
        ):
            with self.subTest(scanned=scanned):
                self.assertEqual(self.rules.kiosk_check_in_url(scanned), scanned)


class ShouldReturnHomeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_scanner_rules()

    def test_idle_wait_restarts_when_the_page_changes(self) -> None:
        should_return_home = self.rules.should_return_home
        self.assertTrue(should_return_home(10, 0, 0, 10))
        self.assertFalse(should_return_home(9.9, 0, 0, 10))
        self.assertFalse(should_return_home(15, 0, 8, 10))
        self.assertTrue(should_return_home(18, 0, 8, 10))

    def test_a_changing_page_cannot_hold_the_kiosk(self) -> None:
        should_return_home = self.rules.should_return_home
        self.assertEqual(self.rules.KIOSK_PAGE_LIMIT_SECONDS, 60)
        self.assertTrue(should_return_home(60, 0, 59, 10))
        self.assertFalse(should_return_home(59.9, 0, 59, 10))


if __name__ == "__main__":
    unittest.main()
