# Licensing and attribution

Original project code is MIT-licensed under the root `LICENSE`. This grant does
not relicense upstream patches, test fixtures, PDFs, container contents, search
records, or model weights. Preserve their notices when redistributing them.

`third_party/manifest.json` identifies license files retrieved at each task's
base commit, with source URLs and SHA-256 hashes. Identical copies are shared within each
repository; differing versions retain separate files. These copies cover the selected
repositories; they are not a complete inventory of every container dependency.
RustCrypto's ML-DSA crate has its own Apache-2.0/MIT license files. liboqs notes
that individual third-party components can have separate licenses. OpenJDK's
license and classpath exception must be read together; its legal directory and
container toolchains also need to accompany any binary redistribution.

| Material | Release treatment |
| --- | --- |
| Upstream implementation/test patches | Retain upstream notices; distinct license copies are bundled and mapped to each base commit. |
| FIPS publications and extracted text | Retain NIST attribution and source links in `specs/SOURCES.md`; the project MIT license does not apply. |
| ACVP vectors | Fetch exact hashes from NIST; vector payloads are not committed. The ACVP-Server repository does not declare a repository license. |
| ColQwen2 adapter and base weights | Download pinned revisions; do not bundle weights. The adapter model card declares Apache-2.0. |
| Scraped GitHub records | Treat as third-party source material, not MIT project code. A compact membership projection supports counting without republishing PR bodies. |
| Generated patches and trajectories | Preserve upstream notices in reproduced source and review provider terms before public redistribution. |
| Docker images | Reviewers build locally from public base images and upstream sources. No benchmark image binaries are included in the release. Preserve component notices when redistributing any later builds. |

The local full search archive is retained for verification. The public release
uses the membership projection; any full-text redistribution requires a separate
review. No claim of blanket redistribution rights is made for these files.

Sources: [MIT license](https://opensource.org/license/mit),
[NIST ACVP-Server](https://github.com/usnistgov/ACVP-Server),
[ColQwen2 model card](https://huggingface.co/vidore/colqwen2-v1.0).
