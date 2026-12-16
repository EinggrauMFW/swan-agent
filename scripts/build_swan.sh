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
# `python -m swanagent setup --mpi` runs `build_swan.sh SRC mpi $SWANAGENT_HOME/mpi`.
#
# mpi needs an MPI Fortran wrapper: Linux `apt install openmpi-bin libopenmpi-dev` (or
# MPICH), macOS `brew install gcc open-mpi`. Windows: run this in an MSYS2 UCRT64 shell with
# `pacman -S make perl mingw-w64-ucrt-x86_64-gcc-fortran mingw-w64-ucrt-x86_64-msmpi` and the
# MS-MPI runtime (msmpisetup.exe) installed; the SWAN Makefile does not know MSYS2, so this
# script writes macros.inc itself (gfortran + mpif.h + -lmsmpi) and copies the MSYS2 DLLs the
# build loads next to swan.exe (msmpi.dll comes from the MS-MPI runtime).
#
# Metis (MPI runs on unstructured meshes): SWAN 41.45A+ splits an unstructured mesh over the
# MPI processes with Metis itself (no ADCIRC adcprep). For mpi builds this script links Metis
# when it finds metis.h under $METISROOT, /usr, /usr/local, /opt/homebrew or $MINGW_PREFIX
# (apt install libmetis-dev; brew install metis; pacman -S mingw-w64-ucrt-x86_64-metis).
# METISROOT=none builds without it. Metis must use 32-bit integers and reals (the packaged
# builds do).
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,13p "$0"; exit 2; }
TARBALL=$(realpath "$1"); MODE=${2:-ser}
# (macOS realpath has no -m: create the folder, then resolve it)
mkdir -p "${3:-${SWANAGENT_HOME:-$HOME/.local/share/swanagent}}"
PREFIX=$(cd "${3:-${SWANAGENT_HOME:-$HOME/.local/share/swanagent}}" && pwd -P)
command -v gfortran >/dev/null || { echo "gfortran not found (e.g. apt install gfortran, brew install gcc)" >&2; exit 1; }
case "$(uname -s)" in MINGW*|UCRT*|CLANG*|MSYS*) ON_MSYS2=1;; *) ON_MSYS2=;; esac
if [ "$MODE" = mpi ] && [ -z "$ON_MSYS2" ] && ! command -v mpifort >/dev/null && ! command -v mpif90 >/dev/null; then
  echo "no MPI Fortran compiler (mpifort/mpif90): apt install openmpi-bin libopenmpi-dev, or brew install open-mpi" >&2
  exit 1
fi
SRC=$(mktemp -d "${TMPDIR:-/tmp}/swansrc.XXXX")
trap 'rm -rf "$SRC"' EXIT
tar xzf "$TARBALL" -C "$SRC"
TOP=$(dirname "$(find "$SRC" -name swanmain.ftn -print -quit)")
[ -f "$TOP/../CMakeLists.txt" ] && TOP=$(realpath "$TOP/..")
cd "$TOP"
mkdir -p "$PREFIX/bin"
METIS=
if [ "$MODE" = mpi ] && [ "${METISROOT:-}" != none ]; then
  for d in ${METISROOT:-} ${MINGW_PREFIX:-} /usr /usr/local /opt/homebrew; do
    if [ -f "$d/include/metis.h" ]; then
      if grep -Eq '^#define (IDX|REAL)TYPEWIDTH 64' "$d/include/metis.h"; then
        echo "skipping Metis in $d: built with 64-bit types, SWAN needs 32" >&2; continue
      fi
      METIS=$d; break
    fi
  done
  [ -n "$METIS" ] && echo "linking Metis from $METIS (MPI on unstructured meshes)" \
                  || echo "no Metis found: MPI will work on regular/curvilinear grids only" >&2
fi
if [ -f CMakeLists.txt ]; then
  OPTS=()
  [ "$MODE" = omp ] && OPTS+=(-DUSEOPENMP=ON)
  [ "$MODE" = mpi ] && OPTS+=(-DUSEMPI=ON)
  mkdir -p build && cd build
  cmake .. -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" "${OPTS[@]}"
  cmake --build . -j"$(nproc 2>/dev/null || sysctl -n hw.ncpu)"
  cmake --install .
elif [ -n "$ON_MSYS2" ]; then
  # MSYS2 (Windows): platform.pl does not recognise MSYS2's uname, so write macros.inc here
  [ -n "${MINGW_PREFIX:-}" ] || { echo "run this from an MSYS2 UCRT64 (or MINGW64) shell" >&2; exit 1; }
  if [ "$MODE" = mpi ] && [ ! -f "$MINGW_PREFIX/include/mpif.h" ]; then
    echo "mpif.h not found: pacman -S \${MINGW_PACKAGE_PREFIX}-msmpi" >&2; exit 1
  fi
  cat > macros.inc <<EOF
F90_SER = gfortran
F90_OMP = gfortran
F90_MPI = gfortran
FLAGS_OPT = -O
FLAGS_MSC = -w -fno-second-underscore -fallow-argument-mismatch -fno-range-check
FLAGS90_MSC = \$(FLAGS_MSC) -ffree-line-length-none
FLAGS_DYN =
FLAGS_SER =
FLAGS_OMP = -fopenmp
FLAGS_MPI =
INCS_SER =
INCS_OMP =
INCS_MPI =
LIBS_SER =
LIBS_OMP =
LIBS_MPI = -L$MINGW_PREFIX/lib -lmsmpi
PART_OBJS =
NCF_OBJS =
OUT = -o 
EXTO = o
MAKE = make
RM = rm -f
swch = -unix -impi
EOF
  if [ -n "$METIS" ]; then
    sed -i -e "s|^LIBS_MPI = |LIBS_MPI = -L$METIS/lib -lmetis |" -e 's|^PART_OBJS =.*|PART_OBJS = SwanParallel.o|' \
        -e 's|^swch = .*|swch = -unix -impi -metis|' macros.inc
  fi
  # SWAN's own MODULE MPI (switch -impi) includes mpif.h. Copy the header (and the mpifptr.h it
  # includes) here instead of adding -I$MINGW_PREFIX/include: that folder also holds MS-MPI's
  # prebuilt mpi.mod, which gfortran would pick over SWAN's and which does not link.
  if [ "$MODE" = mpi ]; then
    cp "$MINGW_PREFIX/include/mpif.h" .
    for f in "$MINGW_PREFIX/include/mpifptr.h" "$MINGW_PREFIX/include/x64/mpifptr.h"; do
      [ -f "$f" ] && cp "$f" . && break
    done
  fi
  make "$MODE"
  cp swan.exe "$PREFIX/bin/"
  [ -f hcat.exe ] && cp hcat.exe "$PREFIX/bin/"
  # MS-MPI ships only an import library (no static msmpi), so the build is dynamic: copy the
  # MSYS2 DLLs it loads (gfortran runtime, Metis, ...) next to it; msmpi.dll itself comes
  # from the Microsoft MPI runtime in System32
  for dll in $(ldd swan.exe | awk '{print $3}' | grep -i "^$MINGW_PREFIX/bin/"); do
    cp "$dll" "$PREFIX/bin/"
  done
else
  make config
  if [ -n "$METIS" ]; then
    # platform.pl writes an empty "METISROOT =" line; fill it in
    perl -pi -e "s|^METISROOT\s*=.*|METISROOT = $METIS|" macros.inc
    grep -q "^METISROOT = $METIS" macros.inc || { echo "could not set METISROOT in macros.inc" >&2; exit 1; }
  fi
  make "$MODE"
  [ "$MODE" = mpi ] && [ -f hcat.exe ] && cp hcat.exe "$PREFIX/bin/"
  cp swan.exe "$PREFIX/bin/"
  [ -f swanrun ] && cp swanrun "$PREFIX/bin/" && chmod +x "$PREFIX/bin/swanrun"
fi
EXE=$(find "$PREFIX" -name 'swan.exe' -type f -print -quit)
[ "$EXE" = "$PREFIX/bin/swan.exe" ] || ln -sf "$EXE" "$PREFIX/bin/swan.exe"
echo "built: $EXE"
