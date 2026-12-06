"""Fixtures shared by the driver tests: a valid driver file and an enforced issue."""

from __future__ import annotations

VALID = """
[vector_sets."ML-KEM-keyGen-FIPS203"]
source = "acme/lib/mlkem_keygen.go"
dest = "/repo/acvpdriver/main.go"
build = "go build -o /tmp/acvp-driver ./acvpdriver"
run = "/tmp/acvp-driver {prompt}"
interface_stability = "strong"
"""

ENFORCED_ISSUE = """---
instance_id: acme__lib-1
model_visible_sections: [Problem Statement, Interface]
model_visible_enforcement: inference-loader
---
# Example task

## Problem Statement

Implement the feature.

## Interface

Provide `RequiredFunction`.

---

Private notes.
"""
