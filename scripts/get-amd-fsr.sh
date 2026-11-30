#!/usr/bin/env bash
# Linux counterpart of scripts/get-amd-fsr.ps1, which needs Windows PowerShell. Fetches the two AMD
# files FSR frame generation needs (about 30 MB) from AMD's own GitHub (the FidelityFX SDK,
# GPUOpen-LibrariesAndSDKs/FidelityFX-SDK, tag v2.4.0) into a Wine/Proton prefix's
# %LOCALAPPDATA%\victory\amd-fidelityfx, where victory.exe looks for them (`victory get-fsr` fills
# the same folder). They are AMD's, under AMD's licence (saved beside them: read it); this
# repository does not carry them. Each file is checked against the same SHA-256 as the .ps1's,
# the values of the copies this fork was tested with; AMD's signature, which the game checks when
# it loads them, is not checked here.
#
#   get-amd-fsr.sh <wine prefix>
#
# Needs curl. Nothing is run from the download. A file already there with the right hash is not
# fetched again; one that does not match is not kept, and the folder is left as it was.
#
# VICTORY_FETCH_MIRROR (for tests and for mirrors): a folder, or a file:// or https:// address,
# that holds the files flat by their names (the two DLLs and license.md), asked instead of GitHub.
set -euo pipefail

prefix=${1:?usage: get-amd-fsr.sh <wine prefix>}
[[ -d $prefix/drive_c ]] || { echo "$prefix has no drive_c: start victory.exe in it once, or make it with wineboot" >&2; exit 2; }

user=steamuser
[[ -d $prefix/drive_c/users/$user ]] || user=$(id -un)
bin=$prefix/drive_c/users/$user/AppData/Local/victory/amd-fidelityfx

tag=v2.4.0
# What the game loads, and the SHA-256 of the copies tested (FidelityFX SDK v2.4.0), as in get-amd-fsr.ps1.
names=(amd_fidelityfx_loader_dx12.dll amd_fidelityfx_framegeneration_dx12.dll)
declare -A sums=(
    [amd_fidelityfx_loader_dx12.dll]=e2191d3c0828be45eb8affd4e3ec0378f2293adc345b772a7170edcf3b021ecb
    [amd_fidelityfx_framegeneration_dx12.dll]=e6843252f58b0341a0d80f6a20bc0d840643ee95bc48c22cac08745344577bb6
)

base=https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/$tag/Kits/FidelityFX
proto='=https' flat=
if [[ -n ${VICTORY_FETCH_MIRROR:-} ]]; then
    m=$VICTORY_FETCH_MIRROR flat=1
    case $m in
        https://*) base=${m%/} ;;
        file://*) base=${m%/} proto='=file' ;;
        *) [[ -d $m ]] || { echo "VICTORY_FETCH_MIRROR is no folder, file:// or https:// address: $m" >&2; exit 2; }
           base=file://$(cd "$m" && pwd) proto='=file' ;;
    esac
fi
# AMD's own layout is the signed DLLs in signedbin and the licence in docs; a mirror holds them flat.
file_url() {
    if [[ -n $flat ]]; then echo "$base/$1"; elif [[ $1 == license.md ]]; then echo "$base/docs/$1"; else echo "$base/signedbin/$1"; fi
}
fetch() { curl --fail --location --proto "$proto" --tlsv1.2 --progress-bar --output "$2" "$1"; }
sum() { sha256sum "$1" | cut -d' ' -f1; }
size() { local n; n=$(stat -c %s "$1"); if (( n >= 1048576 )); then printf '%d.%d MB' $((n / 1048576)) $((n % 1048576 * 10 / 1048576)); else printf '%d KB' $(( (n + 512) / 1024 )); fi; }

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
echo "AMD FSR 3 frame generation (FidelityFX SDK $tag), from github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK (about 30 MB):"
# Both are fetched and checked before either is put in place, so a bad pair never replaces a good one.
todo=()
for n in "${names[@]}"; do
    if [[ -f $bin/$n && $(sum "$bin/$n") == "${sums[$n]}" ]]; then
        echo "  $n already there"
        continue
    fi
    fetch "$(file_url "$n")" "$work/$n"
    got=$(sum "$work/$n")
    if [[ $got != "${sums[$n]}" ]]; then
        echo "$n is not the file this build was tested with (SHA-256 $got); not kept" >&2
        exit 1
    fi
    todo+=("$n")
done
mkdir -p "$bin"
for n in "${todo[@]}"; do
    # Beside its place first and renamed over it, so a file never stands half written.
    cp -- "$work/$n" "$bin/.$n.part" && mv -f -- "$bin/.$n.part" "$bin/$n"
    echo "  $n  $(size "$bin/$n"), SHA-256 as the tested copy"
done
# The licence is text: it is kept as AMD serves it, and a failure to get it stops nothing.
if fetch "$(file_url license.md)" "$work/license.md" 2>/dev/null; then
    cp -- "$work/license.md" "$bin/.license.part" && mv -f -- "$bin/.license.part" "$bin/amd-fidelityfx-license.md"
    echo "  licence: $bin/amd-fidelityfx-license.md"
else
    echo "  (AMD's licence text could not be fetched)"
fi
echo
echo "Done. They are used from the next start: $bin"
