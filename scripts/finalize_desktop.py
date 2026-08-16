#!/usr/bin/env python3
"""Create release metadata after native package signing."""

from __future__ import annotations

import argparse
from pathlib import Path

try:
    from scripts.desktop_common import TARGETS, finalise_release
except ModuleNotFoundError:
    from desktop_common import TARGETS, finalise_release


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
    result = finalise_release(
        repo_root=Path(__file__).resolve().parents[1],
        package_dir=args.package_dir.resolve(),
        output_dir=args.output.resolve(),
        source_sha=args.source_sha,
        version=args.version,
        target=args.target,
        channel=args.channel,
        signing_status="signed",
        signer=args.signer,
    )
    print(result)
