"""Structured import report shared by validation, dry runs and real imports."""

from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class EntityStats:
    created: int = 0
    filled: int = 0
    unchanged: int = 0
    differing_kept: int = 0


@dataclass
class ImportReport:
    dataset_code: str
    manifest_sha256: str = ""
    dry_run: bool = False
    status: str = "pending"
    validation: dict = field(default_factory=dict)
    stats: dict[str, EntityStats] = field(default_factory=lambda: defaultdict(EntityStats))
    differences: list[dict] = field(default_factory=list)
    identity_flags: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.status in ("succeeded", "dry_run")

    def as_dict(self) -> dict:
        return {
            "dataset_code": self.dataset_code,
            "manifest_sha256": self.manifest_sha256,
            "dry_run": self.dry_run,
            "status": self.status,
            "errors": self.errors,
            "stats": {k: v.__dict__ for k, v in sorted(self.stats.items())},
            "differences_kept_existing": self.differences[:200],
            "difference_count": len(self.differences),
            "identity_flags": self.identity_flags,
            "validation": {
                "ok": self.validation.get("ok"),
                "errors": self.validation.get("errors", [])[:50],
                "checks_failed": [
                    c for c in self.validation.get("checks", []) if c["status"] == "fail"
                ],
                "documented_conflicts": [
                    c["name"]
                    for c in self.validation.get("checks", [])
                    if c["status"] == "documented_conflict"
                ],
            },
        }
