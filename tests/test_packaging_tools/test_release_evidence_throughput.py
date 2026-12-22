from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import tarfile

import pytest

import packaging_tools.component_inventory as component_inventory_module
import packaging_tools.native_packet as native_packet_module
from packaging_tools.artifact_manifest import (
    ArtifactManifest,
    create_artifact_manifest,
    write_artifact_manifest,
)
from packaging_tools.component_inventory import (
    BUILD_RECEIPT_SCHEMA,
    COMPONENT_LEDGER_SCHEMA,
    COMPONENT_POLICY_SCHEMA,
    DISTRIBUTION_METADATA_SCHEMA,
    DISTRIBUTION_METADATA_V2_SCHEMA,
    DISTRIBUTION_METADATA_V3_SCHEMA,
    PYINSTALLER_TOC_INDEX_SCHEMA,
    ComponentInventoryError,
    InventoryRequest,
    generate_component_ledger,
)
from packaging_tools.contracts import (
    canonical_json_bytes,
    sha256_file,
)
from packaging_tools.inventory_outputs import (
    CYCLONEDX_SCHEMA_URL,
    INVENTORY_RECEIPT_SCHEMA,
    InventoryOutputError,
    emit_inventory_outputs,
    validate_cyclonedx_document,
)
from packaging_tools.native_packet import (
    NATIVE_EVIDENCE_PACKET_SCHEMA,
    NativePacketError,
    NativeVerificationRequest,
    assert_support_claim_allowed,
    create_fixture_native_packet,
)

# v3 nested evidence is opened through a directory descriptor with O_NOFOLLOW,
# which Windows does not provide: there the inventory refuses to read it before
# it reaches the condition a case is about.
requires_openat = pytest.mark.skipif(
    not component_inventory_module._SUPPORTS_DESCRIPTOR_RELATIVE_OPEN,
    reason="v3 nested evidence needs descriptor-relative no-follow I/O",
)


COMPONENT_ID = "application:easyqc-fixture@1.0.0"
NOTICE_PATH = "THIRD_PARTY_LICENSES/easyqc-fixture.txt"
BUILD_HASHES = {
    "runtime": "d" * 64,
    "build": "e" * 64,
    "test": "f" * 64,
}


@dataclass(frozen=True)
class SyntheticPacket:
    root: Path
    artifact: Path
    manifest: ArtifactManifest
    build_receipt: Path
    build_receipt_sha256: str

    @property
    def inventory_dir(self) -> Path:
        return self.root / "inventory"

    @property
    def native_dir(self) -> Path:
        return self.root / "native"


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json_bytes(value))


def _reference(path: Path, root: Path) -> dict[str, str]:
    return {
        "path": path.relative_to(root).as_posix(),
        "sha256": sha256_file(path),
    }


def _component_rule(
    *,
    component_id: str = COMPONENT_ID,
    file_paths: list[str] | None = None,
    license_concluded: str = "MIT",
) -> dict[str, object]:
    owned_paths = file_paths or ["EasyQC", "EasyQC-link"]
    return {
        "component_id": component_id,
        "type": "application",
        "name": "EasyQC fixture",
        "version": "1.0.0",
        "purl": "pkg:generic/easyqc-fixture@1.0.0",
        "provider": "synthetic exact policy",
        "file_paths": owned_paths,
        "toc_sources": [
            {
                "entry_type": (
                    "regular-file" if final_path == "EasyQC" else "symlink"
                ),
                "final_path": final_path,
                "source_path": "fixture/EasyQC",
            }
            for final_path in owned_paths
        ],
        "origin_evidence": [
            "build/distribution-metadata.json",
            "build/pyinstaller-toc-index.json",
        ],
        "dependencies": [],
        "license_declared": "MIT",
        "license_concluded": license_concluded,
        "notice_paths": [NOTICE_PATH],
    }


def _metadata_component(component_id: str = COMPONENT_ID) -> dict[str, str]:
    return {
        "component_id": component_id,
        "type": "application",
        "name": "EasyQC fixture",
        "version": "1.0.0",
        "purl": "pkg:generic/easyqc-fixture@1.0.0",
        "provider": "synthetic exact policy",
        "license_declared": "MIT",
    }


def _build_synthetic_packet(
    root: Path,
    *,
    add_unclassified: bool = False,
    duplicate_ownership: bool = False,
    unresolved_license: bool = False,
) -> SyntheticPacket:
    artifact = root / "artifact/EasyQC-fixture"
    notice = artifact / NOTICE_PATH
    notice.parent.mkdir(parents=True)
    executable = artifact / "EasyQC"
    executable.write_bytes(b"fixture-app\n")
    executable.chmod(0o755)
    notice.write_bytes(b"EasyQC fixture MIT notice\n")
    notice.chmod(0o644)
    try:
        (artifact / "EasyQC-link").symlink_to("EasyQC")
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks are unavailable on this platform: {exc}")
    if add_unclassified:
        (artifact / "unclassified.bin").write_bytes(b"unclassified\n")

    build_dir = root / "build"
    build_dir.mkdir(parents=True)
    manifest = create_artifact_manifest(artifact)
    manifest_path = build_dir / "artifact-manifest.json"
    assert write_artifact_manifest(manifest_path, manifest) == manifest.candidate_id

    toc_entries: list[dict[str, str]] = [
        {
            "component_id": COMPONENT_ID,
            "entry_type": "regular-file",
            "final_path": "EasyQC",
            "source_path": "fixture/EasyQC",
        },
        {
            "component_id": COMPONENT_ID,
            "entry_type": "symlink",
            "final_path": "EasyQC-link",
            "source_path": "fixture/EasyQC",
        },
    ]
    metadata_components = [_metadata_component()]
    rules = [
        _component_rule(
            license_concluded=("NOASSERTION" if unresolved_license else "MIT")
        )
    ]
    if duplicate_ownership:
        duplicate_id = "application:duplicate-fixture@1.0.0"
        rules.append(_component_rule(component_id=duplicate_id, file_paths=["EasyQC"]))
        toc_entries.append(
            {
                "component_id": duplicate_id,
                "entry_type": "regular-file",
                "final_path": "EasyQC",
                "source_path": "fixture/EasyQC",
            }
        )
        metadata_components.append(_metadata_component(duplicate_id))

    toc_path = build_dir / "pyinstaller-toc-index.json"
    _write_json(
        toc_path,
        {
            "schema": PYINSTALLER_TOC_INDEX_SCHEMA,
            "entries": sorted(
                toc_entries,
                key=lambda item: (item["final_path"], item["component_id"]),
            ),
        },
    )
    metadata_path = build_dir / "distribution-metadata.json"
    _write_json(
        metadata_path,
        {
            "schema": DISTRIBUTION_METADATA_SCHEMA,
            "components": sorted(
                metadata_components,
                key=lambda item: item["component_id"],
            ),
        },
    )
    policy_path = root / "inputs/component-policy.json"
    for rule in rules:
        notice_digest = sha256_file(notice)
        rule["notice_sha256"] = {NOTICE_PATH: notice_digest}
        rule["notice_sources"] = [
            {
                "source_path": "packaging/licenses/easyqc-fixture.txt",
                "destination_path": NOTICE_PATH,
                "sha256": notice_digest,
            }
        ]
    _write_json(
        policy_path,
        {
            "schema": COMPONENT_POLICY_SCHEMA,
            "version": 1,
            "targets": ["linux-x86_64"],
            "rules": sorted(rules, key=lambda item: str(item["component_id"])),
            "non_component_rules": [
                {
                    "classification": "release-notice",
                    "file_paths": [NOTICE_PATH],
                }
            ],
        },
    )

    build_receipt = build_dir / "build-receipt.json"
    _write_json(
        build_receipt,
        {
            "schema": BUILD_RECEIPT_SCHEMA,
            "status": "PASS",
            "evidence_class": "fixture",
            "target": "linux-x86_64",
            "candidate_id": manifest.candidate_id,
            "artifact": {
                "path": artifact.relative_to(root).as_posix(),
                "manifest": _reference(manifest_path, root),
            },
            "component_policy": _reference(policy_path, root),
            "evidence": {
                "toc_index": _reference(toc_path, root),
                "distribution_metadata": _reference(metadata_path, root),
            },
            "source": {
                "revision": "a" * 40,
                "archive_sha256": "b" * 64,
            },
            "runtime": {"identity_sha256": "c" * 64},
            "locks": BUILD_HASHES,
            "tools": {"python": "3.10.17", "pyinstaller": "6.21.0"},
        },
    )
    return SyntheticPacket(
        root=root,
        artifact=artifact,
        manifest=manifest,
        build_receipt=build_receipt,
        build_receipt_sha256=sha256_file(build_receipt),
    )


def _inventory_request(packet: SyntheticPacket) -> InventoryRequest:
    return InventoryRequest(
        build_receipt_path=packet.build_receipt,
        build_receipt_sha256=packet.build_receipt_sha256,
        output_dir=packet.inventory_dir,
    )


def _complete_inventory(packet: SyntheticPacket):
    ledger = generate_component_ledger(_inventory_request(packet))
    receipt = emit_inventory_outputs(ledger, packet.inventory_dir)
    return ledger, receipt


def _native_request(packet: SyntheticPacket, inventory_receipt: Path) -> NativeVerificationRequest:
    return NativeVerificationRequest(
        build_receipt_path=packet.build_receipt,
        build_receipt_sha256=packet.build_receipt_sha256,
        inventory_receipt_path=inventory_receipt,
        inventory_receipt_sha256=sha256_file(inventory_receipt),
        output_dir=packet.native_dir,
    )


def _rewrite_policy_and_receipt(
    packet: SyntheticPacket,
    policy: dict[str, object],
) -> InventoryRequest:
    policy_path = packet.root / "inputs/component-policy.json"
    _write_json(policy_path, policy)
    receipt = json.loads(packet.build_receipt.read_text(encoding="utf-8"))
    receipt["component_policy"]["sha256"] = sha256_file(policy_path)
    _write_json(packet.build_receipt, receipt)
    return replace(
        _inventory_request(packet),
        build_receipt_sha256=sha256_file(packet.build_receipt),
    )


def _rewrite_e4_raw_evidence(
    packet: SyntheticPacket,
    *,
    collect_bytes: bytes | None = None,
    bad_collect_hash: bool = False,
    first_collect_type: str = "EXECUTABLE",
    warning_bytes: bytes = b"fixture warning\n",
) -> InventoryRequest:
    build_dir = packet.root / "build"
    evidence_dir = build_dir / "evidence/pyinstaller"
    toc_rows = [
        ("EasyQC", "/host/work/EasyQC", first_collect_type),
        ("EasyQC-link", "EasyQC", "SYMLINK"),
    ]
    toc_references: list[dict[str, str]] = []
    for kind in ("Analysis", "PYZ", "PKG", "EXE", "COLLECT"):
        toc_path = evidence_dir / f"{kind}-00.toc"
        if kind == "COLLECT":
            content = (
                collect_bytes
                if collect_bytes is not None
                else repr((toc_rows,)).encode()
            )
        else:
            content = b"[]\n"
        toc_path.parent.mkdir(parents=True, exist_ok=True)
        toc_path.write_bytes(content)
        reference = {"kind": kind, **_reference(toc_path, packet.root)}
        if kind == "COLLECT" and bad_collect_hash:
            reference["sha256"] = "0" * 64
        toc_references.append(reference)

    warning_path = evidence_dir / "warn-easyqc.txt"
    warning_path.write_bytes(warning_bytes)
    toc_index_path = build_dir / "pyinstaller-toc-index.json"
    _write_json(
        toc_index_path,
        {
            "schema": "easyqc-release-pyinstaller-evidence-index-v1",
            "tocs": toc_references,
            "warning": {
                "disposition": (
                    "RETAINED_REVIEW_REQUIRED"
                    if warning_bytes
                    else "RETAINED_NO_WARNINGS"
                ),
                **_reference(warning_path, packet.root),
            },
        },
    )

    metadata_path = build_dir / "distribution-metadata.json"
    _write_json(
        metadata_path,
        {
            "schema": DISTRIBUTION_METADATA_SCHEMA,
            "distribution_count": 1,
            "distributions": [
                {
                    "canonical_name": "easyqc-fixture",
                    "license_classifiers": [
                        "License :: OSI Approved :: MIT License"
                    ],
                    "license_expression": "MIT",
                    "license_field_first_line": ["MIT"],
                    "license_files": [
                        {
                            "distribution_path": (
                                "easyqc_fixture-1.0.0.dist-info/LICENSE"
                            ),
                            "sha256": "a" * 64,
                            "size": 123,
                        }
                    ],
                    "name": "EasyQC fixture",
                    "purl": "pkg:pypi/easyqc-fixture@1.0.0",
                    "requires_python": ">=3.10",
                    "top_level_imports": ["easyqc_fixture"],
                    "version": "1.0.0",
                }
            ],
        },
    )

    receipt = json.loads(packet.build_receipt.read_text(encoding="utf-8"))
    receipt["evidence"] = {
        "toc_index": _reference(toc_index_path, packet.root),
        "distribution_metadata": _reference(metadata_path, packet.root),
    }
    _write_json(packet.build_receipt, receipt)
    return replace(
        _inventory_request(packet),
        build_receipt_sha256=sha256_file(packet.build_receipt),
    )


def _raw_source_text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _rewrite_e4_v2_python_origin_evidence(
    packet: SyntheticPacket,
    *,
    first_collect_type: str = "EXECUTABLE",
    raw_digest_mismatch: bool = False,
    unauthenticated_origin: bool = False,
    warning_bytes: bytes = b"fixture warning\n",
) -> tuple[InventoryRequest, Path]:
    request = _rewrite_e4_raw_evidence(
        packet,
        first_collect_type=first_collect_type,
        warning_bytes=warning_bytes,
    )
    build_dir = packet.root / "build"
    retained_license = build_dir / (
        "evidence/python-distributions/easyqc-fixture-1.0.0/LICENSE"
    )
    retained_license.parent.mkdir(parents=True)
    retained_license.write_bytes(b"EasyQC fixture retained MIT license\n")

    collected = [
        {
            "distribution_path": "easyqc_fixture.py",
            "entry_type": "regular-file",
            "final_path": "EasyQC",
            "raw_source_text_sha256": _raw_source_text_sha256(
                "/wrong/source" if raw_digest_mismatch else "/host/work/EasyQC"
            ),
            "source_identity": {
                "entry_type": "regular-file",
                "sha256": "1" * 64,
                "size": 42,
            },
            "source_locator": (
                "python-distribution/easyqc-fixture/easyqc_fixture.py"
            ),
            "toc_type": first_collect_type,
        },
        {
            "distribution_path": "easyqc_fixture.py",
            "entry_type": "symlink",
            "final_path": "EasyQC-link",
            "raw_source_text_sha256": _raw_source_text_sha256("EasyQC"),
            "source_identity": {"entry_type": "unavailable"},
            "source_locator": (
                "python-distribution/easyqc-fixture/easyqc_fixture.py"
            ),
            "toc_type": "SYMLINK",
        },
    ]
    metadata_path = build_dir / "distribution-metadata.json"
    _write_json(
        metadata_path,
        {
            "schema": DISTRIBUTION_METADATA_V2_SCHEMA,
            "collect_entry_count": 2,
            "component_count": 1,
            "assigned_collected_entry_count": 2,
            "unassigned_collected_entry_count": 0,
            "components": [
                {
                    "canonical_name": "easyqc-fixture",
                    "collected_files": collected,
                    "component_id": "library:easyqc-fixture@1.0.0",
                    "license_candidates": {
                        "classifiers": [
                            "License :: OSI Approved :: MIT License"
                        ],
                        "expression": "MIT",
                        "field_first_line": "MIT",
                    },
                    "license_files": [
                        {
                            "distribution_path": (
                                "easyqc_fixture-1.0.0.dist-info/LICENSE"
                            ),
                            "retained_path": retained_license.relative_to(
                                packet.root
                            ).as_posix(),
                            "sha256": sha256_file(retained_license),
                            "size": retained_license.stat().st_size,
                        }
                    ],
                    "name": "EasyQC fixture",
                    "provider_candidates": [
                        {
                            "field": "Author",
                            "value": "synthetic exact policy",
                        }
                    ],
                    "purl": "pkg:pypi/easyqc-fixture@1.0.0",
                    "requires_python": ">=3.10",
                    "version": "1.0.0",
                }
            ],
            "unassigned_collected_entries": [],
        },
    )

    policy_path = packet.root / "inputs/component-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    rule = policy["rules"][0]
    rule.update(
        {
            "component_id": "library:easyqc-fixture@1.0.0",
            "type": "library",
            "name": "EasyQC fixture",
            "version": "1.0.0",
            "purl": "pkg:pypi/easyqc-fixture@1.0.0",
            "provider": "synthetic exact policy",
            "license_declared": "MIT",
            "toc_sources": [
                {
                    "entry_type": row["entry_type"],
                    "final_path": row["final_path"],
                    "source_path": row["source_locator"],
                }
                for row in collected
            ],
            "origin_evidence": [
                "build/distribution-metadata.json",
                "build/pyinstaller-toc-index.json",
            ],
        }
    )
    if unauthenticated_origin:
        rule["origin_evidence"].append("build/forged-origin.json")
        rule["origin_evidence"].sort()
    _write_json(policy_path, policy)

    receipt = json.loads(packet.build_receipt.read_text(encoding="utf-8"))
    receipt["component_policy"] = _reference(policy_path, packet.root)
    receipt["evidence"]["distribution_metadata"] = _reference(
        metadata_path,
        packet.root,
    )
    _write_json(packet.build_receipt, receipt)
    return (
        replace(
            request,
            build_receipt_sha256=sha256_file(packet.build_receipt),
        ),
        retained_license,
    )


def _rewrite_distribution_metadata_and_receipt(
    packet: SyntheticPacket,
    metadata: dict[str, object],
) -> InventoryRequest:
    metadata_path = packet.root / "build/distribution-metadata.json"
    _write_json(metadata_path, metadata)
    receipt = json.loads(packet.build_receipt.read_text(encoding="utf-8"))
    receipt["evidence"]["distribution_metadata"] = _reference(
        metadata_path,
        packet.root,
    )
    _write_json(packet.build_receipt, receipt)
    return replace(
        _inventory_request(packet),
        build_receipt_sha256=sha256_file(packet.build_receipt),
    )


def _rewrite_e4_v3_component_evidence(
    packet: SyntheticPacket,
    *,
    unassign_alias: bool = False,
) -> tuple[InventoryRequest, Path]:
    _request, v2_retained_license = _rewrite_e4_v2_python_origin_evidence(packet)
    metadata_path = packet.root / "build/distribution-metadata.json"
    v2 = json.loads(metadata_path.read_text(encoding="utf-8"))
    v2_component = v2["components"][0]
    retained_license = packet.root / (
        "build/evidence/components/python/easyqc-fixture-1.0.0/LICENSE"
    )
    retained_license.parent.mkdir(parents=True)
    retained_license.write_bytes(v2_retained_license.read_bytes())

    collected: list[dict[str, object]] = []
    for row in v2_component["collected_files"]:
        is_symlink = row["entry_type"] == "symlink"
        source_identity = row["source_identity"]
        if is_symlink:
            target = "EasyQC"
            source_identity = {
                "entry_type": "symlink",
                "size": len(target.encode("utf-8")),
                "target_text_sha256": _raw_source_text_sha256(target),
            }
        collected.append(
            {
                "entry_type": row["entry_type"],
                "final_path": row["final_path"],
                "package_path": row["distribution_path"],
                "raw_source_text_sha256": row["raw_source_text_sha256"],
                "source_identity": source_identity,
                "source_kind": (
                    "python-symlink-alias"
                    if is_symlink
                    else "python-distribution-file"
                ),
                "source_locator": row["source_locator"],
                "target_final_path": "EasyQC" if is_symlink else None,
                "toc_type": row["toc_type"],
            }
        )

    unassigned: list[dict[str, object]] = []
    if unassign_alias:
        unassigned.append(collected.pop())

    retained_path = retained_license.relative_to(packet.root).as_posix()
    provider_candidates = list(v2_component["provider_candidates"])
    license_candidates = sorted(
        [
            {
                "field": "Classifier",
                "value": value,
            }
            for value in v2_component["license_candidates"]["classifiers"]
        ]
        + [
            {
                "field": field,
                "value": v2_component["license_candidates"][source_field],
            }
            for field, source_field in (
                ("License", "field_first_line"),
                ("License-Expression", "expression"),
            )
            if v2_component["license_candidates"][source_field] is not None
        ],
        key=lambda item: (item["field"], item["value"]),
    )
    v3 = {
        "schema": DISTRIBUTION_METADATA_V3_SCHEMA,
        "collect_entry_count": len(collected) + len(unassigned),
        "component_count": 1,
        "assigned_collected_entry_count": len(collected),
        "unassigned_collected_entry_count": len(unassigned),
        "components": [
            {
                "collected_files": collected,
                "component_id": v2_component["component_id"],
                "ecosystem": "python",
                "evidence_files": [
                    {
                        "kind": "python-license",
                        "retained_path": retained_path,
                        "sha256": sha256_file(retained_license),
                        "size": retained_license.stat().st_size,
                        "source_locator": (
                            "python-distribution/easyqc-fixture/"
                            "easyqc_fixture-1.0.0.dist-info/LICENSE"
                        ),
                    }
                ],
                "license_candidates": license_candidates,
                "name": v2_component["name"],
                "provider_candidates": provider_candidates,
                "purl": v2_component["purl"],
                "type": "library",
                "version": v2_component["version"],
            }
        ],
        "unassigned_collected_entries": unassigned,
    }

    policy_path = packet.root / "inputs/component-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    policy["rules"][0]["origin_evidence"] = sorted(
        policy["rules"][0]["origin_evidence"] + [retained_path]
    )
    _write_json(policy_path, policy)
    receipt = json.loads(packet.build_receipt.read_text(encoding="utf-8"))
    receipt["component_policy"] = _reference(policy_path, packet.root)
    _write_json(packet.build_receipt, receipt)
    return _rewrite_distribution_metadata_and_receipt(packet, v3), retained_license


def _classified_paths(ledger_payload: dict[str, object]) -> list[str]:
    component_paths = [
        path
        for component in ledger_payload["components"]
        for path in component["file_paths"]
    ]
    non_component_paths = [
        path
        for record in ledger_payload["non_component_entries"]
        for path in record["file_paths"]
    ]
    return component_paths + non_component_paths


def test_complete_fixture_ledger_classifies_every_file_and_symlink_once(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")

    ledger = generate_component_ledger(_inventory_request(packet))
    payload = ledger.as_json_object()
    manifest_paths = sorted(
        entry.path
        for entry in packet.manifest.entries
        if entry.entry_type != "directory"
    )

    assert payload["schema"] == COMPONENT_LEDGER_SCHEMA
    assert payload["candidate_manifest_sha256"] == packet.manifest.candidate_id
    assert payload["release_status"] == "PASS"
    assert payload["unresolved"] == []
    assert payload["classified_entry_count"] == len(manifest_paths)
    assert sorted(_classified_paths(payload)) == manifest_paths
    assert len(_classified_paths(payload)) == len(set(_classified_paths(payload)))
    assert (packet.inventory_dir / "component-ledger.json").read_bytes() == (
        canonical_json_bytes(payload)
    )


def test_full_fixture_throughput_is_byte_deterministic_and_never_claims_support(
    tmp_path: Path,
) -> None:
    first = _build_synthetic_packet(tmp_path / "first/packet")
    second = _build_synthetic_packet(tmp_path / "second/packet")

    first_ledger, first_receipt = _complete_inventory(first)
    second_ledger, second_receipt = _complete_inventory(second)
    first_native = create_fixture_native_packet(
        _native_request(first, first_receipt.path)
    )
    second_native = create_fixture_native_packet(
        _native_request(second, second_receipt.path)
    )

    assert first_ledger.candidate_id == second_ledger.candidate_id
    assert first_receipt.status == "PASS"
    assert first_receipt.as_json_object()["schema"] == INVENTORY_RECEIPT_SCHEMA
    assert first_native.as_json_object()["schema"] == NATIVE_EVIDENCE_PACKET_SCHEMA
    assert first_native.evidence_class == "fixture"
    assert first_native.support_claim is False
    assert first_native.support_matrix_status == "NOT RUN — fixture evidence"
    assert first_native.overall_status == "FIXTURE-ONLY"
    assert create_artifact_manifest(first.artifact).candidate_id == first.manifest.candidate_id

    for relative_path in (
        "component-ledger.json",
        "unresolved-components.json",
        "bom.cdx.json",
        "NOTICE_INDEX.md",
        "NOTICE_BUNDLE.tar",
        "inventory-receipt.json",
    ):
        first_bytes = (first.inventory_dir / relative_path).read_bytes()
        second_bytes = (second.inventory_dir / relative_path).read_bytes()
        assert first_bytes == second_bytes
        assert str(tmp_path).encode() not in first_bytes
    assert (first.native_dir / "evidence-packet.json").read_bytes() == (
        second.native_dir / "evidence-packet.json"
    ).read_bytes()
    assert str(tmp_path).encode() not in (
        first.native_dir / "evidence-packet.json"
    ).read_bytes()

    with tarfile.open(first.inventory_dir / "NOTICE_BUNDLE.tar", mode="r:") as archive:
        members = archive.getmembers()
    assert [member.name for member in members] == sorted(member.name for member in members)
    assert all(member.uid == 0 and member.gid == 0 for member in members)
    assert all(member.uname == "" and member.gname == "" for member in members)
    assert all(member.mtime == 0 for member in members)
    assert all(member.mode == (0o755 if member.isdir() else 0o644) for member in members)

    with pytest.raises(NativePacketError, match="fixture evidence cannot claim support"):
        replace(first_native, support_claim=True)
    with pytest.raises(NativePacketError, match="fixture evidence cannot be overall PASS"):
        replace(first_native, overall_status="PASS")
    with pytest.raises(NativePacketError, match="fixture evidence cannot claim support"):
        assert_support_claim_allowed(first_native)
    forged_rows = tuple(
        ({**row, "status": "PASS"} if row["name"] == "binary_closure" else row)
        for row in first_native.rows
    )
    with pytest.raises(NativePacketError, match="fixture evidence rows"):
        replace(first_native, rows=forged_rows)


@pytest.mark.parametrize(
    "fixture_options",
    [
        {"add_unclassified": True},
        {"duplicate_ownership": True},
        {"unresolved_license": True},
    ],
)
def test_unresolved_or_ambiguous_ledger_never_emits_a_pass_receipt(
    tmp_path: Path,
    fixture_options: dict[str, bool],
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet", **fixture_options)

    ledger = generate_component_ledger(_inventory_request(packet))

    assert ledger.release_status == "FAIL"
    assert ledger.unresolved
    assert (packet.inventory_dir / "component-ledger.json").is_file()
    assert (packet.inventory_dir / "unresolved-components.json").is_file()
    with pytest.raises(InventoryOutputError, match="complete PASS ledger"):
        emit_inventory_outputs(ledger, packet.inventory_dir)
    assert not (packet.inventory_dir / "inventory-receipt.json").exists()


def test_tracked_metadata_capture_seed_cannot_emit_pass_inventory(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    policy_path = (
        Path(__file__).resolve().parents[2] / "packaging/component_policy.json"
    )
    seed_policy = json.loads(policy_path.read_text(encoding="utf-8"))

    ledger = generate_component_ledger(
        _rewrite_policy_and_receipt(packet, seed_policy)
    )

    assert ledger.release_status == "FAIL"
    assert ledger.unresolved
    with pytest.raises(InventoryOutputError, match="complete PASS ledger"):
        emit_inventory_outputs(ledger, packet.inventory_dir)
    assert not (packet.inventory_dir / "inventory-receipt.json").exists()


def test_e4_raw_evidence_reaches_a_diagnostic_fail_ledger(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")

    ledger = generate_component_ledger(_rewrite_e4_raw_evidence(packet))

    assert ledger.release_status == "FAIL"
    assert ledger.unresolved
    assert ledger.candidate_id == packet.manifest.candidate_id
    assert b"/host/" not in (
        packet.inventory_dir / "component-ledger.json"
    ).read_bytes()
    assert not (packet.inventory_dir / "inventory-receipt.json").exists()


def test_v2_python_origin_evidence_can_drive_exact_toc_ownership(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, _retained_license = _rewrite_e4_v2_python_origin_evidence(packet)

    ledger = generate_component_ledger(request)

    assert ledger.release_status == "PASS"
    assert ledger.unresolved == ()
    assert [component.component_id for component in ledger.components] == [
        "library:easyqc-fixture@1.0.0"
    ]
    assert ledger.components[0].file_paths == ("EasyQC", "EasyQC-link")
    assert not any(
        item.code == "unused-metadata-component" for item in ledger.unresolved
    )


def test_v2_python_origin_evidence_rejects_unsupported_collect_type(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, _retained_license = _rewrite_e4_v2_python_origin_evidence(
        packet,
        first_collect_type="BOGUS",
    )

    with pytest.raises(
        ComponentInventoryError,
        match="toc_type is unsupported",
    ):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


def test_v2_python_origin_evidence_accepts_authenticated_empty_warning(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, _retained_license = _rewrite_e4_v2_python_origin_evidence(
        packet,
        warning_bytes=b"",
    )

    ledger = generate_component_ledger(request)

    assert ledger.release_status == "PASS"
    assert ledger.unresolved == ()


def test_v2_explicit_unassigned_collect_row_cannot_be_claimed_by_policy(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, _retained_license = _rewrite_e4_v2_python_origin_evidence(packet)
    metadata_path = packet.root / "build/distribution-metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    unassigned = metadata["components"][0]["collected_files"].pop()
    unassigned.pop("distribution_path")
    unassigned["source_locator"] = (
        "unassigned-source/" + unassigned["raw_source_text_sha256"]
    )
    metadata["unassigned_collected_entries"] = [unassigned]
    metadata["assigned_collected_entry_count"] = 1
    metadata["unassigned_collected_entry_count"] = 1
    _write_json(metadata_path, metadata)

    policy_path = packet.root / "inputs/component-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    policy["rules"][0]["toc_sources"][1]["source_path"] = unassigned[
        "source_locator"
    ]
    _write_json(policy_path, policy)
    receipt = json.loads(packet.build_receipt.read_text(encoding="utf-8"))
    receipt["component_policy"] = _reference(policy_path, packet.root)
    receipt["evidence"]["distribution_metadata"] = _reference(
        metadata_path,
        packet.root,
    )
    _write_json(packet.build_receipt, receipt)
    request = replace(
        request,
        build_receipt_sha256=sha256_file(packet.build_receipt),
    )

    ledger = generate_component_ledger(request)

    assert ledger.release_status == "FAIL"
    assert any(
        item.reason == "TOC evidence mismatch for EasyQC-link"
        for item in ledger.unresolved
    )


def test_v2_python_origin_evidence_rejects_nested_license_mutation(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, retained_license = _rewrite_e4_v2_python_origin_evidence(packet)
    retained_license.write_bytes(b"mutated retained license bytes\n")

    with pytest.raises(ComponentInventoryError, match="retained license SHA-256"):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


def test_v2_python_origin_evidence_rejects_raw_source_digest_mismatch(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, _retained_license = _rewrite_e4_v2_python_origin_evidence(
        packet,
        raw_digest_mismatch=True,
    )

    with pytest.raises(ComponentInventoryError, match="raw source digest mismatch"):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


def test_unauthenticated_origin_evidence_cannot_emit_inventory_receipt(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, _retained_license = _rewrite_e4_v2_python_origin_evidence(
        packet,
        unauthenticated_origin=True,
    )

    ledger = generate_component_ledger(request)

    assert ledger.release_status == "FAIL"
    assert any(
        "origin_evidence is not receipt-authenticated" in item.reason
        for item in ledger.unresolved
    )
    with pytest.raises(InventoryOutputError, match="complete PASS ledger"):
        emit_inventory_outputs(ledger, packet.inventory_dir)
    assert not (packet.inventory_dir / "inventory-receipt.json").exists()


def test_v2_python_license_conclusion_must_be_exact_raw_metadata(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _request, _retained_license = _rewrite_e4_v2_python_origin_evidence(packet)
    policy_path = packet.root / "inputs/component-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    policy["rules"][0]["license_concluded"] = "Apache-2.0"

    ledger = generate_component_ledger(_rewrite_policy_and_receipt(packet, policy))

    assert ledger.release_status == "FAIL"
    assert any(
        "metadata does not establish license_concluded" in item.reason
        for item in ledger.unresolved
    )


@requires_openat
def test_v3_composite_evidence_drives_exact_ownership_and_nested_origins(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, retained_license = _rewrite_e4_v3_component_evidence(packet)

    ledger = generate_component_ledger(request)

    assert ledger.release_status == "PASS"
    assert ledger.unresolved == ()
    assert ledger.components[0].file_paths == ("EasyQC", "EasyQC-link")
    assert retained_license.relative_to(packet.root).as_posix() in (
        ledger.components[0].origin_evidence
    )
    assert b"/host/" not in (
        packet.inventory_dir / "component-ledger.json"
    ).read_bytes()


@requires_openat
def test_v3_composite_ledger_is_byte_deterministic(tmp_path: Path) -> None:
    first = _build_synthetic_packet(tmp_path / "first/packet")
    second = _build_synthetic_packet(tmp_path / "second/packet")
    first_request, _first_license = _rewrite_e4_v3_component_evidence(first)
    second_request, _second_license = _rewrite_e4_v3_component_evidence(second)

    first_ledger = generate_component_ledger(first_request)
    second_ledger = generate_component_ledger(second_request)

    assert first_ledger.candidate_id == second_ledger.candidate_id
    assert first_ledger.release_status == second_ledger.release_status == "PASS"
    assert (first.inventory_dir / "component-ledger.json").read_bytes() == (
        second.inventory_dir / "component-ledger.json"
    ).read_bytes()
    assert (first.inventory_dir / "unresolved-components.json").read_bytes() == (
        second.inventory_dir / "unresolved-components.json"
    ).read_bytes()


@pytest.mark.parametrize(
    ("bad_case", "expected_error"),
    [
        ("unknown-field", "fields mismatch"),
        # The other two cases are caught before any nested evidence is read.
        pytest.param(
            "unknown-source-kind", "source_kind is unsupported", marks=requires_openat
        ),
        pytest.param(
            "absolute-source-locator", "canonical relative path", marks=requires_openat
        ),
    ],
)
def test_v3_rejects_unknown_fields_source_kinds_and_absolute_locators(
    tmp_path: Path,
    bad_case: str,
    expected_error: str,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _request, _retained_license = _rewrite_e4_v3_component_evidence(packet)
    metadata_path = packet.root / "build/distribution-metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if bad_case == "unknown-field":
        metadata["unexpected"] = True
    elif bad_case == "unknown-source-kind":
        metadata["components"][0]["collected_files"][0]["source_kind"] = (
            "guessed-prefix-owner"
        )
    else:
        metadata["components"][0]["collected_files"][0]["source_locator"] = (
            "/host/work/EasyQC"
        )
    request = _rewrite_distribution_metadata_and_receipt(packet, metadata)

    with pytest.raises(ComponentInventoryError, match=expected_error):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


@requires_openat
def test_v3_rejects_mutated_nested_evidence(tmp_path: Path) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, retained_license = _rewrite_e4_v3_component_evidence(packet)
    retained_license.write_bytes(b"mutated nested v3 evidence\n")

    with pytest.raises(
        ComponentInventoryError,
        match=r"nested evidence (?:size|SHA-256) mismatch",
    ):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


@requires_openat
def test_v3_rejects_hard_linked_nested_evidence(tmp_path: Path) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, retained_license = _rewrite_e4_v3_component_evidence(packet)
    second_link = packet.root / "external-license-link"
    try:
        second_link.hardlink_to(retained_license)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"hard links are unavailable on this platform: {exc}")

    with pytest.raises(
        ComponentInventoryError,
        match="nested evidence must not be hard-linked",
    ):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


@requires_openat
@pytest.mark.parametrize("link_location", ["leaf", "parent"])
def test_v3_rejects_symlinked_nested_evidence_path(
    tmp_path: Path,
    link_location: str,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, retained_license = _rewrite_e4_v3_component_evidence(packet)
    if link_location == "leaf":
        external = packet.root / "external-license"
        retained_license.rename(external)
        link = retained_license
        target = external
    else:
        components = packet.root / "build/evidence/components"
        external = packet.root / "external-components"
        components.rename(external)
        link = components
        target = external
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks are unavailable on this platform: {exc}")

    with pytest.raises(ComponentInventoryError, match="unsafe symlink"):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


@requires_openat
def test_v3_rejects_nested_evidence_swap_after_hash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, retained_license = _rewrite_e4_v3_component_evidence(packet)
    original_open = component_inventory_module._open_v3_evidence_descriptor
    open_count = 0

    def swap_before_revalidation(
        packet_root: Path,
        retained_path: str,
        label: str,
    ) -> int:
        nonlocal open_count
        open_count += 1
        if open_count == 2:
            replacement = retained_license.with_suffix(".replacement")
            replacement.write_bytes(b"X" * retained_license.stat().st_size)
            replacement.replace(retained_license)
        return original_open(packet_root, retained_path, label)

    monkeypatch.setattr(
        component_inventory_module,
        "_open_v3_evidence_descriptor",
        swap_before_revalidation,
    )

    with pytest.raises(
        ComponentInventoryError,
        match="nested evidence changed after hashing",
    ):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


def test_v3_nested_origin_must_be_listed_by_own_component(tmp_path: Path) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _request, _retained_license = _rewrite_e4_v3_component_evidence(packet)
    metadata_path = packet.root / "build/distribution-metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["components"][0]["evidence_files"] = []
    request = _rewrite_distribution_metadata_and_receipt(packet, metadata)

    ledger = generate_component_ledger(request)

    assert ledger.release_status == "FAIL"
    assert any(
        "origin_evidence is not receipt-authenticated" in item.reason
        for item in ledger.unresolved
    )


@requires_openat
def test_v3_rejects_incomplete_exact_collect_coverage(tmp_path: Path) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _request, _retained_license = _rewrite_e4_v3_component_evidence(packet)
    metadata_path = packet.root / "build/distribution-metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["components"][0]["collected_files"][0][
        "raw_source_text_sha256"
    ] = "0" * 64
    request = _rewrite_distribution_metadata_and_receipt(packet, metadata)

    with pytest.raises(
        ComponentInventoryError,
        match="raw source digest mismatch",
    ):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


@requires_openat
def test_v3_rejects_symlink_target_outside_its_component(tmp_path: Path) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _request, _retained_license = _rewrite_e4_v3_component_evidence(packet)
    metadata_path = packet.root / "build/distribution-metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["components"][0]["collected_files"][1]["target_final_path"] = (
        "missing-target"
    )
    request = _rewrite_distribution_metadata_and_receipt(packet, metadata)

    with pytest.raises(
        ComponentInventoryError,
        match="symlink target must be a regular row in the same component",
    ):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


@pytest.mark.parametrize(
    ("bad_case", "expected_error"),
    [
        pytest.param("count", "collect_entry_count must equal 2", marks=requires_openat),
        ("candidate-order", "license_candidates must be unique and sorted"),
        pytest.param(
            "unavailable-identity",
            "source_identity must be available in v3",
            marks=requires_openat,
        ),
        pytest.param(
            "source-kind-type",
            "python-symlink-alias must identify exactly",
            marks=requires_openat,
        ),
        ("evidence-size", "size exceeds 16777216 bytes"),
        pytest.param(
            "collected-order",
            "collected_files must be unique and sorted",
            marks=requires_openat,
        ),
    ],
)
def test_v3_rejects_count_order_identity_and_size_drift(
    tmp_path: Path,
    bad_case: str,
    expected_error: str,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _request, _retained_license = _rewrite_e4_v3_component_evidence(packet)
    metadata_path = packet.root / "build/distribution-metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    component = metadata["components"][0]
    if bad_case == "count":
        metadata["collect_entry_count"] = 3
    elif bad_case == "candidate-order":
        component["license_candidates"].reverse()
    elif bad_case == "unavailable-identity":
        component["collected_files"][0]["source_identity"] = {
            "entry_type": "unavailable"
        }
    elif bad_case == "source-kind-type":
        component["collected_files"][0]["source_kind"] = (
            "python-symlink-alias"
        )
    elif bad_case == "evidence-size":
        component["evidence_files"][0]["size"] = 16 * 1024 * 1024 + 1
    else:
        component["collected_files"].reverse()
    request = _rewrite_distribution_metadata_and_receipt(packet, metadata)

    with pytest.raises(ComponentInventoryError, match=expected_error):
        generate_component_ledger(request)

    assert not packet.inventory_dir.exists()


@requires_openat
def test_v3_unassigned_collect_row_cannot_be_claimed_by_policy(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    request, _retained_license = _rewrite_e4_v3_component_evidence(
        packet,
        unassign_alias=True,
    )

    ledger = generate_component_ledger(request)

    assert ledger.release_status == "FAIL"
    assert any(
        item.reason == "TOC evidence mismatch for EasyQC-link"
        for item in ledger.unresolved
    )
    assert not (packet.inventory_dir / "inventory-receipt.json").exists()


@pytest.mark.parametrize(
    ("collect_bytes", "bad_collect_hash", "expected_error"),
    [
        (b"not a literal\n", False, "COLLECT TOC is not a safe Python literal"),
        (
            repr(
                ([
                    ("EasyQC", "/host/one/EasyQC", "EXECUTABLE"),
                    ("EasyQC", "/host/two/EasyQC", "EXECUTABLE"),
                ],)
            ).encode(),
            False,
            "duplicate COLLECT final path",
        ),
        (None, True, "COLLECT TOC SHA-256 mismatch"),
    ],
)
def test_e4_raw_evidence_rejects_unsafe_or_ambiguous_collect_toc(
    tmp_path: Path,
    collect_bytes: bytes | None,
    bad_collect_hash: bool,
    expected_error: str,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")

    with pytest.raises(ComponentInventoryError, match=expected_error):
        generate_component_ledger(
            _rewrite_e4_raw_evidence(
                packet,
                collect_bytes=collect_bytes,
                bad_collect_hash=bad_collect_hash,
            )
        )

    assert not packet.inventory_dir.exists()


def test_changed_notice_or_candidate_is_rejected_without_a_receipt(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    ledger = generate_component_ledger(_inventory_request(packet))
    (packet.artifact / NOTICE_PATH).write_bytes(b"changed notice bytes\n")

    with pytest.raises(InventoryOutputError, match="candidate identity mismatch"):
        emit_inventory_outputs(ledger, packet.inventory_dir)

    assert not (packet.inventory_dir / "inventory-receipt.json").exists()
    assert not (packet.inventory_dir / "NOTICE_BUNDLE.tar").exists()


def test_inventory_projection_rejects_notice_path_outside_candidate(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    ledger = generate_component_ledger(_inventory_request(packet))
    outside_notice = tmp_path / "outside-notice.txt"
    outside_notice.write_bytes(b"must not enter the candidate notice bundle\n")
    outside_path = outside_notice.resolve().as_posix()
    escaped_component = replace(
        ledger.components[0],
        notice_paths=(outside_path,),
    )
    escaped_ledger = replace(
        ledger,
        components=(escaped_component,),
        notice_hashes=((outside_path, sha256_file(outside_notice)),),
    )
    _write_json(
        packet.inventory_dir / "component-ledger.json",
        escaped_ledger.as_json_object(),
    )

    # On Windows the outside path carries a drive letter, which PurePosixPath does
    # not call absolute: there it is refused one step later, as a notice that
    # cannot be opened inside the candidate.  Refused is what every platform owes.
    with pytest.raises(
        InventoryOutputError,
        match="candidate-relative" if os.name != "nt" else None,
    ):
        emit_inventory_outputs(escaped_ledger, packet.inventory_dir)
    assert not (packet.inventory_dir / "inventory-receipt.json").exists()


def test_inventory_projection_stays_below_the_originating_packet(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    ledger = generate_component_ledger(_inventory_request(packet))
    unrelated_inventory = tmp_path / "unrelated/inventory"
    unrelated_inventory.mkdir(parents=True)
    _write_json(
        unrelated_inventory / "component-ledger.json",
        ledger.as_json_object(),
    )

    with pytest.raises(InventoryOutputError, match="originating packet"):
        emit_inventory_outputs(ledger, unrelated_inventory)
    assert not (unrelated_inventory / "inventory-receipt.json").exists()


def test_multicomponent_cyclonedx_dependency_order_does_not_depend_on_root_id(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    ledger = generate_component_ledger(_inventory_request(packet))
    original = ledger.components[0]
    library_id = "a-library:fixture@1.0.0"
    application_id = "z-application:fixture@1.0.0"
    library = replace(
        original,
        component_id=library_id,
        component_type="library",
        name="Fixture library",
        purl="pkg:generic/fixture-library@1.0.0",
        file_paths=("EasyQC-link",),
        dependencies=(),
        notice_paths=(),
    )
    application = replace(
        original,
        component_id=application_id,
        file_paths=("EasyQC",),
        dependencies=(library_id,),
    )
    multicomponent_ledger = replace(
        ledger,
        components=(library, application),
        relationships=(
            {"from": application_id, "to": library_id, "type": "depends-on"},
        ),
    )
    _write_json(
        packet.inventory_dir / "component-ledger.json",
        multicomponent_ledger.as_json_object(),
    )

    receipt = emit_inventory_outputs(multicomponent_ledger, packet.inventory_dir)

    assert receipt.status == "PASS"
    validate_cyclonedx_document(
        json.loads(
            (packet.inventory_dir / "bom.cdx.json").read_text(encoding="utf-8")
        )
    )


def test_cyclonedx_profile_is_strict_and_output_is_valid_16(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _ledger, _receipt = _complete_inventory(packet)
    document = json.loads(
        (packet.inventory_dir / "bom.cdx.json").read_text(encoding="utf-8")
    )

    validate_cyclonedx_document(document)
    assert document["$schema"] == CYCLONEDX_SCHEMA_URL
    assert document["specVersion"] == "1.6"

    document["specVersion"] = "1.5"
    with pytest.raises(InventoryOutputError, match="CycloneDX 1.6"):
        validate_cyclonedx_document(document)


def test_receipt_hash_and_candidate_id_are_authenticated_before_inventory(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")

    with pytest.raises(ComponentInventoryError, match="build receipt SHA-256"):
        generate_component_ledger(
            replace(_inventory_request(packet), build_receipt_sha256="0" * 64)
        )

    (packet.artifact / "EasyQC").write_bytes(b"mutated-app\n")
    with pytest.raises(ComponentInventoryError, match="candidate identity mismatch"):
        generate_component_ledger(_inventory_request(packet))
    assert not packet.inventory_dir.exists()


def test_candidate_mutation_or_inventory_hash_mismatch_blocks_native_packet(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _ledger, receipt = _complete_inventory(packet)

    bad_request = replace(
        _native_request(packet, receipt.path),
        inventory_receipt_sha256="0" * 64,
    )
    with pytest.raises(NativePacketError, match="inventory receipt SHA-256"):
        create_fixture_native_packet(bad_request)

    (packet.artifact / "EasyQC").write_bytes(b"mutated-app\n")
    with pytest.raises(NativePacketError, match="candidate identity mismatch"):
        create_fixture_native_packet(_native_request(packet, receipt.path))
    assert not packet.native_dir.exists()


def test_candidate_mutation_during_native_fixture_verification_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _ledger, receipt = _complete_inventory(packet)
    authenticate_outputs = native_packet_module._authenticate_inventory_outputs

    def authenticate_then_mutate(*args, **kwargs):
        hashes = authenticate_outputs(*args, **kwargs)
        (packet.artifact / "EasyQC").write_bytes(b"mutated-during-verification\n")
        return hashes

    monkeypatch.setattr(
        native_packet_module,
        "_authenticate_inventory_outputs",
        authenticate_then_mutate,
    )

    with pytest.raises(NativePacketError, match="after fixture verification"):
        create_fixture_native_packet(_native_request(packet, receipt.path))
    assert not packet.native_dir.exists()


def test_native_packet_rejects_build_receipt_reached_through_parent_symlink(
    tmp_path: Path,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    _ledger, receipt = _complete_inventory(packet)
    external_build = tmp_path / "external-build"
    packet.build_receipt.parent.rename(external_build)
    try:
        packet.build_receipt.parent.symlink_to(external_build, target_is_directory=True)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"directory symlinks are unavailable on this platform: {exc}")

    with pytest.raises(NativePacketError, match="real packet build"):
        create_fixture_native_packet(_native_request(packet, receipt.path))
    assert not packet.native_dir.exists()


def test_policy_rejects_duplicate_component_ids_and_ledgers_unused_rules(
    tmp_path: Path,
) -> None:
    duplicate_packet = _build_synthetic_packet(tmp_path / "duplicate/packet")
    duplicate_policy_path = duplicate_packet.root / "inputs/component-policy.json"
    duplicate_policy = json.loads(duplicate_policy_path.read_text(encoding="utf-8"))
    duplicate_rule = dict(duplicate_policy["rules"][0])
    duplicate_rule["file_paths"] = []
    duplicate_rule["toc_sources"] = []
    duplicate_policy["rules"].append(duplicate_rule)

    with pytest.raises(ComponentInventoryError, match="component IDs must be unique"):
        generate_component_ledger(
            _rewrite_policy_and_receipt(duplicate_packet, duplicate_policy)
        )

    unused_packet = _build_synthetic_packet(tmp_path / "unused/packet")
    unused_policy_path = unused_packet.root / "inputs/component-policy.json"
    unused_policy = json.loads(unused_policy_path.read_text(encoding="utf-8"))
    unused_policy["non_component_rules"].append(
        {"classification": "zzz-unused", "file_paths": []}
    )

    unused_ledger = generate_component_ledger(
        _rewrite_policy_and_receipt(unused_packet, unused_policy)
    )

    assert unused_ledger.release_status == "FAIL"
    assert any(
        item.code == "unused-non-component-rule" for item in unused_ledger.unresolved
    )


@pytest.mark.parametrize(
    ("mutation", "expected_error"),
    [
        ("duplicate", "notice source destinations must be unique"),
        ("source-escape", "notice_sources.source_path"),
        ("destination-escape", "notice_sources.destination_path"),
        ("unused", "notice_sources must cover notice_paths exactly"),
        ("digest-mismatch", "notice_sources SHA-256 must match notice_sha256"),
    ],
)
def test_shared_policy_rejects_invalid_or_unused_notice_sources(
    tmp_path: Path,
    mutation: str,
    expected_error: str,
) -> None:
    packet = _build_synthetic_packet(tmp_path / "packet")
    policy_path = packet.root / "inputs/component-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    sources = policy["rules"][0]["notice_sources"]

    if mutation == "duplicate":
        sources.append(dict(sources[0]))
    elif mutation == "source-escape":
        sources[0]["source_path"] = "../outside-license.txt"
    elif mutation == "destination-escape":
        sources[0]["destination_path"] = "../outside-license.txt"
    elif mutation == "unused":
        sources[0]["destination_path"] = "THIRD_PARTY_LICENSES/unused.txt"
    elif mutation == "digest-mismatch":
        sources[0]["sha256"] = "0" * 64
    else:  # pragma: no cover - parametrization is the closed mutation contract.
        raise AssertionError(f"unknown mutation: {mutation}")

    with pytest.raises(ComponentInventoryError, match=expected_error):
        generate_component_ledger(_rewrite_policy_and_receipt(packet, policy))
