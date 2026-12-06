# Frozen ACVP experiments

These runners produced the reference diagnostics under
[findings/evidence/](../findings/evidence/). They apply gold and, where needed,
reference modifications. Use [candidate grading](../README.md) for model patches.

Evidence pins runner, patch, and transformed-driver hashes. Editing those inputs
requires rerunning the affected experiment and reviewing new evidence; do not
change hashes just to pass validation. Check with:

```bash
python3 -m pytest pqc-bench/tests/test_acvp_patches.py pqc-bench/tests/test_acvp_full_scope.py -q
```

Shared runners cover supplied-mu (`external_mu.py`), internal-message
(`internal_api.py`), key handling (`key_handling.py`), and complete diagnostic
scope (`full_scope.py`). Each instance script defines its inputs and has `--help`.

`libcrux_internal_api.py` is retained only as a dependency of `orion_dsa_full.py`;
libcrux is not a task in this dataset. See the [patch catalog](../patches/README.md)
for patch order and upstream references.
