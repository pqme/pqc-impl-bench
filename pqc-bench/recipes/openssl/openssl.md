# openssl/openssl

PR #26715 is split into two sequential tasks:

- `openssl__openssl-26715-a`: ML-DSA, graded with `test_ml_dsa` (47 individual cases).
- `openssl__openssl-26715-b`: ML-KEM, graded with `test_internal_ml_kem` and
  `test_evp_extra_ml_kem` (7 individual cases). Its base already includes ML-DSA.

Each task override matches its frozen grading command. The command checks that
its PR test recipe exists, configures the build, regenerates error tables with
`make errors`, and builds and tests with four jobs. The existence guard prevents
R1 from reporting a synthetic pass before the test patch is applied.

The repository default retains the historical combined command. `full_test_command`
runs the broader OpenSSL suite; it is not the grading selection for either task.
