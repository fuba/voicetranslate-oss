# Third-party notices

VoiceTranslate itself is licensed under the MIT License, but the following
external software, models, and voices are subject to their respective
providers' terms. This document does not replace the full license texts. Always
check the upstream documentation for the version you use or redistribute.

| External component | Purpose in this configuration | Where to verify the license or terms |
| --- | --- | --- |
| whisper.cpp | Whisper ASR server | [whisper.cpp LICENSE (MIT)](https://github.com/ggml-org/whisper.cpp/blob/master/LICENSE) |
| Whisper model | `large-v3-turbo-q5_0` speech recognition model | [OpenAI Whisper README](https://github.com/openai/whisper/blob/main/README.md#license) (the code and model weights are MIT) |
| llama.cpp | OpenAI-compatible translation server | [llama.cpp LICENSE (MIT)](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE) |
| amd-strix-halo-toolboxes image | Translation container that includes llama.cpp and the GPU runtime | [upstream repository](https://github.com/kyuz0/amd-strix-halo-toolboxes). Since a repository-wide license notice cannot currently be verified, limit use to reference and execution for now, and confirm the terms of all elements in the image with the author before mirroring or redistributing |
| Agents-A1-4B | Translation model | [model card (Apache-2.0)](https://huggingface.co/InternScience/Agents-A1-4B) and [official Q8_0 GGUF repository](https://huggingface.co/InternScience/Agents-A1-4B-Q8_0-GGUF). Compose pins revision `a5d63881e0ca8eee3c0f14663a5fa2a2c55e1b54` and SHA-256 `c327f66e820dae550bd230394595071c79f48c88d411b452d013ee4b5999fcea` |
| VOICEVOX Engine | Japanese speech synthesis HTTP service | The LGPL-3.0 or another license for [VOICEVOX Engine](https://github.com/VOICEVOX/voicevox_engine), plus the bundled dependencies |
| VOICEVOX-generated audio | Use of synthesized WAV output | [VOICEVOX Terms of Use](https://voicevox.hiroshiba.jp/term/) |
| Zundamon voice source material | Speaker audio for speaker ID 3 | [Zundamon voice source material terms](https://www.zunko.jp/con_ongen_kiyaku.html). The required credit is `VOICEVOX:ずんだもん` |

## Distribution guidance by form

- If you distribute source code only: include the root `LICENSE` and this document.
- If you distribute `compose.yml`: referenced images and models are not automatically covered by MIT.
- If you distribute the gateway container: collect license information for the Python runtime and installed dependency packages via an SBOM or similar, and attach the required license texts and NOTICE files.
- If you mirror, modify, and redistribute the inference image: verify the redistribution terms for every package, model, and native library in the image. In particular, `amd-strix-halo-toolboxes` does not appear to have an explicit project license in the upstream repository, so do not bundle it with this project's distribution artifacts until that can be confirmed.
- If you bundle a model: record the exact source, revision, checksum, conversion procedure, and license.
- If you distribute or publish generated audio: verify the VOICEVOX and character voice terms, credits, and usage restrictions.

## Direct application dependencies

The gateway's direct dependencies are defined by `server/pyproject.toml`, and
the Chrome extension's development dependencies are defined by
`extension/package.json`. When building public binaries or containers, generate
an SBOM that includes resolved transitive dependencies and verify the licenses
of the versions that were actually bundled.
