Portable Linux kitty and standalone kitten builds from this tag.

Changes in v0.51.1.1:

- Prevent bidirectional text flickering in Neovim after overwriting image placeholders.
- Update Go toolchain to 1.26.12 and OpenSSL to 3.5.10.

- **kitty:** Linux amd64/arm64 bundles (`.txz`).
- **kitten:** Linux amd64, arm64, arm, and 386.
- **Source:** `.tar.xz` including HTML documentation and man pages.
- **Verification:** `SHA256SUMS` and an SPDX dependency SBOM.

Linux bundles include the Python runtime and application dependencies. As with upstream builds, they need system graphics, fontconfig, and D-Bus libraries. Downloaded standalone kitten files may need `chmod +x` before use.
