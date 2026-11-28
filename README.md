# VoiceTranslate

This is a Manifest V3 extension and Docker service stack that locally
transcribes and translates audio from the current Chrome tab, then renders
subtitles and plays audio back on the page.

## Components

- Chrome extension: `tabCapture`, Offscreen Document, AudioWorklet, compact subtitles, adaptive speech-rate playback
- gateway: PCM16 streaming, VAD, subtitle stabilization, translation control
- ASR: `whisper.cpp` + `large-v3-turbo-q5_0` + Vulkan
- Translation: `llama.cpp` + Agents-A1-4B Q8_0 (thinking off, dedicated Compose service)
- Speech synthesis: VOICEVOX Engine 0.25.1 CPU build
- HTTPS/WSS: any TLS reverse proxy

Audio is processed in memory as 16 kHz mono PCM and is never written to files.

## Using the API from other applications

From an intranet server, a desktop application, or a browser application with a
backend relay, you can send PCM audio to `/ws` on the configured public URL and
use recognition, translation, and speech synthesis.

For connection, authentication, audio format, all events, a Python client
example, Origin configuration, reconnection, capacity planning, and monitoring,
refer to the web-based API integration guide at `/guide/api` on the running
service. Set the public URL in `.env` via `PUBLIC_BASE_URL`.
The source document with the same content is [docs/api.md](docs/api.md).

## Startup

The ASR and translation services in this `compose.yml` are for AMD GPUs, and
the host must provide `/dev/kfd` and `/dev/dri/renderD128`. Set `GPU_DEVICE_GID`
to the GID of the group that can access the render device.

```sh
getent group render
stat -c '%g' /dev/dri/renderD128
```

The public page and WebSocket require a TLS reverse proxy. The proxy must
preserve the public Host header and forward the WebSocket upgrade together with
`X-Forwarded-Proto: https` to the gateway. Restrict `FORWARDED_ALLOW_IPS` to
only proxy source addresses that are visible from the gateway. If you connect
through a proxy on another host, constrain `GATEWAY_BIND_ADDRESS` to the host
interface IP reachable from that proxy, and also allow 8765/tcp only for the
proxy in your network ACL.

The frontend bridge uses the fixed `172.28.0.0/24` subnet so its gateway does
not change after `docker compose down`, which would invalidate the trusted
proxy address. If that subnet conflicts with another local network, change
`FRONTEND_SUBNET`, `FRONTEND_GATEWAY`, and the matching gateway entry in
`FORWARDED_ALLOW_IPS` together before starting the stack.

```sh
cp .env.example .env
# Adjust the public HTTPS URL and the UID/GID for your environment
./bin/start
curl http://localhost:8765/healthz
```

On first launch, about 548 MB of Whisper model data is downloaded into
`models/`. The 4.48 GB translation model is downloaded from a revision-pinned
source, checked against its SHA-256 digest, and atomically installed into the
Compose-managed `translation-model` volume. A valid existing model is reused;
a missing or corrupt model is restored the next time `./bin/start` runs. A
second verified copy is kept in this project's ignored `models/` directory, so
deleting or pruning the Compose volume does not require another network
download. The active volume and backup are both independent of other projects.
They survive `docker compose down`; `docker compose down --volumes` removes the
active copy, which is rebuilt from the backup on the next start.
Both copies remain on the same host disk. Back up `models/` to separate storage
if the model must remain available after filesystem or hardware failure.

Service logs are rotated by Docker's `local` driver into three 10 MB files.
Use `docker compose logs -f gateway asr translator voicevox` to inspect them.

`./bin/start` creates `secrets/access-token` the first time it runs. Paste the
single line from that file into the extension's "access token" field. The token
is not added to Git.

## Chrome extension

1. Open the configured `PUBLIC_BASE_URL`, download the ZIP, and extract it
2. Open `chrome://extensions`
3. Enable Developer mode
4. In "Load unpacked", select the extracted folder
5. Open the extension on a tab that is playing audio
6. Verify the source language, target language, and the WSS endpoint derived
   from the public URL, then start

When "Play translated audio" is enabled, every translation is read aloud using
Zundamon (Normal). Utterances are split by 0.45 seconds of silence or a
maximum of 4 seconds, whichever comes first. VOICEVOX normally runs at 1.2x,
and when playback backlog increases the playback side automatically scales up to
as much as 1.3x. Confirmed subtitles keep the latest three entries left-aligned
at the bottom, while older lines become progressively lighter and more compact
so they do not cover too much of the source page. Because VOICEVOX is intended
for Japanese speech synthesis, audio is generated only when the target is
`ja`. During playback, the source tab volume is temporarily lowered to 22%.

In a development checkout, you can load `extension/` directly instead of using
the ZIP.

The language field also accepts language codes such as `en`, `ja`, and
`zh-CN` in addition to the presets.

Chrome 116 or later is required. It does not work on Chrome internal pages, the
Chrome Web Store, or similar pages.

Audio credit: VOICEVOX:ずんだもん

When using it, review the [VOICEVOX Terms of Use](https://voicevox.hiroshiba.jp/term/)
and the [Zundamon voice source material terms](https://www.zunko.jp/con_ongen_kiyaku.html).

## Tests

```sh
./bin/test
./bin/smoke
```

For detailed internal design, see [Architecture](docs/architecture.md); for the
external protocol, see the [API integration guide](docs/api.md); and for
distribution conditions, see the [Licensing guide](docs/licensing.md).

## License

The code and documentation in this repository are licensed under the [MIT
License](LICENSE). Separate terms apply to the models, container images,
VOICEVOX, and generated audio. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for details.
