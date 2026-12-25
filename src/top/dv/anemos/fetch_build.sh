#!/usr/bin/env bash
# ANEMOS (github.com/gem5-X/cnm_framework, BSD-3) as a pinned external
# dependency: fetches it at the pinned commit into src/top/dv/anemos/sim/
# (git-ignored; nothing from ANEMOS is committed), builds its pseudo-channel
# simulator from the unchanged sources, and runs a NOP/EXIT kernel on it.
# Local only, not CI. See src/top/dv/doc/anemos_build.md.
#
#   src/top/dv/anemos/fetch_build.sh            fetch if missing, build, run the kernel
#   src/top/dv/anemos/fetch_build.sh --fresh    delete sim/ first: a clean checkout and build
#   src/top/dv/anemos/fetch_build.sh --no-run   fetch and build only
#
# Needs: git, GNU make, g++ with C++17, Python 3, and SystemC 2.3 (headers and
# library; found by the compiler's default paths, or under $SYSTEMC_HOME).
# CXXSTD (default c++17) must be the standard the SystemC library was built
# for. Nothing is installed: a missing tool is reported and the script stops.
set -euo pipefail

PIN=f2d401874d9931e10dbdfdd841d2034f290297c7      # ANEMOS "Changed framework name"
URL=https://github.com/gem5-X/cnm_framework.git

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd -P)"
SIM="$HERE/sim"
SRC="$SIM/cnm_framework"
BUILD="$SIM/build"
CXXSTD="${CXXSTD:-c++17}"
export CXXSTD

fresh=0 run=1
for arg in "$@"; do
    case "$arg" in
        --fresh) fresh=1 ;;
        --no-run) run=0 ;;
        -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "fetch_build: unknown option $arg (see --help)" >&2; exit 2 ;;
    esac
done

say() { printf '\n== %s\n' "$*"; }
die() { printf 'fetch_build: %s\n' "$*" >&2; exit 1; }

# --- 1. toolchain: check, never install --------------------------------------
say "toolchain"
missing=()
for tool in git make g++ python3; do
    command -v "$tool" >/dev/null || missing+=("$tool")
done
[ ${#missing[@]} -eq 0 ] || die "missing: ${missing[*]} (install them; this script installs nothing)"
echo "git     $(git --version | awk '{print $3}')"
echo "make    $(make --version | head -1 | awk '{print $3}')"
echo "g++     $(g++ -dumpfullversion)"
echo "python3 $(python3 -c 'import sys; print(sys.version.split()[0])')"

mkdir -p "$BUILD"
sc_inc=() sc_lib=()
if [ -n "${SYSTEMC_HOME:-}" ]; then
    sc_inc=(-I"$SYSTEMC_HOME/include")
    for d in lib-linux64 lib64 lib; do
        [ -d "$SYSTEMC_HOME/$d" ] && { sc_lib=(-L"$SYSTEMC_HOME/$d" -Wl,-rpath,"$SYSTEMC_HOME/$d"); break; }
    done
fi
cat > "$BUILD/sc_check.cpp" <<'EOF'
#include <cstdio>
#include "systemc.h"
int sc_main(int, char **) { std::printf("%s\n", SC_VERSION); return 0; }
EOF
if ! g++ -std="$CXXSTD" "${sc_inc[@]}" -o "$BUILD/sc_check" "$BUILD/sc_check.cpp" \
        "${sc_lib[@]}" -lsystemc >"$BUILD/sc_check.log" 2>&1; then
    cat "$BUILD/sc_check.log" >&2
    if grep -q 'systemc.h: No such file' "$BUILD/sc_check.log"; then
        die "SystemC not found: install SystemC 2.3 (Ubuntu: libsystemc-dev) or set SYSTEMC_HOME"
    elif grep -q 'sc_api_version' "$BUILD/sc_check.log"; then
        die "this SystemC was built for another C++ standard than CXXSTD=$CXXSTD; set CXXSTD to it"
    fi
    die "a SystemC test program doesn't build with -std=$CXXSTD (log above)"
fi
echo "SystemC $(SYSTEMC_DISABLE_COPYRIGHT_MESSAGE=1 "$BUILD/sc_check")  (-std=$CXXSTD${SYSTEMC_HOME:+, SYSTEMC_HOME=$SYSTEMC_HOME})"

# --- 2. fetch at the pinned commit -------------------------------------------
say "fetch ANEMOS $PIN"
if [ $fresh -eq 1 ]; then
    rm -rf "$SRC" "$BUILD"
    mkdir -p "$BUILD"
fi
cloned=0
if [ ! -d "$SRC/.git" ]; then
    git clone --quiet --no-checkout "$URL" "$SRC"
    cloned=1
fi
if ! git -C "$SRC" cat-file -e "$PIN^{commit}" 2>/dev/null; then
    git -C "$SRC" fetch --quiet origin
fi
git -C "$SRC" cat-file -e "$PIN^{commit}" 2>/dev/null || die "$URL has no commit $PIN"
if [ $cloned -eq 1 ] || [ "$(git -C "$SRC" rev-parse HEAD 2>/dev/null || true)" != "$PIN" ]; then
    [ $cloned -eq 1 ] || [ -z "$(git -C "$SRC" status --porcelain 2>/dev/null)" ] || die "$SRC has local changes; rerun with --fresh"
    git -C "$SRC" -c advice.detachedHead=false checkout --quiet --detach "$PIN"
fi
[ "$(git -C "$SRC" rev-parse HEAD)" = "$PIN" ] || die "checkout is not at $PIN"
[ -z "$(git -C "$SRC" status --porcelain)" ] || die "$SRC differs from $PIN (git status); rerun with --fresh"
echo "$SRC at $(git -C "$SRC" log -1 --format='%H %ad %s' --date=short)"

# Never use Samsung's PIMSimulator or PIMLibrary (CLAUDE.md, Sources). This
# was checked by hand at $PIN; the check stays here in case the pin moves.
if git -C "$SRC" grep -I -l -i -E 'PIMSimulator|PIMLibrary' >/dev/null; then
    die "the ANEMOS tree mentions PIMSimulator or PIMLibrary: stop and report it, don't use it"
fi

# --- 3. build ------------------------------------------------------------------
say "build pim-cores (ANEMOS's sources, unchanged), DV's layout probe and probe testbench"
make --no-print-directory -s -f "$HERE/anemos.mk" -C "$BUILD" -j"$(nproc)" \
    ANEMOS="$SRC" HERE="$HERE" CXXSTD="$CXXSTD" SYSTEMC_HOME="${SYSTEMC_HOME:-}"
echo "built $BUILD/pim-cores, layout and probe_tb"

# --- 4. run the NOP/EXIT kernel ---------------------------------------------------
if [ $run -eq 1 ]; then
    say "run the NOP/EXIT kernel"
    python3 -I "$HERE/nop_exit.py" --build "$BUILD"
fi
