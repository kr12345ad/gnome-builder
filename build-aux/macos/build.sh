#!/bin/sh
# build.sh — build GNOME Builder for native macOS (GTK 4 Quartz/"macos" backend)
# and assemble a relocatable GNOME Builder.app.
#
# Prerequisites (Homebrew, period-pinned for Intel Sonoma bottles):
#   HOMEBREW_NO_INSTALL_FROM_API=1 brew install meson ninja pkgconf gtk4 \
#     libadwaita gtksourceview5 libpanel vte3 libpeas template-glib libdex \
#     jsonrpc-glib json-glib libgit2 libgit2-glib libspelling editorconfig \
#     cmark libyaml llvm desktop-file-utils gettext gobject-introspection \
#     adwaita-icon-theme
#
# Usage:  build-aux/macos/build.sh [--skip-bundle]
# Env:    BREW_PREFIX (default: ~/homebrew-old, else first of
#                        ~/homebrew-old ~/homebrew /opt/homebrew /usr/local)
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$ROOT"

if [ -z "${BREW_PREFIX:-}" ]; then
  for p in "$HOME/homebrew-old" "$HOME/homebrew" /opt/homebrew /usr/local; do
    if [ -x "$p/bin/brew" ]; then BREW_PREFIX=$p; break; fi
  done
fi
: "${BREW_PREFIX:?brew not found; set BREW_PREFIX}"
# llvm is keg-only (needed for the Clang plugin's llvm-config)
export PATH="$BREW_PREFIX/opt/llvm/bin:$BREW_PREFIX/bin:$PATH"
export PKG_CONFIG_PATH="$BREW_PREFIX/lib/pkgconfig:$BREW_PREFIX/share/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
# g-ir-compiler / g-ir-scanner look for .gir files via XDG_DATA_DIRS
export XDG_DATA_DIRS="$BREW_PREFIX/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export GI_TYPELIB_PATH="$BREW_PREFIX/lib/girepository-1.0${GI_TYPELIB_PATH:+:$GI_TYPELIB_PATH}"

BUILD=$ROOT/build-macos
STAGE=$BUILD/stage
APP="$ROOT/build-macos/GNOME Builder.app"
SAFE_PATH="$BREW_PREFIX/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.cargo/bin:$HOME/bin"

# Plugin policy:
#  - Everything portable is left ON (meson boolean options default to true):
#    git, clang, clangd, meson, make, cmake, autotools, cargo, gradle, maven,
#    npm, waf, terminal, spellcheck, editorconfig, ctags, gdb UI, swift/
#    sourcekit, rust-analyzer, gopls, ts/py/bash LSPs, blueprint, vala, ...
#  - Disabled (no macOS equivalent / hard meson errors without Linux deps):
#    flatpak (libportal+ostree), manuals/html/markdown/sphinx previews and
#    web-browser (need WebKitGTK, which has no macOS build), update-manager
#    (Linux-gated in its own meson.build), deviced (requires flatpak plugin).
meson setup "$BUILD/build" \
  --prefix="$STAGE" \
  --buildtype=release \
  -Dwebkit=disabled \
  -Dplugin_flatpak=false \
  -Dplugin_manuals=false \
  -Dplugin_html_preview=false \
  -Dplugin_markdown_preview=false \
  -Dplugin_sphinx_preview=false \
  -Dplugin_update_manager=false \
  -Dplugin_deviced=false \
  -Dhelp=false \
  -Ddocs=false \
  -Dtracing=false \
  -Dprofiling=false \
  -Dtcmalloc=false \
  -Dnetwork_tests=false \
  -Dchannel=other \
  -Dwith_safe_path="$SAFE_PATH"

meson compile -C "$BUILD/build"
meson install -C "$BUILD/build"

echo "=== staged binary smoke test ==="
"$STAGE/bin/gnome-builder" --version || true

if [ "${1:-}" = "--skip-bundle" ]; then
  echo "stage: $STAGE"
  exit 0
fi

python3 "$ROOT/build-aux/macos/bundle.py" \
  --stage "$STAGE" \
  --brew "$BREW_PREFIX" \
  --app "$APP"

echo
echo "Built: $APP"
echo "Launch: open \"$APP\""
