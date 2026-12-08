#!/usr/bin/env bash
# Build SWAN 41.51 from the official source tarball (see the SWAN Implementation Manual).
#
#   scripts/build_swan.sh swan4151.tar.gz [ser|omp|mpi] [prefix]
#
# Get the tarball from https://swanmodel.sourceforge.io/download/download.htm
# (SWAN is GPL software by Delft University of Technology; it is not bundled here).
#
# Uses CMake + Ninja when the tarball ships CMakeLists.txt, otherwise the
# Makefile + Perl route (make config; make ser|omp|mpi).
# Needs gfortran, perl, make (and cmake/ninja for the CMake route).
# Installs swan.exe (and swanrun) to <prefix>/bin. The default prefix,
# ${SWANAGENT_HOME:-~/.local/share/swanagent}, is where swanagent looks for it.
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,13p "$0"; exit 2; }
TARBALL=$(realpath "$1"); MODE=${2:-ser}
PREFIX=$(realpath -m "${3:-${SWANAGENT_HOME:-$HOME/.local/share/swanagent}}")
command -v gfortran >/dev/null || { echo "gfortran not found (e.g. apt install gfortran, brew install gcc)" >&2; exit 1; }
SRC=$(mktemp -d "${TMPDIR:-/tmp}/swansrc.XXXX")
trap 'rm -rf "$SRC"' EXIT
tar xzf "$TARBALL" -C "$SRC"
TOP=$(dirname "$(find "$SRC" -name swanmain.ftn -print -quit)")
[ -f "$TOP/../CMakeLists.txt" ] && TOP=$(realpath "$TOP/..")
cd "$TOP"
mkdir -p "$PREFIX/bin"
if [ -f CMakeLists.txt ]; then
  OPTS=()
  [ "$MODE" = omp ] && OPTS+=(-DUSEOPENMP=ON)
  [ "$MODE" = mpi ] && OPTS+=(-DUSEMPI=ON)
  mkdir -p build && cd build
  cmake .. -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" "${OPTS[@]}"
  cmake --build . -j"$(nproc 2>/dev/null || sysctl -n hw.ncpu)"
  cmake --install .
else
  make config
  make "$MODE"
  cp swan.exe "$PREFIX/bin/"
  [ -f swanrun ] && cp swanrun "$PREFIX/bin/" && chmod +x "$PREFIX/bin/swanrun"
fi
EXE=$(find "$PREFIX" -name 'swan.exe' -type f -print -quit)
[ "$EXE" = "$PREFIX/bin/swan.exe" ] || ln -sf "$EXE" "$PREFIX/bin/swan.exe"
echo "built: $EXE"
