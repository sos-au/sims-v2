#!/usr/bin/env python3
"""Create release metadata after native package signing."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path

try:
    from scripts.desktop_common import TARGETS, finalise_release
except ModuleNotFoundError:
    from desktop_common import TARGETS, finalise_release


def _verify_macos_identity(executable: Path) -> None:
    identity = os.getenv("MACOS_SIGNING_IDENTITY", "").strip()
    team_id = os.getenv("APPLE_TEAM_ID", "").strip()
    if not identity or not team_id:
        raise RuntimeError("macOS signing identity and Team ID are required")
    result = subprocess.run(
        ["codesign", "-dv", "--verbose=4", str(executable)],
        capture_output=True,
        text=True,
        check=True,
    )
    details = f"{result.stdout}\n{result.stderr}"
    authorities = {
        line.removeprefix("Authority=")
        for line in details.splitlines()
        if line.startswith("Authority=")
    }
    team_identifiers = {
        line.removeprefix("TeamIdentifier=")
        for line in details.splitlines()
        if line.startswith("TeamIdentifier=")
    }
    if identity not in authorities or team_id not in team_identifiers:
        raise RuntimeError(f"macOS signer identity mismatch: {executable}")


def _windows_signer_thumbprint() -> str:
    thumbprint = os.getenv("WINDOWS_SIGNING_CERT_THUMBPRINT", "").strip()
    thumbprint = thumbprint.replace(" ", "").upper()
    if not re.fullmatch(r"[0-9A-F]{40}", thumbprint):
        raise RuntimeError("trusted Windows signing certificate thumbprint is invalid")
    return thumbprint


def _verify_windows_identity(executable: Path, thumbprint: str) -> None:
    subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            (
                "$signature = Get-AuthenticodeSignature -LiteralPath $args[0]; "
                "if ($signature.Status -ne 'Valid' -or "
                "$signature.SignerCertificate.Thumbprint -ne $args[1]) { exit 1 }"
            ),
            str(executable),
            thumbprint,
        ],
        check=True,
    )


def verify_native_signatures(package_dir: Path, target: str) -> None:
    target_info = TARGETS[target]
    if target_info["os"] == "windows":
        executables = (
            package_dir / "backend/sims-backend.exe",
            package_dir / "node/node.exe",
        )
        command = ["signtool", "verify", "/pa", "/all", "/v"]
        thumbprint = _windows_signer_thumbprint()
    else:
        executables = (
            package_dir / "backend/sims-backend",
            package_dir / "node/bin/node",
        )
        command = ["codesign", "--verify", "--deep", "--strict"]
        thumbprint = ""
    for executable in executables:
        if not executable.is_file():
            raise FileNotFoundError(executable)
        subprocess.run([*command, str(executable)], check=True)
        if target_info["os"] == "windows":
            _verify_windows_identity(executable, thumbprint)
        else:
            _verify_macos_identity(executable)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--target", choices=sorted(TARGETS), required=True)
    parser.add_argument("--channel", choices=("rc", "stable"), required=True)
    parser.add_argument("--signer", required=True)
    return parser.parse_args()


if __name__ == "__main__":
    args = arguments()
    package_dir = args.package_dir.resolve()
    verify_native_signatures(package_dir, args.target)
    result = finalise_release(
        repo_root=Path(__file__).resolve().parents[1],
        package_dir=package_dir,
        output_dir=args.output.resolve(),
        source_sha=args.source_sha,
        version=args.version,
        target=args.target,
        channel=args.channel,
        signing_status="signed",
        signer=args.signer,
        signatures_verified=True,
    )
    print(result)
