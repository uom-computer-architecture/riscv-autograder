# Rebuilding the corresponding sources

The source asset contains `Ripes/` with every pinned nested submodule and
`build-dependencies/` with the exact CMake-fetched sources used for the binary.
Qt and ICU sources are separate, checksum-listed assets on the same release.
Their license texts and upstream build instructions are included in those assets.

To rebuild Ripes on Ubuntu 22.04 x86-64, from the extracted source root:

```sh
sudo apt-get update
sudo apt-get install -y build-essential g++-11 cmake ninja-build git python3-venv \
  libgl1-mesa-dev libopengl-dev libxkbcommon-x11-0 libpulse-dev \
  libfontconfig1-dev libfreetype-dev libdbus-1-3 libglib2.0-0
python3 -m venv .aqt
.aqt/bin/pip install -r build-recipes/build-requirements.txt
. .aqt/bin/activate
.aqt/bin/aqt install-qt linux desktop 6.10.3 linux_gcc_64 -m qtcharts -O "$PWD/qt-sdk"
cmake -S Ripes -B build -GNinja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=/usr/bin/g++-11 \
  -DCMAKE_PREFIX_PATH="$PWD/qt-sdk/6.10.3/gcc_64" \
  -DRIPES_BUILD_TESTS=ON -DVSRTL_BUILD_TESTS=OFF \
  -DFETCHCONTENT_SOURCE_DIR_LIBELFIN="$PWD/build-dependencies/libelfin-src" \
  -DFETCHCONTENT_SOURCE_DIR_ELFIO="$PWD/build-dependencies/elfio-src" \
  -DFETCHCONTENT_SOURCE_DIR_CEREAL="$PWD/build-dependencies/cereal-src" \
  -DFETCHCONTENT_SOURCE_DIR_SIGNALS="$PWD/build-dependencies/signals-src" \
  -DFETCHCONTENT_SOURCE_DIR_MAGIC-ENUM="$PWD/build-dependencies/magic-enum-src"
cmake --build build --target Ripes tst_assembler tst_expreval tst_instructionrequirement -j2
for test in tst_assembler tst_expreval tst_instructionrequirement; do
  QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH="$PWD/qt-sdk/6.10.3/gcc_64/lib" \
    "build/test/$test"
done
```

The executable is `build/Ripes`. Qt remains dynamically linked. To use locally
rebuilt compatible Qt libraries, point `CMAKE_PREFIX_PATH` at that build's SDK
and install its runtime libraries/plugins in the documented runtime paths.
The manifest records compiler, component revisions, and installed file hashes.
Ubuntu package updates can change rebuilt binary hashes; reproduce the component
versions in the manifest when comparing builds. Release verification installs
and tests one archive rather than independently rebuilding each test platform.
