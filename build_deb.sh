#!/usr/bin/env bash
set -euo pipefail

revisions=('~deb13u1' '~ubuntu26.04.1')
architecture=amd64
raspbian_version=
if [[ ${1:-} == --raspbian ]]; then
    shift
    . /etc/os-release
    architecture=$(dpkg --print-architecture)
    if [[ ${ID:-} != debian && ${ID:-} != raspbian ]] ||
       [[ ${VERSION_ID:-} != 12 && ${VERSION_ID:-} != 13 ]] ||
       [[ $architecture != arm64 && $architecture != armhf ]]; then
        printf 'Serve Raspberry Pi OS 12 o 13 su arm64 o armhf.\n' >&2
        exit 1
    fi
    raspbian_version=$VERSION_ID
elif [[ ${1:-} == --raspbian-target ]]; then
    raspbian_version=${2:-}
    architecture=${3:-}
    if [[ ( $raspbian_version != 12 && $raspbian_version != 13 ) ||
          ( $architecture != arm64 && $architecture != armhf ) ]]; then
        printf 'Uso: %s --raspbian-target {12|13} {arm64|armhf} [directory-di-output]\n' "$0" >&2
        exit 1
    fi
    shift 3
fi

if [[ -n $raspbian_version ]]; then
    revisions=("~rpi${raspbian_version}u1")
fi

if (( $# > 1 )) || [[ ${1:-} == -* ]]; then
    printf 'Uso: %s [--raspbian | --raspbian-target {12|13} {arm64|armhf}] [directory-di-output]\n' "$0" >&2
    exit 2
fi

export LC_ALL=C
umask 022
project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
output_dir=${1:-"$project_dir/build/deb"}
mkdir -p -- "$output_dir"
output_dir=$(cd -- "$output_dir" && pwd)

version=$(python3 -B -c 'import runpy, sys; print(runpy.run_path(sys.argv[1])["__version__"])' \
    "$project_dir/src/rescuetrack/version.py")
service_dir="$project_dir/packaging/debian"
changelog="$service_dir/changelog"
base_version=$(dpkg-parsechangelog -l "$changelog" -S Version)
maintainer=$(dpkg-parsechangelog -l "$changelog" -S Maintainer)
dpkg --validate-version "$base_version"
if [[ ${base_version%-*} != "$version" || $base_version == "$version" ]]; then
    printf 'La versione del changelog Debian deve corrispondere a %s e includere una revisione.\n' "$version" >&2
    exit 1
fi

work_dir=$(mktemp -d -- "$output_dir/.build.XXXXXXXX")
trap 'rm -rf -- "$work_dir"' EXIT
package=rescuetrack
depends='python3 (>= 3.11), ca-certificates, openssl, tzdata, adduser, passwd, init-system-helpers, util-linux, librtlsdr0, udev'
if [[ $architecture == amd64 || $architecture == arm64 ]]; then
    depends+=', libxcb1'
fi
stage="$work_dir/$package"
app_dir="$stage/usr/lib/python3/dist-packages/rescuetrack"
doc_dir="$stage/usr/share/doc/$package"

mkdir -p -- "$app_dir/web_assets" "$doc_dir" "$stage/DEBIAN" "$stage/usr/bin"
install -m644 -t "$app_dir" -- "$project_dir"/src/rescuetrack/*.py
install -m644 -t "$app_dir/web_assets" -- "$project_dir"/src/rescuetrack/web_assets/*
install -m644 -t "$doc_dir" -- "$project_dir"/{README.md,TASKS.md,config.example.toml,LICENSE}
install -m644 -- "$service_dir/copyright" "$doc_dir/copyright"
install -Dm644 -t "$doc_dir/docs/screenshots" -- "$project_dir"/docs/screenshots/*.png
install -Dm644 -- "$service_dir/rescuetrack.service" "$stage/usr/lib/systemd/system/rescuetrack.service"
install -Dm644 -- "$service_dir/config.toml" "$stage/usr/share/rescuetrack/config.toml"
install -m755 -t "$stage/DEBIAN" -- "$service_dir"/{postinst,prerm,postrm}

cat > "$stage/usr/bin/rescuetrack" <<'PYTHON'
#!/usr/bin/python3
from rescuetrack.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
PYTHON
chmod 0755 "$stage/usr/bin/rescuetrack"

for revision in "${revisions[@]}"; do
    package_version="$base_version$revision"
    dpkg --validate-version "$package_version"
    sed "1s/([^)]*)/($package_version)/" "$changelog" | gzip -n -9 > "$doc_dir/changelog.Debian.gz"
    installed_size=$(du --apparent-size -ks "$stage/usr" | cut -f1)
    cat > "$stage/DEBIAN/control" <<CONTROL
Package: $package
Version: $package_version
Section: hamradio
Priority: optional
Architecture: $architecture
Maintainer: $maintainer
Installed-Size: $installed_size
Depends: $depends
Conflicts: rescuetrack-nox11
Replaces: rescuetrack-nox11
Description: DMR radio position tracking and GPX maps
 RescueTrack receives position reports from Hytera DMR radios through
 an external DSD-neo decoder and displays tracks and waypoints on a map.
 Live reception requires DSD-neo with RTL-SDR support. Run rescuetrack --setup
 to download the decoder on supported platforms or select a local executable.
CONTROL
    filename="${package}_${package_version}_${architecture}.deb"
    dpkg-deb --root-owner-group --build "$stage" "$work_dir/$filename"
    mv -fT -- "$work_dir/$filename" "$output_dir/$filename"
    printf '%s\n' "$output_dir/$filename"
done
