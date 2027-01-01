# Third-party sources

The two codec libraries the game needs are built from these sources during the game build
(`tools/codec_libs.py`, called from `tools/cc.py` when the program is linked), so music and
movies work without anything to download or set up. Their license texts are here too
([notices](../NOTICE.md)). Every file is a verbatim copy from the upstream release named below,
except for the one line listed under [Local changes](#local-changes), and the selection can be
checked against that release's archive.

| Library | Version | Upstream archive | SHA-256 of the archive |
| :--- | :--- | :--- | :--- |
| libopus | 1.5.2 | https://github.com/xiph/opus/releases/download/v1.5.2/opus-1.5.2.tar.gz | `65c1d2f78b9f2fb20082c38cbe47c951ad5839345876e46941612ee87f9a7ce1` |
| libvpx | 1.15.2 | https://github.com/webmproject/libvpx/archive/refs/tags/v1.15.2.tar.gz | `26fcd3db88045dee380e581862a6ef106f49b74b6396ee95c2993a260b4636aa` |

## opus/

The sources that opus's own build lists for a floating-point x86 build with its SSE, SSE4.1 and
AVX2 intrinsics (`celt_sources.mk`: `CELT_SOURCES`, `_X86_RTCD`, `_SSE`, `_SSE2`, `_SSE4_1`,
`_AVX2`; `silk_sources.mk`: `SILK_SOURCES`, `_X86_RTCD`, `_SSE4_1`, `_AVX2`, `_FLOAT`,
`_FLOAT_AVX2`; `opus_sources.mk`: `OPUS_SOURCES`, `_FLOAT`), plus the headers they include (found
by compiling each file with `clang-cl /showIncludes`), `COPYING` and `AUTHORS`. Left out: the
fixed-point and ARM/MIPS code, the `dnn/` neural-network extensions (not needed to decode), the
tests, docs and build system.

`codec_libs.py` compiles them with the defines opus's build system would set for this
configuration: `OPUS_BUILD`, `USE_ALLOCA`, `HAVE_LRINT`, `HAVE_LRINTF`, `PACKAGE_VERSION`, and
`OPUS_X86_MAY_HAVE_*` with `OPUS_X86_PRESUME_*` for SSE, SSE2, SSE4.1 and AVX2 (the whole program
is built for AVX2, so there is nothing to detect at run time). For the build for older processors
(`x86-64-v2`, `tools/isa.py`) the AVX2 pair is left out, and with it the AVX2 files
(`silk/x86/NSQ_del_dec_avx2.c`, `silk/float/x86/inner_product_FLP_avx2.c`, `celt/x86/pitch_avx.c`).

## libvpx/

The VP9 decoder only, in plain C: the `.c` files that libvpx's makefiles select for this
configuration (`vp9/vp9_common.mk`, `vp9/vp9dx.mk`, `vpx_dsp/vpx_dsp.mk`, `vpx_scale/vpx_scale.mk`,
`vpx_mem/vpx_mem.mk`, `vpx_ports/vpx_ports.mk`, `vpx_util/vpx_util.mk`, `vpx/vpx_codec.mk`), plus
the headers they include, `LICENSE`, `PATENTS` and `AUTHORS`. No assembly: the `.asm` files need
nasm, and the intrinsics files depend on symbols from them. Measured on the game's 1280x720 title
movie, the plain C decoder manages about 570 frames a second (four threads), the assembly about
1,100; the game shows 30.

`config/` holds what libvpx's `configure` and `make` generate for this configuration, so that no
configure run is needed:

```sh
./configure --target=x86_64-win64-vs17 --disable-vp8 --disable-vp9-encoder --enable-vp9-decoder \
    --disable-examples --disable-tools --disable-docs --disable-unit-tests --disable-install-docs \
    --disable-install-bins --disable-install-srcs --disable-webm-io --disable-libyuv \
    --disable-postproc --disable-vp9-postproc --disable-runtime-cpu-detect --disable-mmx \
    --disable-sse --disable-sse2 --disable-sse3 --disable-ssse3 --disable-sse4_1 --disable-avx \
    --disable-avx2 --disable-avx512
```

- `vpx_config.h`: as written by `configure` (which needs nasm or yasm on the PATH even for this
  assembly-free configuration).
- `vp9_rtcd.h`, `vpx_dsp_rtcd.h`, `vpx_scale_rtcd.h`: `build/make/rtcd.pl --arch=x86_64
  --sym=<name> --config=libs-x86_64-win64-vs17.mk --disable-avx512 <defs .pl>`, as the makefiles
  run it (`vpx_dsp/vpx_dsp_rtcd_defs.pl`, `vp9/common/vp9_rtcd_defs.pl`,
  `vpx_scale/vpx_scale_rtcd.pl`).
- `vpx_version.h`: `build/make/version.sh <source dir> vpx_version.h`.

`config-arm64/` is the same for the macOS build (arm64, plain C): see its `README.md`. On arm64,
`tools/codec_libs.py` (`build_static`) compiles opus without the `x86` folders and the
`OPUS_X86_*` defines, and libvpx with `config-arm64/` in place of `config/`.

## vulkan-headers/

Not a library: the Khronos Group's C headers for Vulkan, for the Vulkan back end in development
(`runtime/gpu_vulkan.c`; docs/TECHNICAL.md, "A second back end: Vulkan"). `tools/cc.py` adds
`SSBU_HAVE_VULKAN` and this `include/` folder to the runtime's flags when they are here. Nothing is
linked: the program loads the system's Vulkan loader (`vulkan-1.dll`) at run time.

Taken from https://github.com/KhronosGroup/Vulkan-Headers, tag `v1.4.365` (commit
`c46850864f4661461b0f6cb9922c058ffea4915e`), byte for byte as git has them: `include/vulkan/`'s
`vulkan.h`, `vulkan_core.h`, `vk_platform.h` and `vulkan_win32.h` (the C API and Windows' window
surfaces; not the C++ headers or the other systems' surfaces), `include/vk_video/` (which
`vulkan_core.h` includes), `LICENSE.md` and `LICENSES/` (Apache-2.0 OR MIT). `SHA256SUMS` lists every
file's SHA-256; `tests/test_renderer_option.py` checks them. To update: take the same files from a
newer tag and write `SHA256SUMS` again (`sha256sum` of each file, in that format).

## fonts_open/

Not a library: open fonts used in place of a firmware font that isn't there, taken unmodified
(only renamed) from the suyu repository. [Its README](fonts_open/README.md) says which runtime
reads them, and lists each file's source, checksum and licence.

## PS5 archive readers

The PS5 launcher reads compressed game cards with Igor Pavlov’s LZMA SDK 26.06. The selected C files are public domain. [Source and notices](lzma-sdk/README.md)

The PS5 launcher uses the public Zstandard 1.5.7 header to read the version stored in the game resource archive. The console kit supplies the Zstandard library. [Upstream header](https://github.com/facebook/zstd/blob/f8745da6ff1ad1e7bab384bd1f9d742439278e99/lib/zstd.h) · [BSD license](zstd/LICENSE)

## PS5 Infinity sign-in (optional)

Used only by a PS5 build made with `build_launcher.py --infinity-lib` ([docs/PS5.md](../docs/PS5.md), "Playing on Infinity").

- `infinity/infinity.h`: the Infinity SDK's C API, version 1, byte for byte from
  `include/infinity.h` of infinity-sdk commit `93ffcdd` (MIT, `infinity/LICENSE`). SHA-256
  `6dc7930720852326126146c89042dcea31bc4be39dbc299b518f6aee7548b057`. The library itself
  (`libinfinity.a`) is not here: the SDK's `ps5/build.py` builds it into the launcher's build folder.
  The header only ever grows at its end, so a newer library keeps working with this copy.
- `infinity/parts/`: the SDK's ready-made account page, as MKWRecompMP's PS5 port uses it. The files are
  byte for byte from `parts/` of the same commit `93ffcdd`, in its own layout, because `page.c` includes
  `../include/infinity_page.h`. MIT, `infinity/parts/LICENSE`. SHA-256:
  - `include/infinity_page.h` `20302fb2da67ee81f8a9b51fde3dd9f507cea0689c6cc3c67cab1626c7f9a9d6`
  - `src/page.c` `1d60be889b6f2907650459d5b234ba7b7be243bdcb1ba4ddafe6a624a58b5284`
  - `src/os.h` `c24cab37402466fe1fe52c33f50d42122a5c308f18dfd6cfd86842034a8613ee`
  - `src/os_ps5.c` `a31ca1cd27b76668081451d6d8a57fa30bf83e57dc1d59ecbd9ec57ada168dd5`
  - `src/qrcodegen.c` `7628f837d47b8003dc930da7ef1b7b0b68c03db6b68e374f2606725da4d7f67f`
  - `src/qrcodegen.h` `b620fa9ffbfe53b0119a08008f4752a1f2ec28863df551404568664e9d1acf1d`
  - `LICENSE` `3eb1b2fa7e667c6978981557411253c74ec9a62627eea93e87c3a78ec1d63203`

  `qrcodegen.c` and `.h` are Project Nayuki's QR Code generator v1.8.0. They are MIT too, and the notice
  is at the top of `qrcodegen.c`; the build copies it to `licenses/qrcodegen.txt`. The page's translations
  (`parts/texts`) are not here: SSU's PS5 menus are in English, so the page uses its own English texts.

## Local changes

- `opus/silk/x86/NSQ_del_dec_avx2.c`: `#ifdef _MSC_VER` became
  `#if defined(_MSC_VER) && !defined(__clang__)`. Under that test the file defines its own
  `__builtin_sadd_overflow` and `__builtin_ctz` for Microsoft's compiler, which lacks them.
  clang-cl also defines `_MSC_VER` but has both built in, and older clang-cl versions refuse a
  definition of a built-in function ("definition of builtin function '__builtin_ctz'"), so the
  build stopped there for players whose Visual Studio came with one. Upstream opus still has
  `#ifdef _MSC_VER` (checked against its main branch, October 2026). When you update opus,
  apply this change again unless upstream has made it.

## infinity-sdk/

A submodule, not a copy: the [Infinity SDK](https://github.com/InfinityMP/infinity-sdk) (MIT, with BearSSL in its Switch kit, MIT), whose
`switch/` kit makes the patch for the Switch (`nx/README.md`). Pinned by commit; not changed here.

## Updating a library

Take the new release's archive, repeat the selection above (the file lists come from the
makefiles; the header set from `clang-cl /showIncludes` over the selected sources), redo the
[local changes](#local-changes) the new release still needs, regenerate
`libvpx/config/` and `libvpx/config-arm64/` (its `README.md` says how), replace the folder, update
the table above and the versions in `tools/codec_libs.py` (`PACKAGE_VERSION`) and `NOTICE.md`, then
build: `python tools/codec_libs.py --force` compiles both in a few seconds, and
`tests/test_codec_libs.py` checks the layout.


## Optional yuzu room client

third_party/enet/include contains the public headers from ENet v1.3.18 (Lee Salzman), with its MIT LICENSE in third_party/enet/LICENSE. The optional Windows client dynamically loads the matching ENet DLL and Zstd; native OpenSmash networking does not require those DLLs.

Run tools/yuzu_client_deps.py to download checksummed upstream source archives and build the optional DLLs under build/yuzu. Pinned sources and hashes are in that script; dependency license files are copied beside the DLLs. Only the client is exposed by OpenSmash. See docs/YUZU_CLIENT.md.
