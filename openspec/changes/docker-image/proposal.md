# Proposal: Optional Docker application image

## Why

On 2026-12-17 the user chose to add an application image for X11 forwarding as
an optional build artifact beside the native packages. The repository holds
real QC data beside the source (`projects/`, `projects.json`, settings and
templates), so the image must be built in a way that cannot carry that data
into the build context or the image. Native installers and the source checkout
with `.venv` stay the primary delivery paths.

## What changes

- Add `Dockerfile` (multi-stage, `python:3.10-slim-bookworm`, Qt xcb system
  libraries and Noto CJK fonts measured inside the container, unprivileged
  runtime user, application state under `/data`).
- Add `.dockerignore` as an allowlist: exclude everything, re-include only
  `easyqc.py`, `requirements.txt`, `core/`, `gui_qt/`, `models/`, `utils/`.
- Add `scripts/build_docker_image.py` (build, verify contents, offscreen
  import smoke, `--version`, size report) and expose it as
  `python build.py --docker-image`; PyInstaller and release paths are
  unchanged.
- Add `docker/verify_image_contents.py`, the check that runs inside a one-off
  container with nothing mounted and no network.
- Document the artifact and its unverified X11 launch in the installation
  guide and the architecture decisions.

## Impact

- New files only, plus one option in `build.py`; no change to `easyqc.py`,
  `core/`, `gui_qt/`, `models/`, `utils/`, project data or schemas.
- New tests in `tests/test_scripts/test_build_docker_image.py`, including a
  real-Docker check of what the daemon receives from this repository.
- `docs/architecture-decisions.md` and
  `docs/guide/04-installation-and-project-management.md` no longer say Docker
  is unused: the image is optional, not a daily desktop delivery path.
- Not in scope: pushing the image, CI workflows, external viewers in the
  image, Wayland.

## Approval

Requested by the user on 2026-12-17: application image for X11 forwarding,
built and verified locally, Git left for the user to review.
