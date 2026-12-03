#!/usr/bin/env bash
set -euo pipefail

if (( $# > 1 )); then
    printf 'Uso: %s [directory-di-output]\n' "$0" >&2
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
work_dir=$(mktemp -d -- "$output_dir/.build.XXXXXXXX")
trap 'rm -rf -- "$work_dir"' EXIT
stage="$work_dir/package"
python_dir="$stage/usr/lib/python3/dist-packages"
app_dir="$python_dir/rescuetrack"
doc_dir="$stage/usr/share/doc/rescuetrack"

# Include soltanto i sorgenti e le risorse distribuite con l'applicazione.
while IFS= read -r -d '' source; do
    relative_path=${source#"$project_dir/src/"}
    install -Dm644 -- "$source" "$python_dir/$relative_path"
done < <(find "$project_dir/src/rescuetrack" -type f -name '*.py' -print0)
install -Dm644 -- "$project_dir/src/rescuetrack/gui/rescuetrack.png" "$app_dir/gui/rescuetrack.png"
mkdir -p -- "$app_dir/gui/map" "$doc_dir"
install -m644 -t "$app_dir/gui/map" -- "$project_dir"/src/rescuetrack/gui/map/*
install -m644 -t "$doc_dir" -- "$project_dir/README.md" "$project_dir/config.example.toml" "$project_dir/LICENSE"
install -Dm644 -- "$project_dir/src/rescuetrack/gui/rescuetrack.png" \
    "$stage/usr/share/icons/hicolor/512x512/apps/rescuetrack.png"

mkdir -p -- "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/share/applications"
cat > "$stage/usr/bin/rescuetrack" <<'PYTHON'
#!/usr/bin/python3
from rescuetrack.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
PYTHON
chmod 0755 "$stage/usr/bin/rescuetrack"

cat > "$stage/usr/share/applications/rescuetrack.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=RescueTrack
Comment=DMR radio position tracking and GPX maps
Comment[it]=Tracciamento delle posizioni radio DMR e mappe GPX
Exec=rescuetrack
Icon=rescuetrack
Terminal=false
Categories=Network;HamRadio;
DESKTOP

installed_size=$(du --apparent-size -ks "$stage/usr" | cut -f1)
for revision in '1~deb13u1' '1~ubuntu26.04.1'; do
    package_version="$version-$revision"
    dpkg --validate-version "$package_version"
    cat > "$stage/DEBIAN/control" <<CONTROL
Package: rescuetrack
Version: $package_version
Section: hamradio
Priority: optional
Architecture: all
Maintainer: RescueTrack <rescuetrack@localhost>
Installed-Size: $installed_size
Depends: python3 (>= 3.11), python3-pyqt6 (>= 6.6), python3-pyqt6.qtsvg, python3-pyqt6.qtwebchannel, python3-pyqt6.qtwebengine (>= 6.6), ca-certificates, tzdata
Description: DMR radio position tracking and GPX maps
 RescueTrack receives position reports from Hytera DMR radios through
 an external DSD-neo decoder and displays tracks and waypoints on a map.
CONTROL
    filename="rescuetrack_${package_version}_all.deb"
    dpkg-deb --root-owner-group --build "$stage" "$work_dir/$filename"
    mv -fT -- "$work_dir/$filename" "$output_dir/$filename"
    printf '%s\n' "$output_dir/$filename"
done
