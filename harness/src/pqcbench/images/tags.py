"""Docker image names: *source* (GHCR, pinned by digest), *task* (scrubbed), *agent*.

The source reference always comes from the dataset: tags are mutable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LOCAL_TASK_REPO = "pqcbench/task"
LOCAL_AGENT_REPO = "pqcbench/agent"

_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
_REF = re.compile(
    r"^(?P<repository>[a-z0-9][a-z0-9._/-]*?)(?::(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}))?"
    r"@(?P<digest>sha256:[0-9a-f]{64})$"
)


@dataclass(frozen=True)
class ImageRef:
    repository: str
    tag: str | None
    digest: str

    @property
    def pinned(self) -> str:
        """Pull/run by digest only; the tag is informational."""
        return f"{self.repository}@{self.digest}"


def parse_pinned_ref(reference: str) -> ImageRef:
    match = _REF.match(reference.strip())
    if not match:
        raise ValueError(f"not a digest-pinned image reference: {reference!r}")
    return ImageRef(match.group("repository"), match.group("tag"), match.group("digest"))


def slug(instance_id: str) -> str:
    """Lowercase, Docker-tag-safe form of an instance id."""
    return re.sub(r"[^a-z0-9._-]", "-", instance_id.lower())


def _checked(tag: str) -> str:
    if not _TAG.fullmatch(tag):
        raise ValueError(f"invalid docker tag {tag!r}")
    return tag


def _short_digest(digest: str) -> str:
    hexpart = digest.split("sha256:")[-1]
    if not re.fullmatch(r"[0-9a-f]{12,64}", hexpart):
        raise ValueError(f"unexpected image digest {digest!r}")
    return hexpart[:12]


def task_base_ref(instance_id: str, source_digest: str, scrub_sha256: str) -> str:
    """Local tag for the scrubbed image, keyed by source digest and scrub-script hash."""
    tag = f"{slug(instance_id)}-{_short_digest(source_digest)}-{scrub_sha256[:8]}"
    return f"{LOCAL_TASK_REPO}:{_checked(tag)}"


def agent_ref(instance_id: str, source_digest: str, scrub_sha256: str, sdk_version: str) -> str:
    sdk = re.sub(r"[^A-Za-z0-9_.-]", "-", sdk_version)
    tag = f"{slug(instance_id)}-{_short_digest(source_digest)}-{scrub_sha256[:8]}-oh{sdk}"
    return f"{LOCAL_AGENT_REPO}:{_checked(tag)}"
