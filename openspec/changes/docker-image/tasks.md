# Docker application image tasks

- [x] DI-01: Measure base image pull, PyPI and Debian reachability from inside a container.
- [x] DI-02: Measure the `.dockerignore` allowlist semantics and the effective build context on Docker 28.1.1.
- [x] DI-03: Measure the Qt xcb library closure with `ldd` and `QT_DEBUG_PLUGINS=1`; add CJK fonts and verify glyph coverage.
- [x] DI-04: Normalize copied permissions (working-tree ACLs and 0600 files defeat `COPY --chmod`).
- [x] DI-05: Add `scripts/build_docker_image.py`, `docker/verify_image_contents.py` and the `build.py --docker-image` option, test first.
- [x] DI-06: Build `easyqc:<EASYQC_VERSION>` locally; verify forbidden paths, offscreen import and `--version` in one-off containers.
- [x] DI-07: Start the full GUI on an in-container Xvfb server and run the non-GUI test lane in the image.
- [x] DI-08: Update the architecture decision, the installation guide and the README install section.
- [ ] DI-09: Verify the `docker run` command in a real X11 session (unverified: no display session on the build machine).
- [x] DI-10: Log in to a registry, tag and push (the user logged in; `ghcr.io/chongjing-luo/easyqc:1.2.0` and `:latest` pushed 2026-12-18 09:37, rebuilt from the working tree first).
