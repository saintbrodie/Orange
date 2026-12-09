# Managed ComfyUI

Orange pins a tested ComfyUI revision in `runtime/managed-runtime.json`. Pinokio owns installation, dependency updates, and rollback. Orange does not change external ComfyUI installations.

## Updating in Pinokio

- **Update Orange** updates Orange without moving ComfyUI.
- **Update ComfyUI (Orange-tested)** switches to Orange's tested revision.
- **Update ComfyUI to Latest (Advanced)** switches to upstream's untested revision.
- **Rollback ComfyUI** restores the previous revision.

An older managed install is adopted without moving its current revision. After an update, Orange checks installed workflows at startup. Open **Admin → General Settings → Backends** to see the current and Orange-tested revisions, update channel, previous revision, and validation result. If validation fails, rollback is manual.

## Maintainers: validate a new pin

Run `python scripts/verify_comfyui_runtime.py --help` for options. Use a separate ComfyUI checkout with the candidate's pinned dependencies, launched using its absolute `main.py` path on a dedicated loopback port. Use a configuration covering every curated pack. Add `--smoke` to generate and decode test outputs; use `--video-python` to point video decoding at the candidate's Python environment.

Promote with `--smoke --promote` only after every configured tool passes and all curated packs are covered. This tests workflow execution and output retrieval, not install experience, visual quality, or the browser UI.

Keep the detailed report in the ignored `runtime/verification/` directory. The tracked verification record contains only the tested backend revision, check time, and outcome. Review the publish diff before updating the pin; keep machine-local details out of the repository.
