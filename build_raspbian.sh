#!/usr/bin/env bash
set -euo pipefail

if (( $# > 2 )) || [[ ${1:-} == -* ]]; then
    printf 'Uso: %s [utente@host] [directory-di-output]\n' "$0" >&2
    exit 2
fi

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
target=${1:-victor@172.16.10.10}
output_dir=${2:-"$project_dir/build/deb"}
mkdir -p -- "$output_dir"
output_dir=$(cd -- "$output_dir" && pwd)
work_dir=$(mktemp -d -- "$output_dir/.raspbian.XXXXXXXX")
trap 'rm -rf -- "$work_dir"' EXIT

ssh_options=(-T -o ConnectTimeout=10)
if [[ -n ${RESCUETRACK_SSH_CONFIG:-} ]]; then
    ssh_options+=(-F "$RESCUETRACK_SSH_CONFIG")
fi

(
    cd -- "$project_dir"
    tar -cf - -- build_deb.sh README.md TASKS.md config.example.toml LICENSE \
        docs/screenshots/console.png docs/screenshots/log.png \
        packaging/debian src/rescuetrack/web_assets src/rescuetrack/*.py
) |
    ssh "${ssh_options[@]}" -- "$target" '
        set -eu
        workspace=$(mktemp -d)
        trap "rm -rf -- \"\$workspace\"" EXIT
        tar -xf - -C "$workspace"
        cd -- "$workspace"
        bash ./build_deb.sh --raspbian deb >&2
        tar -cf - -C deb -- ./' > "$work_dir/package.tar"

tar -xf "$work_dir/package.tar" -C "$work_dir"
shopt -s nullglob
packages=("$work_dir"/rescuetrack_*~rpi*u1_arm64.deb "$work_dir"/rescuetrack_*~rpi*u1_armhf.deb)
if (( ${#packages[@]} != 1 )); then
    printf 'La build remota deve produrre un solo pacchetto RescueTrack.\n' >&2
    exit 1
fi

filename=${packages[0]##*/}
mv -fT -- "${packages[0]}" "$output_dir/$filename"
printf '%s\n' "$output_dir/$filename"
