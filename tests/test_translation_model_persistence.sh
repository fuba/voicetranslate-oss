#!/bin/sh
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
test_dir=$(mktemp -d)
lifecycle_compose=
lifecycle_project=
cleanup() {
  if [ -n "$lifecycle_compose" ] && [ -n "$lifecycle_project" ]; then
    docker compose -p "$lifecycle_project" -f "$lifecycle_compose" down --volumes >/dev/null 2>&1 || true
  fi
  rm -rf "$test_dir"
}
trap cleanup EXIT HUP INT TERM

source_file="$test_dir/source.gguf"
target_file="$test_dir/models/translator.gguf"
seed_file="$test_dir/seed/translator.gguf"
printf 'verified translation model fixture\n' > "$source_file"
model_sha=$(sha256sum "$source_file" | awk '{print $1}')

TRANSLATION_MODEL_URL="file://$source_file" \
TRANSLATION_MODEL_SHA256="$model_sha" \
TRANSLATION_MODEL_TARGET="$target_file" \
TRANSLATION_MODEL_SEED="$seed_file" \
TRANSLATION_MODEL_ALLOW_FILE_URL=true \
  "$repo_dir/bin/ensure-translation-model"
cmp "$source_file" "$target_file"
cmp "$source_file" "$seed_file"

# Verified active and backup copies must not require network access on later starts.
TRANSLATION_MODEL_URL="file://$test_dir/does-not-exist" \
TRANSLATION_MODEL_SHA256="$model_sha" \
TRANSLATION_MODEL_TARGET="$target_file" \
TRANSLATION_MODEL_SEED="$seed_file" \
TRANSLATION_MODEL_ALLOW_FILE_URL=true \
  "$repo_dir/bin/ensure-translation-model"

chmod 0644 "$target_file"
printf 'corrupt model\n' > "$target_file"
# A corrupt active copy must be restored from backup without network access.
TRANSLATION_MODEL_URL="file://$test_dir/does-not-exist" \
TRANSLATION_MODEL_SHA256="$model_sha" \
TRANSLATION_MODEL_TARGET="$target_file" \
TRANSLATION_MODEL_SEED="$seed_file" \
TRANSLATION_MODEL_ALLOW_FILE_URL=true \
  "$repo_dir/bin/ensure-translation-model"
cmp "$source_file" "$target_file"

bad_target="$test_dir/models/bad.gguf"
bad_seed="$test_dir/seed/bad.gguf"
if TRANSLATION_MODEL_URL="file://$source_file" \
  TRANSLATION_MODEL_SHA256="$(printf '0%.0s' $(seq 1 64))" \
  TRANSLATION_MODEL_TARGET="$bad_target" \
  TRANSLATION_MODEL_SEED="$bad_seed" \
  TRANSLATION_MODEL_ALLOW_FILE_URL=true \
  "$repo_dir/bin/ensure-translation-model"; then
  echo "checksum mismatch unexpectedly succeeded" >&2
  exit 1
fi
test ! -e "$bad_target"
test ! -e "$bad_seed"
test -z "$(find "$(dirname "$bad_target")" -name 'bad.gguf.part.*' -print -quit)"

# Docker may leave an empty directory where a missing file was bind-mounted.
directory_target="$test_dir/models/directory.gguf"
mkdir "$directory_target"
TRANSLATION_MODEL_URL="file://$test_dir/does-not-exist" \
TRANSLATION_MODEL_SHA256="$model_sha" \
TRANSLATION_MODEL_TARGET="$directory_target" \
TRANSLATION_MODEL_SEED="$seed_file" \
TRANSLATION_MODEL_ALLOW_FILE_URL=true \
  "$repo_dir/bin/ensure-translation-model"
cmp "$source_file" "$directory_target"

nonempty_target="$test_dir/models/nonempty.gguf"
mkdir "$nonempty_target"
printf 'preserve me\n' > "$nonempty_target/data"
if TRANSLATION_MODEL_URL="file://$source_file" \
  TRANSLATION_MODEL_SHA256="$model_sha" \
  TRANSLATION_MODEL_TARGET="$nonempty_target" \
  TRANSLATION_MODEL_SEED="$seed_file" \
  TRANSLATION_MODEL_ALLOW_FILE_URL=true \
  "$repo_dir/bin/ensure-translation-model"; then
  echo "non-empty target directory unexpectedly succeeded" >&2
  exit 1
fi
test -f "$nonempty_target/data"

if TRANSLATION_MODEL_URL="http://example.test/model.gguf" \
  TRANSLATION_MODEL_SHA256="$model_sha" \
  TRANSLATION_MODEL_TARGET="$target_file" \
  TRANSLATION_MODEL_SEED="$seed_file" \
  "$repo_dir/bin/ensure-translation-model"; then
  echo "insecure model URL unexpectedly succeeded" >&2
  exit 1
fi

compose_json="$test_dir/compose.json"
PUBLIC_BASE_URL=https://translate.example.test \
FRONTEND_SUBNET=172.28.0.0/24 \
FRONTEND_GATEWAY=172.28.0.1 \
  docker compose --project-directory "$repo_dir" config --format json > "$compose_json"
python3 - "$compose_json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as config_file:
    config = json.load(config_file)

services = config["services"]
model_init = services["translation-model-init"]
translator = services["translator"]
frontend_network = config["networks"]["frontend"]

assert translator["depends_on"]["translation-model-init"]["condition"] == "service_completed_successfully"
assert set(model_init["networks"]) == {"model-download"}
assert model_init["cap_add"] == ["DAC_OVERRIDE"]
assert frontend_network["ipam"]["config"] == [
    {"subnet": "172.28.0.0/24", "gateway": "172.28.0.1"}
]

init_mount = next(mount for mount in model_init["volumes"] if mount["target"] == "/models")
seed_mount = next(mount for mount in model_init["volumes"] if mount["target"] == "/seed")
translator_mount = next(mount for mount in translator["volumes"] if mount["target"] == "/models")
assert init_mount["type"] == "volume"
assert not init_mount.get("read_only", False)
assert seed_mount["type"] == "bind"
assert not seed_mount.get("read_only", False)
assert translator_mount["type"] == "volume"
assert translator_mount["read_only"] is True
assert init_mount["source"] == translator_mount["source"]
PY

# Exercise the real named-volume lifecycle with a small isolated fixture.
lifecycle_compose="$test_dir/lifecycle-compose.yml"
lifecycle_project="vtmodeltest$$"
lifecycle_seed_dir="$test_dir/lifecycle-seed"
mkdir "$lifecycle_seed_dir"
export MODEL_TEST_ENSURE_SCRIPT="$repo_dir/bin/ensure-translation-model"
export MODEL_TEST_SOURCE_FILE="$source_file"
export MODEL_TEST_SEED_DIR="$lifecycle_seed_dir"
cat > "$lifecycle_compose" <<YAML
services:
  init:
    image: ghcr.io/ggml-org/whisper.cpp:main-vulkan@sha256:d043a0c9a601d57da3e226d08d89bdc3649dbba0247ddd3762f335d7df07169c
    entrypoint: ["/bin/sh", "/ensure-translation-model"]
    network_mode: none
    environment:
      TRANSLATION_MODEL_URL: file:///fixture/source.gguf
      TRANSLATION_MODEL_SHA256: $model_sha
      TRANSLATION_MODEL_TARGET: /models/model.gguf
      TRANSLATION_MODEL_SEED: /seed/model.gguf
      TRANSLATION_MODEL_MAX_BYTES: "1024"
      TRANSLATION_MODEL_ALLOW_FILE_URL: "true"
    read_only: true
    cap_drop: [ALL]
    cap_add: [DAC_OVERRIDE]
    security_opt:
      - no-new-privileges:true
    volumes:
      - ${MODEL_TEST_ENSURE_SCRIPT}:/ensure-translation-model:ro
      - ${MODEL_TEST_SOURCE_FILE}:/fixture/source.gguf:ro
      - ${MODEL_TEST_SEED_DIR}:/seed
      - model:/models
volumes:
  model:
YAML

docker compose -p "$lifecycle_project" -f "$lifecycle_compose" up \
  --abort-on-container-exit --exit-code-from init
cmp "$source_file" "$lifecycle_seed_dir/model.gguf"
docker compose -p "$lifecycle_project" -f "$lifecycle_compose" down --volumes
test ! -e "$lifecycle_seed_dir/model.gguf.part"

second_start_log="$test_dir/second-start.log"
docker compose -p "$lifecycle_project" -f "$lifecycle_compose" up \
  --abort-on-container-exit --exit-code-from init > "$second_start_log"
grep -q 'restoring translation model from verified local backup' "$second_start_log"
docker run --rm --read-only --network none \
  --volume "${lifecycle_project}_model:/models:ro" \
  --entrypoint /bin/sh \
  ghcr.io/ggml-org/whisper.cpp:main-vulkan@sha256:d043a0c9a601d57da3e226d08d89bdc3649dbba0247ddd3762f335d7df07169c \
  -c "printf '%s  %s\\n' '$model_sha' /models/model.gguf | sha256sum --check"

echo "translation model persistence tests passed"
