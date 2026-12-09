# Third-party notices

Orange is licensed under the MIT License. Third-party software, fonts, workflow-template material, and external model weights keep their own licenses.

## Lucide

`static/lucide.min.js` is Lucide v1.11.0.

ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

Portions of Lucide are derived from Feather Icons and are licensed under MIT:

Copyright (c) 2013-present Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Upstream: https://github.com/lucide-icons/lucide

## WaveSurfer.js

`static/wavesurfer.min.js` is WaveSurfer.js v7.12.12.

BSD 3-Clause License

Copyright (c) 2012-2023, katspaugh and contributors
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.

* Neither the name of the copyright holder nor the names of its
  contributors may be used to endorse or promote products derived from
  this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

Upstream: https://github.com/katspaugh/wavesurfer.js

## ComfyUI workflow template material

Some curated workflow and preview material is adapted from Comfy-Org's `workflow_templates` repository.

MIT License

Copyright (c) 2023-present Comfy Org

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Upstream: https://github.com/Comfy-Org/workflow_templates

## Vendored fonts

Orange vendors several theme title fonts for offline use. Their original license texts are checked in under `static/fonts/licenses/`.

- Permanent Marker - Apache-2.0
- Jersey 25 - SIL Open Font License 1.1
- Sacramento - SIL Open Font License 1.1
- Fraunces - SIL Open Font License 1.1
- Faculty Glyphic - SIL Open Font License 1.1

See `static/fonts/README.md` for the source mapping.

## ComfyUI

Orange interoperates with ComfyUI as a separate application through its HTTP and WebSocket APIs. ComfyUI is licensed under GPL-3.0.

Upstream: https://github.com/Comfy-Org/ComfyUI

## Curated model downloads

Orange's MIT License does not grant rights to model weights downloaded by curated workflow packs. Those files remain subject to the model authors' licenses and terms. Users are responsible for confirming that their intended use is permitted.

As of Orange v1.1.0, the curated packs include:

- Z-Image Turbo - model files are published through Comfy-Org under Apache-2.0.
- SeedVR2 - model files are published through Comfy-Org under Apache-2.0.
- Krea 2 Turbo - Krea 2 Community License. Commercial use under the community license is limited to users or organizations below the license's stated revenue threshold; larger commercial users require an enterprise license from Krea.
- FLUX.2 Klein 9B - the Black Forest Labs checkpoint used by the Klein pack is under the FLUX Non-Commercial License unless separate commercial rights are obtained.

- LTX 2.5 - diffusion weights are published under the LTX-2.x Community License Agreement; the text encoder and other components retain their own upstream terms.
- Qwen Image 2.1 Turbo Edit - the diffusion model repository identifies the Qwen research license. The separately sourced madebyollin texture-fix VAE and text encoder retain their upstream terms.
- MOSS-Image - the Comfy-Org model repository identifies Apache-2.0; the pack's text encoder and VAE retain their upstream terms.

Model-license sources:

- https://huggingface.co/Comfy-Org/z_image_turbo
- https://huggingface.co/Comfy-Org/SeedVR2
- https://huggingface.co/Comfy-Org/Krea-2
- https://huggingface.co/black-forest-labs/FLUX.2-klein-9b-kv-fp8

- https://huggingface.co/Lightricks/LTX-2.5
- https://huggingface.co/Comfy-Org/Qwen-Image-2.1
- https://huggingface.co/madebyollin/texture-fix-vae-for-qwen-image-2.1
- https://huggingface.co/Comfy-Org/MOSS-Image

This file is provided to make license boundaries visible. It is not legal advice.
