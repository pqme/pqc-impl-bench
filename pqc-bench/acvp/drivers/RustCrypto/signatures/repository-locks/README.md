# Offline repository dependencies

`base/Cargo.lock` is from RustCrypto base commit
`9265f5c2b6c04cd17da6b6769c605d7da83d34f2`; `reference/Cargo.lock` is from the
base plus frozen test and gold patches.

`fetch_acvp_deps.py` vendors crates from these and the driver's lockfile, checking
package checksums. This includes dependency versions used by the repository as
well as the reference driver. These files are cache inputs, not Cargo workspaces.
