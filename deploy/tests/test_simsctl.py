from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "simsctl"


class SimsctlLanAddressTests(unittest.TestCase):
    @staticmethod
    def _run_checker(expected: str, addresses: str) -> subprocess.CompletedProcess[str]:
        environment = os.environ | {
            "SIMSCTL_TEST_SCRIPT": str(SCRIPT),
            "SIMSCTL_EXPECTED": expected,
            "SIMSCTL_ADDRESSES": addresses,
        }
        return subprocess.run(
            [
                "bash",
                "-c",
                (
                    "set -- --help; "
                    "source \"$SIMSCTL_TEST_SCRIPT\" >/dev/null; "
                    "check_expected_lan_address "
                    "\"$SIMSCTL_EXPECTED\" \"$SIMSCTL_ADDRESSES\""
                ),
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_accepts_expected_ipv4_with_cidr_suffix(self) -> None:
        result = self._run_checker(
            "192.168.10.54",
            "2: ens18    inet 192.168.10.54/24 scope global ens18",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_broadcast_address_without_cidr(self) -> None:
        result = self._run_checker(
            "192.168.10.255",
            "2: ens18    inet 192.168.10.54/24 "
            "brd 192.168.10.255 scope global ens18",
        )
        self.assertNotEqual(result.returncode, 0)

    def test_rejects_peer_address_after_interface_address(self) -> None:
        result = self._run_checker(
            "192.168.10.55",
            "2: ppp0    inet 192.168.10.54/24 "
            "peer 192.168.10.55/32 scope global ppp0",
        )
        self.assertNotEqual(result.returncode, 0)

if __name__ == "__main__":
    unittest.main()
