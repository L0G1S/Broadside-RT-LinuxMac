#!/usr/bin/env bash
# Linux stand-in for Get-NVIDIA-DLSS.cmd (scripts/get-nvidia-sdks.ps1), which needs Windows PowerShell.
# Downloads NVIDIA's Streamline SDK release from NVIDIA's own GitHub and puts the
# files the layer loads (and NVIDIA's licence files) into a Wine/Proton prefix,
# where victory.exe looks for them: %LOCALAPPDATA%\victory\nvidia-sdk\Streamline\bin\x64.
# NVIDIA's files stay under NVIDIA's licences; read the licence files it saves.
#
#   get-nvidia-dlss.sh [--ray-reconstruction] <wine prefix> [streamline tag]
#
# The prefix is the one you run victory.exe in (with umu-run or Proton, the "pfx"
# folder). --ray-reconstruction takes DLSS Ray Reconstruction's two files as well
# (sl.dlss_d.dll and nvngx_dlssd.dll, 46 MB), as get-nvidia-sdks.ps1 -RayReconstruction
# does; without it exactly the eight files below. Needs curl and python3. Nothing is
# run from the download.
#
# VICTORY_FETCH_MIRROR (for tests and for mirrors): a folder, or a file:// or https://
# address, that holds streamline-sdk-<tag>.zip by that name, asked instead of GitHub.
set -euo pipefail

rr=
args=()
for a in "$@"; do
    case $a in
        --ray-reconstruction) rr=1 ;;
        -*) echo "unknown option: $a" >&2; exit 2 ;;
        *) args+=("$a") ;;
    esac
done
prefix=${args[0]:?usage: get-nvidia-dlss.sh [--ray-reconstruction] <wine prefix> [streamline tag]}
tag=${args[1]:-v2.14.16}
[[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "not a release tag: $tag" >&2; exit 2; }
[[ -d $prefix/drive_c ]] || { echo "$prefix has no drive_c: start victory.exe in it once, or make it with wineboot" >&2; exit 2; }

user=steamuser
[[ -d $prefix/drive_c/users/$user ]] || user=$(id -un)
dest=$prefix/drive_c/users/$user/AppData/Local/victory/nvidia-sdk/Streamline
bin=$dest/bin/x64
dlls=(sl.interposer.dll sl.common.dll sl.dlss.dll sl.dlss_g.dll sl.reflex.dll sl.pcl.dll nvngx_dlss.dll nvngx_dlssg.dll)
rr_dlls=(sl.dlss_d.dll nvngx_dlssd.dll)
if [[ -n $rr ]]; then dlls+=("${rr_dlls[@]}"); fi

# The tag the files came from is kept beside them. This is no integrity check: it only says
# whether a fetch is needed (another tag asked for, or a file missing). Delete the folder to fetch again.
stamp=$bin/streamline-tag.txt
missing=0
for d in "${dlls[@]}"; do [[ -f $bin/$d ]] || missing=1; done
if (( !missing )) && [[ $(cat "$stamp" 2>/dev/null) == "$tag" ]]; then echo "Streamline $tag is there already: $bin"; exit 0; fi

url="https://github.com/NVIDIA-RTX/Streamline/releases/download/$tag/streamline-sdk-$tag.zip"
proto='=https'
if [[ -n ${VICTORY_FETCH_MIRROR:-} ]]; then
    m=$VICTORY_FETCH_MIRROR
    case $m in
        https://*) url=${m%/}/streamline-sdk-$tag.zip ;;
        file://*) url=${m%/}/streamline-sdk-$tag.zip proto='=file' ;;
        *) [[ -d $m ]] || { echo "VICTORY_FETCH_MIRROR is no folder, file:// or https:// address: $m" >&2; exit 2; }
           url=file://$(cd "$m" && pwd)/streamline-sdk-$tag.zip proto='=file' ;;
    esac
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [[ -n $rr ]]; then kept='116 MB'; else kept='70 MB'; fi
echo "NVIDIA Streamline $tag from github.com/NVIDIA-RTX/Streamline (about 260 MB download, $kept kept):"
curl --fail --location --proto "$proto" --tlsv1.2 --progress-bar --output "$work/sl.zip" "$url"
echo "sha256 $(sha256sum "$work/sl.zip" | cut -d' ' -f1)  streamline-sdk-$tag.zip"

# Only these names are taken, each written under its own base name, so nothing in
# the archive can pick where it goes; an archive that names a path with .. in it or an
# absolute one is refused whole. Release builds only (not bin/x64/development). They are
# written to a folder of ours first and put in place when every name was there, so a
# failed run leaves the destination as it was.
python3 -I - "$work/sl.zip" "$work/stage" "${dlls[@]}" <<'PY'
import os, re, sys, zipfile
archive, stage, *want = sys.argv[1:]
want = set(want)
got = set()
bin_dir = os.path.join(stage, "bin", "x64")
os.makedirs(bin_dir)
with zipfile.ZipFile(archive) as z:
    for info in z.infolist():
        if info.filename.startswith("/") or "\\" in info.filename or ".." in info.filename.split("/") or re.match(r"[A-Za-z]:", info.filename):
            sys.exit(f"the archive has a member with a path it must not have: {info.filename!r}; nothing kept")
    for info in z.infolist():
        name = info.filename
        if info.is_dir() or "/development/" in name:
            continue
        base = os.path.basename(name)
        if re.search(r"(^|/)bin/x64/[^/]+$", name) and (base in want or re.search(r"license.*\.txt$", base, re.I)):
            out = os.path.join(bin_dir, base)
        elif re.fullmatch(r"([^/]+/)?license\.txt", name, re.I):
            out = os.path.join(stage, "license.txt")
        else:
            continue
        with z.open(info) as src, open(out, "wb") as dst:
            dst.write(src.read())
        got.add(base)
        print(f"  {os.path.relpath(out, stage)}  {info.file_size / 2**20:.1f} MB")
lost = sorted(want - got)
if lost:
    sys.exit("not in the archive: " + ", ".join(lost) + "; nothing kept")
PY
mkdir -p "$bin"
# Each file is copied beside its place and renamed over it, so a file never stands half written.
for f in "$work"/stage/bin/x64/*; do
    cp -- "$f" "$bin/.${f##*/}.part" && mv -f -- "$bin/.${f##*/}.part" "$bin/${f##*/}"
done
if [[ -f $work/stage/license.txt ]]; then cp -- "$work/stage/license.txt" "$dest/.license.part" && mv -f -- "$dest/.license.part" "$dest/license.txt"; fi
if [[ -n $rr ]]; then
    # NVIDIA's files carry NVIDIA's signature, which Windows checks; no SHA-256 of them is pinned
    # in get-nvidia-sdks.ps1, so these are the values to hold against another fetch.
    for d in "${rr_dlls[@]}"; do echo "sha256 $(sha256sum "$bin/$d" | cut -d' ' -f1)  $d"; done
fi
printf '%s\n' "$tag" > "$stamp"
echo "Done: $bin"
echo "Licences: $dest/license.txt (Streamline) and the *license*.txt files beside the DLLs (DLSS, Reflex)."
