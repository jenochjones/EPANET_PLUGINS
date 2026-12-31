# Building the Windows installer

The Windows installer (`EPANET-Plugins-<version>-Windows-x64-Setup.exe`)
contains `runepanet.exe`, `epanet2.dll`, the Python plugin host, example
plugins, toolkit headers/import library, and a bundled embeddable Python
runtime, so plugins work without a system Python installation. It installs
to `Program Files\EPANET Plugins`, adds Start Menu shortcuts and an
uninstaller, and can optionally add `bin` to the system PATH.

## Cross-compile from Linux (MinGW-w64)

```sh
sudo apt install gcc-mingw-w64-x86-64 nsis   # or your distro's packages

cmake -S SRC_engines -B build-windows \
  -DCMAKE_TOOLCHAIN_FILE=SRC_engines/packaging/windows/mingw-toolchain.cmake \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$PWD/build-windows/stage"
cmake --build build-windows
cmake --install build-windows
```

(Zig also works as the compiler: point `CMAKE_C_COMPILER`/`CMAKE_CXX_COMPILER`
at wrappers running `zig cc/c++ -target x86_64-windows-gnu`.)

## Add the bundled Python runtime

Download the embeddable package from python.org
(`python-3.12.8-embed-amd64.zip`), extract it to `build-windows/stage/python`,
and replace `python312._pth` with:

```text
python312.zip
.
..\share\epanet\python
```

That last line makes the `epanet_plugins` package importable by the bundled
interpreter, which `runepanet` finds automatically in `..\python` relative
to `bin\runepanet.exe`. `EPANET_PYTHON` still overrides it. Note the bundled
runtime has no pip/site-packages, so `--entry-points` plugins need a regular
Python installation; `--plugin`, `--plugin-dir` and `--plugin-module`
(relative to the working directory) work as-is.

Also copy `User_Manual/docs/tutorial.inp` into
`stage/share/epanet/examples/`, and `SRC_engines/LICENSE` to
`stage/LICENSE.txt` plus the top-level `README.md` to `stage/README.md`.

## Build the installer

```sh
makensis -DSTAGE="$PWD/build-windows/stage" \
  -DOUTFILE="$PWD/EPANET-Plugins-2.2.0-Windows-x64-Setup.exe" \
  SRC_engines/packaging/windows/epanet-plugins.nsi
```

Silent install: `EPANET-Plugins-2.2.0-Windows-x64-Setup.exe /S`
(add `/D=C:\path` to choose the folder; it must be the last argument).
