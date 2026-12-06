"""Full-scope candidate ACVP grading: profiles, injections and calibration inputs (no Docker)."""

import json

import pytest

from pqc_bench.acvp import candidate
from pqc_bench.paths import BENCH

ROWS = {
    row["instance_id"]: row
    for row in (json.loads(line) for line in (BENCH / "instances.jsonl").read_text().splitlines()
                if line.strip())
}


def test_profiles_cover_every_instance_and_the_published_totals():
    assert set(candidate.PROFILES) == set(ROWS)
    for iid, profile in candidate.PROFILES.items():
        assert profile.repo == ROWS[iid]["repo"], iid
    assert sum(p.published_cases for p in candidate.PROFILES.values()) == 9591 + 720 * sum(bool(p.seed_adapter) for p in candidate.PROFILES.values())
    assert sum(p.registered_cases for p in candidate.PROFILES.values()) == 7980


@pytest.mark.parametrize("iid", sorted(candidate.PROFILES))
def test_injections_apply_and_reproduce_the_recorded_evidence(iid, tmp_path):
    profile = candidate.PROFILES[iid]
    injections, overrides = candidate.profile_injections(profile)
    applied = candidate.stage_drivers(injections, tmp_path / "drivers")
    plans = candidate.plan_sets(profile, overrides)
    assert [p.algorithm for p in plans] == list(profile.algorithms)
    assert all(not p.driver.group_filter and not p.driver.unsupported_reason for p in plans)
    if profile.evidence:
        # Historical evidence binds the original recipe; TR1 has separate calibration.
        if profile.seed_adapter:
            original, _ = profile.recipe(candidate.load_runner(profile.runner) if profile.runner else None)
            applied = candidate.stage_drivers(original, tmp_path / "historical-drivers")
        evidence = json.loads((candidate.EVIDENCE_DIR / profile.evidence).read_text())
        recorded = evidence.get("injected_drivers") or {}
        for relative, digest in applied.items():
            if relative in recorded:
                value = recorded[relative]
                expected = value if isinstance(value, str) else value.get("sha256")
                assert digest == expected, (iid, relative)


@pytest.mark.parametrize("iid", sorted(ROWS))
def test_every_instance_binds_to_its_acvp_issue_interface(iid):
    contract = candidate.interface_contract(ROWS[iid])
    assert contract["source"] == "acvp_issue" and contract["interface"]


def test_calibration_applies_the_test_patch_first_only_on_reviewed_splits():
    from pqc_bench.manual_splits import reviewed_split

    for iid, row in ROWS.items():
        labels = [label for label, _ in candidate.gold_plus_acvp_patches(row)]
        split = reviewed_split(row) is not None
        assert labels[0] == ("test" if split else "gold"), iid
        assert labels[-1] == ("acvp" if (row.get("acvp_patch") or "").strip() else "gold"), iid
    assert sum(reviewed_split(r) is not None for r in ROWS.values()) == 3


class NoDocker(candidate.Docker):
    """Fails the test if grading ever reaches Docker."""

    def start(self, *args, **kwargs):
        raise AssertionError("docker must not be called")

    def image_id(self, image):
        raise AssertionError("docker must not be called")


def test_missing_vendored_crates_refuse_to_start(tmp_path):
    # Only the RustCrypto driver builds against vendored crates.
    iid = "RustCrypto__signatures-877"
    with pytest.raises(candidate.ConfigError, match="vendored crates"):
        candidate.grade_candidate(
            instance_id=iid, row=ROWS[iid], image="unused", output=tmp_path / "o",
            patches=[("candidate", b"")], mode="candidate", deps_dir=tmp_path / "no-deps",
            docker=NoDocker(),
        )
