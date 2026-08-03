"""Bounded signed-bundle validation for Master Tour EOI intake."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.models.tour import (
    TourCanonicalisationVersion,
    TourEoiBundleCreate,
    TourEoiBundleStatus,
    TourEoiSource,
)

MAX_BUNDLE_BYTES = 25 * 1024 * 1024
MAX_BUNDLE_ROWS = 10_000
MAX_PENDING_GAP_BUNDLES = 100
MAX_PENDING_GAP_BYTES = 100 * 1024 * 1024
PENDING_GAP_TTL_HOURS = 24
CANONICALISATION_VERSION = TourCanonicalisationVersion.RFC8785_V1


@dataclass(frozen=True)
class BundleCheck:
    status: TourEoiBundleStatus | None
    reason: str | None
    byte_count: int
    payload_sha256: str
    envelope_sha256: str


def _canonical_json(value: object) -> bytes:
    if value is None:
        return b"null"
    if value is True:
        return b"true"
    if value is False:
        return b"false"
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if isinstance(value, list):
        return b"[" + b",".join(_canonical_json(item) for item in value) + b"]"
    if isinstance(value, dict):
        pairs = []
        for key in sorted(value):
            pairs.append(_canonical_json(str(key)) + b":" + _canonical_json(value[key]))
        return b"{" + b",".join(pairs) + b"}"
    raise TypeError(f"unsupported canonical JSON value: {type(value).__name__}")


def _payload_document(bundle: TourEoiBundleCreate) -> dict:
    return {
        "responses": bundle.model_dump(mode="json", include={"responses"}, exclude_unset=True)[
            "responses"
        ]
    }


def _signed_document(bundle: TourEoiBundleCreate) -> dict:
    return bundle.model_dump(mode="json", exclude={"signature"}, exclude_unset=True)


def payload_bytes(bundle: TourEoiBundleCreate) -> bytes:
    return _canonical_json(_payload_document(bundle))


def signing_bytes(bundle: TourEoiBundleCreate) -> bytes:
    return _canonical_json(_signed_document(bundle))


def _decode(value: str, name: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"{name} must be base64") from exc


def validate_bundle(bundle: TourEoiBundleCreate, source: TourEoiSource) -> BundleCheck:
    raw_payload = payload_bytes(bundle)
    byte_count = len(raw_payload)
    payload_sha256 = hashlib.sha256(raw_payload).hexdigest()
    envelope_sha256 = hashlib.sha256(signing_bytes(bundle)).hexdigest()
    if bundle.cycle_id != source.cycle_id:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle cycle does not match registered source",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    if byte_count > MAX_BUNDLE_BYTES:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle exceeds 25 MiB payload limit",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    if len(bundle.responses) > MAX_BUNDLE_ROWS:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle exceeds 10,000 response limit",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    if bundle.algorithm != source.algorithm:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle algorithm does not match registered source",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    if bundle.canonicalisation_version != source.canonicalisation_version:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle canonicalisation version does not match registered source",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    if bundle.issuer_namespace != source.issuer_namespace:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle issuer does not match registered source",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    if bundle.form_namespace != source.form_namespace or bundle.key_id != source.key_id:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle source identity does not match registration",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    try:
        public_key = Ed25519PublicKey.from_public_bytes(_decode(source.public_key, "public_key"))
        public_key.verify(_decode(bundle.signature, "signature"), signing_bytes(bundle))
    except (ValueError, binascii.Error, InvalidSignature):
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle signature is invalid",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    if bundle.payload_sha256 != payload_sha256:
        return BundleCheck(
            TourEoiBundleStatus.QUARANTINED,
            "bundle payload hash does not match content",
            byte_count,
            payload_sha256,
            envelope_sha256,
        )
    return BundleCheck(None, None, byte_count, payload_sha256, envelope_sha256)
