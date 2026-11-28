# VoiceTranslate Licensing Guide

This page summarizes the license information you should review when using,
modifying, or redistributing VoiceTranslate.
This is not legal advice. When distributing the software, also verify the latest
licenses and terms for each component you use.

## VoiceTranslate Core

The source code and documentation created specifically for this repository are
provided under the [MIT License](https://opensource.org/license/mit) listed in
the root `LICENSE` file. You may use, copy, modify, merge, publish, distribute,
sublicense, and sell the software, provided that you retain the copyright notice
and the full license text in copies or substantial portions of the software.
The software is provided without warranty.

License placement for each distribution format is as follows.

| Distribution | License location |
| --- | --- |
| Git repository | Root `LICENSE` |
| Chrome extension ZIP | `LICENSE` inside the ZIP |
| Python wheel / gateway container | Python package metadata and `/app/LICENSE` inside the image |

## Outside the Scope of MIT

VoiceTranslate's MIT License does not relicense the container images pulled by
Compose, the models fetched or referenced at runtime, the VOICEVOX Engine, audio
libraries, or generated speech.
The main third-party components and their references are summarized in
`THIRD_PARTY_NOTICES.md` in the source distribution.

Pay particular attention to the following points.

- Whisper and the translation model weights are not included in the repository.
  If you bundle or redistribute models, record the source, revision, checksum,
  model card, and license for each distributed artifact.
- The VOICEVOX Engine uses a license separate from this project. If you copy,
  modify, or redistribute the image, confirm the terms for the Engine itself and
  for any bundled libraries.
- If you use or publish generated speech for Zundamon, follow the applicable
  audio-source usage terms and display at least the `VOICEVOX:ずんだもん` credit.
- Python and JavaScript dependencies are also governed by their respective
  upstream licenses.

## Major Third-Party Components

| External component | Main terms / reference |
| --- | --- |
| whisper.cpp | [MIT License](https://github.com/ggml-org/whisper.cpp/blob/master/LICENSE) |
| Whisper model weights | The [OpenAI Whisper README](https://github.com/openai/whisper/blob/main/README.md#license) provides the code and weights under MIT |
| llama.cpp | [MIT License](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE) |
| Agents-A1-4B | The [model card](https://huggingface.co/InternScience/Agents-A1-4B) and [official Q8_0 GGUF repository](https://huggingface.co/InternScience/Agents-A1-4B-Q8_0-GGUF) identify the model as Apache-2.0. The Compose source is revision-pinned and SHA-256 verified |
| amd-strix-halo-toolboxes image | Because the [upstream repository](https://github.com/kyuz0/amd-strix-halo-toolboxes) does not provide an explicit project-wide license that can be confirmed, verify the author's terms and the terms for every element inside the image before mirroring or bundling it |
| VOICEVOX Engine | The LGPL-3.0 or alternative license stated in the [upstream repository](https://github.com/VOICEVOX/voicevox_engine), plus the terms of bundled dependencies |
| VOICEVOX-generated speech | [VOICEVOX Terms of Use](https://voicevox.hiroshiba.jp/term/) |
| Zundamon voice source material | [Zundamon voice source material terms](https://www.zunko.jp/con_ongen_kiyaku.html) and the `VOICEVOX:ずんだもん` credit |

## Pre-Publication Checklist

1. Do not include `.env`, `secrets/`, `models/`, or `logs/` in published artifacts.
2. Use `git ls-files` and `git grep` to confirm there are no secrets, internal hostnames, or personal absolute paths.
3. Include `LICENSE` and `THIRD_PARTY_NOTICES.md` in source distributions.
4. If you bundle containers or models, re-check the full license text, NOTICE requirements, and source-availability obligations that apply.
5. For videos, applications, or datasets that include generated speech, display the required audio credits and usage terms.
6. If you also publish historical Git history, scan the full history, not just the current tree, for secrets.

You can create a public source archive without secret values by using `git archive`
on tracked files only.

```sh
git archive --format=tar.gz --output=voicetranslate-source.tar.gz HEAD
```

## Display Example

On the app's About screen or distribution page, you can separate the core and the
voice credit as shown below.

```text
VoiceTranslate: MIT License
Audio credit: VOICEVOX:ずんだもん
Third-party notices: THIRD_PARTY_NOTICES.md
```
