# openjdk/jdk

The OpenJDK 24 development tree at the upstream JEP 497 integration changeset.

## Build

Building JDK N requires JDK N-1 as the boot JDK; Temurin 23 supplies it at
`/opt/java/openjdk`. `repo_url` is a full clone (about 1.4 GB of history). It
was a blobless partial clone (`--filter=blob:none`) until 2026-11-16; the images
were rebuilt as full clones so their git object store is complete.

The long `system_packages` list is the JDK's own X11, fontconfig, cups and ALSA
build dependencies, plus `jtreg7` for the test harness.

## openjdk__jdk-21364 (repo default)

The base already contains the shared ACVP ML-DSA harness. The test patch adds the
FIPS 204 keyGen/sigGen/sigVer projections; at R2 the provider algorithm is absent
and `Launcher` fails, while at R3 the new Sun provider implementation passes all
three projection sets.

The broad command widens to the complete JDK security-provider tree.

## openjdk__jdk-21478

JEP 496 uses the same shared ACVP launcher and the same provider-wide regression
suite as JEP 497; it only selects the FIPS 203 ML-KEM projections instead.
