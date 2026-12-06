"""Static PQC family and per-instance benchmark classifications."""

from __future__ import annotations

from pqc_bench.catalog import column as catalog_column


# PQC primitive/family classification. We match only the PR *title* and the *repo
# name* (both focused signals). Diff-context fields (chunkKeywords, changedFilePaths)
# are deliberately NOT used: in an algorithm-heavy repo they mention every primitive
# and would tag almost everything as ML-KEM/ML-DSA. An instance can still touch
# several families (a hybrid, or a CNSA/policy PR), so all matches are "|"-joined in
# a fixed order. `general/infra` = no specific algorithm (constant-time / build /
# test-harness / cross-cutting API plumbing).
_PQC_FAMILIES = [
    ("ML-KEM", ("ml-kem", "mlkem", "ml_kem", "kyber")),
    ("ML-DSA", ("ml-dsa", "mldsa", "ml_dsa", "dilithium")),
    ("SLH-DSA/SPHINCS+", ("sphincs", "slh-dsa", "slhdsa", "slh_dsa")),
    ("Falcon", ("falcon", "fn-dsa", "fndsa")),
    ("FrodoKEM", ("frodo",)),
    ("HQC", ("hqc",)),
    ("BIKE", ("bike",)),
    ("Classic-McEliece", ("mceliece",)),
    ("NTRU", ("ntru", "sntrup")),
    ("LMS/XMSS", ("lms", "xmss")),
    ("SNOVA", ("snova",)),
    ("MAYO", ("mayo",)),
    ("UOV", ("uov",)),
    ("ThreeBears", ("threebears", "babybear", "mamabear", "papabear")),
    ("CSIDH", ("csidh",)),  # isogeny-based (commutative supersingular-isogeny DH)
    ("NewHope", ("newhope",)),  # ring-LWE KEM (NIST round-2)
    ("Rainbow", ("rainbow",)),  # multivariate signature (NIST round-3; layered UOV)
    ("Saber", ("saber",)),  # MLWR lattice KEM (NIST round-3 finalist)
    ("hybrid", ("hybrid", "x25519mlkem", "x25519_mlkem", "x25519kyber", "cnsa", "x448")),
]

# Repos named after a general crypto library (not the PQC primitive) where the repo
# name would otherwise mis-tag every instance.
_REPO_NAME_IGNORE = {"dedis/kyber"}

# Explicit family for instances whose title/repo don't name the primitive but whose
# change is unambiguously a specific PQC family (verified from the patch/tests).
_FAMILY_BY_INSTANCE = catalog_column("family_override")


# Specification revision implemented by each frozen instance in the default
# NIST-standardized-family export. This is intentionally instance-level: family
# names alone cannot distinguish final ML-KEM/ML-DSA/SLH-DSA from IPD or legacy
# Kyber/Dilithium/SPHINCS+ revisions.
_NIST_REVISION_STATUS_BY_INSTANCE = catalog_column("nist_revision")


# Scope of the command used for the frozen benchmark run, not the optional
# `full_test_command`. Keep this explicit: command-string heuristics cannot
# reliably distinguish a complete component suite from a handful of selected
# tests. New instances intentionally surface as "unknown" until classified.
_TEST_SCOPE_BY_INSTANCE = catalog_column("test_scope")


# How directly each PR touches the PQC algorithm itself. Two algorithm-level classes
# (implements = writes algorithm code that wasn't there; fixes-algorithm = corrects
# an existing implementation's correctness/spec/validation), two ecosystem classes
# (migration = adopt/switch to a PQC scheme in an app/protocol; integration = API /
# protocol / serialization / config / tooling around a consumed primitive), and
# non-pqc (matched the crypto filters but the change is classical crypto or app
# logic). Hand-labelled from the patch/tests; see the taxonomy notes in the paper.
_PQC_RELATION_BY_INSTANCE = catalog_column("pqc_relation")


# Set disabled in instances.catalog.json to exclude an instance from selection
# while retaining its source row for later restoration.
TEMPORARILY_DISABLED_INSTANCE_IDS: set[str] = {
    iid for iid, disabled in catalog_column("disabled").items() if disabled
}
