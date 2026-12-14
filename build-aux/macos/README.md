# GNOME Builder on macOS (native GTK / Quartz)

This fork builds GNOME Builder 48.3 as a **native macOS app**: GTK 4 with
the `macos` (Quartz) backend — no X11, no XQuartz, no Flatpak — bundled
into a relocatable, ad-hoc codesigned `GNOME Builder.app` carrying its
own copies of GTK, libadwaita, GtkSourceView, VTE, and every other
library it links.

## Quick start (Intel Sonoma, x86_64)

Current Homebrew no longer ships Intel bottles, so this uses a
period-pinned Homebrew (4.6.0 + homebrew-core @ 2025-08-14), which
pours the frozen Sonoma Intel bottles for gtk4 4.18.6, libadwaita 1.7,
gtksourceview5 5.16, glib 2.84, … — all satisfying Builder 48.3's
version floors. (On Apple Silicon, a current Homebrew works too; set
`BREW_PREFIX` accordingly.)

```sh
# 1. period Homebrew (no sudo needed)
mkdir -p ~/homebrew-old
curl -fsSL https://github.com/Homebrew/brew/archive/refs/tags/4.6.0.tar.gz \
  | tar xz --strip 1 -C ~/homebrew-old
mkdir -p ~/homebrew-old/Library/Taps/homebrew/homebrew-core
cd ~/homebrew-old/Library/Taps/homebrew/homebrew-core
git init -q && git remote add origin https://github.com/Homebrew/homebrew-core.git
git fetch -q --depth 1 origin bff5b471f67c43f2eaa6d8828469f6221e7c9956
git checkout -q FETCH_HEAD
cd -

# 2. dependencies (bottles)
export HOMEBREW_NO_INSTALL_FROM_API=1 HOMEBREW_NO_AUTO_UPDATE=1
export PATH=~/homebrew-old/bin:$PATH
brew install meson ninja pkgconf gtk4 libadwaita gtksourceview5 libpanel \
  vte3 libpeas template-glib libdex jsonrpc-glib json-glib libgit2 \
  libgit2-glib libspelling editorconfig cmark libyaml llvm \
  desktop-file-utils gettext gobject-introspection adwaita-icon-theme

# 3. build + bundle
./build-aux/macos/build.sh
open "build-macos/GNOME Builder.app"
```

## What "all features" means on macOS

Every portable Builder plugin is built in (meson plugin options default
to on and are left on): Git, Clang/clangd, Meson/Make/CMake/Autotools/
Cargo/Gradle/Maven/NPM/Waf build systems, terminal (VTE), spell-check,
EditorConfig, CTags, the GDB debugger UI, Swift/SourceKit, Rust
Analyzer, gopls, TypeScript/Python/Bash language servers, Blueprint,
Vala, and the rest. External tools are discovered on `PATH` at runtime
(Homebrew/Cargo locations are included by the launcher).

Disabled, because they have no macOS equivalent and their meson builds
hard-error without Linux-only libraries:

| Plugin / feature | Why |
|---|---|
| Flatpak builds (`plugin_flatpak`) | needs libportal + OSTree; Flatpak doesn't exist on macOS |
| Manuals, HTML/Markdown/Sphinx previews, web browser | need WebKitGTK; no macOS build exists |
| Update manager | Linux-only (gated in its own meson.build) |
| Sysprof profiling, Podman runtime, QEMU devices, Valgrind | UI is built in, but the underlying Linux kernel facilities (perf, containers, binfmt, valgrind) don't exist on macOS; tools fail gracefully |
| `deviced` (iOS deployment) | requires the Flatpak plugin |

## Changes vs upstream 48.3

* `meson.build`: `pipe2` feature check (`HAVE_PIPE2`) — the same patch
  Homebrew carries for GNOME Builder on macOS (upstream issue #2415);
  darwin `safe_path` default now includes Homebrew locations.
* `src/libide/threading/ide-unix-fd-map.c`: use the local `pipe2()`
  shim only when `pipe2` is actually unavailable.
* `src/libide/gui/ide-application.c`, `src/plugins/git/gbp-git-client.c`,
  `src/plugins/clang/ide-clang-client.c`: honour
  `GNOME_BUILDER_{LIBEXEC_DIR,TYPELIB_DIR,ICONDIR}` environment
  overrides (`PACKAGE_*` paths are baked at build time; the overrides
  let the bundle relocate).
* `build-aux/macos/`: `build.sh` (meson pipeline), `launcher.c`
  (native bundle launcher — resolves the bundle from its own path,
  sets `GDK_BACKEND=macos`, `GSETTINGS_SCHEMA_DIR`, `XDG_DATA_DIRS`,
  `GI_TYPELIB_PATH`, … then execs the real binary), and `bundle.py`
  (assembles the .app: full `otool` dylib closure rewritten to
  `@rpath`, compiled GSettings schemas, fonts.conf for system fonts,
  `.icns` icon, Info.plist, ad-hoc codesigning inside-out).

The bundle is relocatable — move `GNOME Builder.app` anywhere and it
still launches. It is ad-hoc signed for local use (not notarized).
