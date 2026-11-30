#!/usr/bin/env bash
# Linux counterpart of scripts/get-dxc.ps1, which needs Windows PowerShell. Fetches Microsoft's
# DirectX Shader Compiler (dxcompiler.dll and the dxil.dll that signs its output, from Microsoft's
# own NuGet package Microsoft.Direct3D.DXC, about 46 MB to download) into the folder of victory.exe,
# where hlsl.rs looks for it beside the program (VICTORY_DXC or `play-proton.sh --dxc` name another).
# Without it no program of ours is compiled and the title's own run as before. It is Microsoft's,
# under Microsoft's licences (saved beside it: read them); this repository does not carry it. The
# package and both DLLs are checked against the same SHA-256 as get-dxc.ps1's, the copies this fork
# was tested with. Microsoft's signature on them, which the .ps1 asks Windows for, is not checked
# here: the hashes are of the signed files.
#
#   get-dxc.sh [folder]
#
# The folder is where victory.exe is; the default is this checkout's cross build,
# target/x86_64-pc-windows-msvc/release, where play-proton.sh looks for victory.exe. Needs curl and
# python3. Nothing is run from the download. Files already there with the right hash are not
# fetched again; a download that does not match is not kept, and the folder is left as it was.
#
# VICTORY_FETCH_MIRROR (for tests and for mirrors): a folder, or a file:// or https:// address,
# that holds microsoft.direct3d.dxc.<version>.nupkg by that name, asked instead of nuget.org.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
dir=${1:-$(dirname "$here")/target/x86_64-pc-windows-msvc/release}

# The one version this script fetches: the hashes below are of its package and DLLs.
version=1.8.2505.32
# The SHA-256 of the copies tested (1.8.2505.32, x64), as in get-dxc.ps1: the compiler first, then the signer.
names=(dxcompiler.dll dxil.dll)
declare -A sums=(
    [dxcompiler.dll]=5888d3e590f5bfd8743484e7f31313996734adec5741506271a5c6368cbe8ba9
    [dxil.dll]=0cf5fa4b90f74550166108b3870c883f4a85243976b246b1da3ea90ad5b92015
)
# The package they come in, Microsoft.Direct3D.DXC 1.8.2505.32.
package=c6e82b70c14552f1dd58e4a79c93eeab1567eeb0a9ee63a51564c410429bce3e
url=https://api.nuget.org/v3-flatcontainer/microsoft.direct3d.dxc/$version/microsoft.direct3d.dxc.$version.nupkg
proto='=https'
if [[ -n ${VICTORY_FETCH_MIRROR:-} ]]; then
    m=$VICTORY_FETCH_MIRROR
    case $m in
        https://*) url=${m%/}/microsoft.direct3d.dxc.$version.nupkg ;;
        file://*) url=${m%/}/microsoft.direct3d.dxc.$version.nupkg proto='=file' ;;
        *) [[ -d $m ]] || { echo "VICTORY_FETCH_MIRROR is no folder, file:// or https:// address: $m" >&2; exit 2; }
           url=file://$(cd "$m" && pwd)/microsoft.direct3d.dxc.$version.nupkg proto='=file' ;;
    esac
fi
sum() { sha256sum "$1" | cut -d' ' -f1; }
size() { local n; n=$(stat -c %s "$1"); printf '%d.%d MB' $((n / 1048576)) $((n % 1048576 * 10 / 1048576)); }

there=1
for n in "${names[@]}"; do
    [[ -f $dir/$n && $(sum "$dir/$n") == "${sums[$n]}" ]] || there=
done
if [[ -n $there ]]; then
    echo "Microsoft's DirectX Shader Compiler $version is already in $dir"
    exit 0
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
echo "Microsoft's DirectX Shader Compiler $version, from nuget.org (about 46 MB):"
curl --fail --location --proto "$proto" --tlsv1.2 --progress-bar --output "$work/dxc.nupkg" "$url"
got=$(sum "$work/dxc.nupkg")
if [[ $got != "$package" ]]; then
    echo "the package is not the one this build was tested with (SHA-256 $got); not kept" >&2
    exit 1
fi

# Only these members are taken, each under its own base name, so nothing in the package can pick
# where it goes; a package that names a path with .. in it or an absolute one is refused whole.
# Both DLLs are extracted and checked before either is put in place, so a bad pair never replaces
# a good one.
python3 -I - "$work/dxc.nupkg" "$work/stage" <<'PY'
import os, re, sys, zipfile
archive, stage = sys.argv[1:]
# member -> name it is kept under; the first two are the DLLs, the others licences (kept if present)
wanted = {
    "build/native/bin/x64/dxcompiler.dll": "dxcompiler.dll",
    "build/native/bin/x64/dxil.dll": "dxil.dll",
    "LICENSE-MS.txt": "microsoft-dxc-license.txt",
    "LICENSE-LLVM.txt": "microsoft-dxc-llvm-license.txt",
}
os.makedirs(stage)
seen = {}
with zipfile.ZipFile(archive) as z:
    for info in z.infolist():
        n = info.filename
        if n.startswith("/") or "\\" in n or ".." in n.split("/") or re.match(r"[A-Za-z]:", n):
            sys.exit(f"the package has a member with a path it must not have: {n!r}; nothing kept")
        if n in wanted:
            if n in seen:
                sys.exit(f"the package has {n} twice; nothing kept")
            seen[n] = info
    for n, keep in wanted.items():
        if n not in seen:
            if keep.endswith(".dll"):
                sys.exit(f"the package has no {n}; nothing kept")
            continue
        info = seen[n]
        with z.open(info) as src, open(os.path.join(stage, keep), "wb") as dst:
            data = src.read(info.file_size + 1)
            if len(data) != info.file_size:
                sys.exit(f"{n} is not as long as the package says; nothing kept")
            dst.write(data)
PY
for n in "${names[@]}"; do
    got=$(sum "$work/stage/$n")
    if [[ $got != "${sums[$n]}" ]]; then
        echo "$n is not the file this build was tested with (SHA-256 $got); not kept" >&2
        exit 1
    fi
done
mkdir -p "$dir"
for f in "$work"/stage/*; do
    # Beside its place first and renamed over it, so a file never stands half written.
    cp -- "$f" "$dir/.${f##*/}.part" && mv -f -- "$dir/.${f##*/}.part" "$dir/${f##*/}"
done
for n in "${names[@]}"; do
    echo "  $n  $(size "$dir/$n"), SHA-256 as the tested copy"
done
echo "  in $dir (licences: microsoft-dxc-license.txt and microsoft-dxc-llvm-license.txt beside them)"
