#!/bin/bash
# The setup for a Linux PC, as one file: build/ps5-setup/dist/SmashMP-PS5-Setup.AppImage. make.py runs this.
#
#   bash tools/ps5/installer/image/make_appimage.sh      (x86_64, podman or docker: everything else happens in the container)
#
# The program is frozen in Ubuntu 22.04, whose glibc 2.35 is the oldest it then runs on: SteamOS 3.5, Ubuntu 22.04, Debian 12,
# Fedora 36 and newer. It brings Python, Tk and the Noto fonts; a desktop has the rest. No proot: nothing runs Linux tools.
# build/ps5-setup/work/release.txt, when make.py --tag wrote it, names the release the setup installs.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd) ROOT=$(cd "$(dirname "$0")/../../../.." && pwd)
NAME=SmashMP-PS5-Setup
OUT=$ROOT/build/ps5-setup
RUNTIME=https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64
RUNTIME_SHA=2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d
BOX=$(command -v podman || command -v docker) || { echo "podman or docker is needed" >&2; exit 2; }

S=$OUT/appimage         # what the container gets; gone at the end
rm -rf "$S"; trap 'rm -rf "$S"' EXIT
mkdir -p "$S/art" "$S/data" "$OUT/dist"
cp "$HERE"/{app,console,desktop,gamefiles,playerzip,release,unpack}.py "$S/"
cp "$ROOT"/tools/{nsz,aes_ctr,objcache,patient}.py "$S/"    # unpack.py's: a compressed package made plain (make.py TOOLS)
cp "$ROOT/LICENSE" "$S/data/"
if [[ -f $OUT/work/release.txt ]]; then cp "$OUT/work/release.txt" "$S/data/"; fi
cp "$ROOT/tools/ps5/launcher/branding/icon0.png" "$S/art/"
cat > "$S/AppRun" <<'EOF'
#!/bin/sh
export APPDIR=${APPDIR:-$(dirname "$(readlink -f "$0")")}
exec "$APPDIR/app/SmashMP-PS5" "$@"
EOF
printf '[Desktop Entry]\nType=Application\nName=SmashMP for PS5\nExec=SmashMP-PS5\nIcon=smashmp-ps5\nCategories=Game;\nTerminal=false\nStartupWMClass=SmashMP-PS5\n' \
    > "$S/smashmp-ps5.desktop"

cat > "$S/Containerfile" <<'EOF'
FROM docker.io/library/ubuntu:22.04
RUN apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
        python3 libpython3.10 python3-tk python3-pip binutils fonts-noto-core ca-certificates curl squashfs-tools \
    && pip install -q pyinstaller==6.22.3 pycryptodomex==3.24.2 zstandard==0.25.0
ARG NAME RUNTIME RUNTIME_SHA
COPY . /src/
RUN cd /src && python3 -m PyInstaller --noconfirm --log-level WARN --onedir --name SmashMP-PS5 \
        --add-data data:. --add-data art:art app.py \
    && A=/out/AppDir && mkdir -p $A/fonts && cp -a dist/SmashMP-PS5 $A/app \
    && cp /usr/share/fonts/truetype/noto/NotoSans-Regular.ttf /usr/share/fonts/truetype/noto/NotoSans-Bold.ttf \
          /usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf /usr/share/fonts/truetype/noto/NotoSansMath-Regular.ttf $A/fonts/ \
    && cp /usr/share/doc/fonts-noto-core/copyright $A/fonts/LICENSE \
    && cp AppRun smashmp-ps5.desktop $A/ && chmod 755 $A/AppRun \
    && cp art/icon0.png $A/smashmp-ps5.png && ln -s smashmp-ps5.png $A/.DirIcon \
    && curl -fsSL -o /out/runtime "$RUNTIME" && echo "$RUNTIME_SHA  /out/runtime" | sha256sum -c --quiet \
    && mksquashfs $A /out/fs -root-owned -noappend -comp zstd -Xcompression-level 19 -quiet -no-progress \
    && cat /out/runtime /out/fs > "/out/$NAME.AppImage" && chmod 755 "/out/$NAME.AppImage"
EOF
"$BOX" build -q -t smashmp-ps5-appimage --build-arg NAME="$NAME" --build-arg RUNTIME="$RUNTIME" --build-arg RUNTIME_SHA="$RUNTIME_SHA" \
    "$S" > /dev/null
id=$("$BOX" create smashmp-ps5-appimage /bin/true)
"$BOX" cp "$id:/out/$NAME.AppImage" "$OUT/dist/$NAME.AppImage"
"$BOX" rm "$id" > /dev/null; "$BOX" rmi smashmp-ps5-appimage > /dev/null
ls -la "$OUT/dist/$NAME.AppImage"
