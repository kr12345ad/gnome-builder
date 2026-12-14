#!/usr/bin/env python3
"""Assemble GNOME Builder.app (native GTK macOS/Quartz bundle).

Usage:
    bundle.py --stage <meson-install-prefix> --brew <brew-prefix> \
              --app "<path>/GNOME Builder.app"

The bundle is self-contained and relocatable:
  Contents/MacOS/gnome-builder-launcher   (native C launcher, sets env, execs)
  Contents/Resources/bin/gnome-builder    (real executable)
  Contents/Resources/lib/                 (rewritten dylib closure, @rpath)
  Contents/Resources/libexec/             (gnome-builder-git / -clang helpers)
  Contents/Resources/share/               (schemas, icons, gtksourceview, locale)
  Contents/Resources/etc/fonts/fonts.conf

All dylib install names are rewritten to @rpath/<basename> and every
binary carries multiple LC_RPATHs (@executable_path/../lib,
@loader_path/../lib, ...) so the .app works from any location.
"""
import argparse
import glob
import os
import plistlib
import shutil
import subprocess
import sys

SYSTEM_PREFIXES = ("/usr/lib/", "/System/Library/", "/System/Cryptexes/")


def run(cmd, **kw):
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, **kw)


def otool_deps(path):
    out = subprocess.run(["otool", "-L", path], capture_output=True, text=True)
    if out.returncode != 0:
        return []
    deps = []
    for line in out.stdout.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        dep = line.split()[0]
        deps.append(dep)
    return deps


def is_system(payload):
    return payload.startswith(SYSTEM_PREFIXES)


def copy_tree(src, dst):
    if os.path.isdir(src):
        shutil.copytree(src, dst, dirs_exist_ok=True)
    elif os.path.isfile(src):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, help="meson install prefix")
    ap.add_argument("--brew", required=True, help="Homebrew prefix with GTK stack")
    ap.add_argument("--app", required=True, help="output .app path")
    args = ap.parse_args()

    stage = os.path.abspath(args.stage)
    brew = os.path.abspath(args.brew)
    app = os.path.abspath(args.app)
    contents = os.path.join(app, "Contents")
    macos = os.path.join(contents, "MacOS")
    res = os.path.join(contents, "Resources")
    rlib = os.path.join(res, "lib")

    if os.path.exists(app):
        shutil.rmtree(app)
    for d in (macos, os.path.join(res, "bin"), os.path.join(res, "libexec"),
              rlib, os.path.join(res, "share"), os.path.join(res, "etc", "fonts")):
        os.makedirs(d)

    # ---- 1. Builder's own install tree ---------------------------------
    copy_tree(os.path.join(stage, "bin"), os.path.join(res, "bin"))
    copy_tree(os.path.join(stage, "libexec"), os.path.join(res, "libexec"))
    copy_tree(os.path.join(stage, "share"), os.path.join(res, "share"))
    copy_tree(os.path.join(stage, "lib"), rlib)
    # helpers also live in libexec; make sure bin/ is not polluted with them
    for helper in ("gnome-builder-git", "gnome-builder-clang", "gnome-builder-deviced"):
        src = os.path.join(res, "bin", helper)
        dst = os.path.join(res, "libexec", helper)
        if os.path.isfile(src) and not os.path.exists(dst):
            shutil.move(src, dst)

    # ---- 2. Dependency data files --------------------------------------
    # icon theme (Adwaita), mime db, translations, gtksourceview data
    copy_tree(os.path.join(brew, "share", "icons", "hicolor"),
              os.path.join(res, "share", "icons", "hicolor"))
    copy_tree(os.path.join(brew, "share", "mime"),
              os.path.join(res, "share", "mime"))
    copy_tree(os.path.join(brew, "share", "gtksourceview-5"),
              os.path.join(res, "share", "gtksourceview-5"))
    # system schemas required by GTK/libadwaita (gsettings-desktop-schemas:
    # font-name, color-scheme, gtk-theme, ...); merged with Builder's own
    copy_tree(os.path.join(brew, "share", "glib-2.0", "schemas"),
              os.path.join(res, "share", "glib-2.0", "schemas"))
    copy_tree(os.path.join(brew, "share", "locale"),
              os.path.join(res, "share", "locale"))
    # GTK4 modules (im-quartz, print backends), pixbuf loaders, GIO modules
    copy_tree(os.path.join(brew, "lib", "gtk-4.0"),
              os.path.join(rlib, "gtk-4.0"))
    copy_tree(os.path.join(brew, "lib", "gdk-pixbuf-2.0"),
              os.path.join(rlib, "gdk-pixbuf-2.0"))
    copy_tree(os.path.join(brew, "lib", "gio"),
              os.path.join(rlib, "gio"))
    copy_tree(os.path.join(brew, "lib", "girepository-1.0"),
              os.path.join(rlib, "girepository-1.0"))
    # gdk-pixbuf loads pluggable image loaders listed in a cache file whose
    # entries are absolute paths. Generate it for the bundled loaders and
    # replace the bundle prefix with a token; the launcher substitutes the
    # real (possibly moved) location at startup into a per-user cache file.
    loader_dir = os.path.join(rlib, "gdk-pixbuf-2.0", "2.10.0", "loaders")
    query = os.path.join(brew, "bin", "gdk-pixbuf-query-loaders")
    stale = os.path.join(rlib, "gdk-pixbuf-2.0", "2.10.0", "loaders.cache")
    if os.path.exists(stale):
        os.remove(stale)
    if os.path.isdir(loader_dir) and os.path.isfile(query):
        modules = sorted(
            os.path.join(loader_dir, f)
            for f in os.listdir(loader_dir)
            if f.endswith((".so", ".dylib")))
        qres = subprocess.run([query, *modules], capture_output=True, text=True)
        if qres.returncode == 0 and qres.stdout:
            cache = qres.stdout.replace(rlib, "@@RES@@/lib")
            with open(os.path.join(loader_dir, "..", "loaders.cache.template"), "w") as fh:
                fh.write(cache)
            print(f"loaders cache: {len(modules)} modules -> loaders.cache.template")
        else:
            print("  ! gdk-pixbuf-query-loaders failed", qres.stderr[:200],
                  file=sys.stderr)

    # ---- 3. dylib closure ----------------------------------------------
    # Seed with every executable/module already in the bundle, then walk
    # otool -L transitively, copying non-system libs flat into Resources/lib.
    def macho_files(root):
        found = []
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                p = os.path.join(dirpath, f)
                if os.path.isfile(p) and not os.path.islink(p):
                    found.append(p)
        return found

    seeds = []
    for d in (os.path.join(res, "bin"), os.path.join(res, "libexec"), rlib):
        seeds += macho_files(d)

    # Index of every dylib in the dependency tree, by basename. Needed to
    # resolve @rpath/@loader_path references (e.g. ICU's libicudata, which
    # libicuuc references as @rpath/libicudata.77.dylib).
    search_dirs = [
        os.path.join(brew, "lib"),
        os.path.join(brew, "opt", "icu4c@77", "lib"),
    ]
    for pattern in ("Cellar/*/*/lib", "opt/*/lib"):
        search_dirs += sorted(glob.glob(os.path.join(brew, pattern)))
    search_index = {}
    for d in search_dirs:
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if f.endswith(".dylib") or ".dylib." in f or ".so" in f:
                full = os.path.join(d, f)
                if os.path.isfile(full) and os.path.exists(full):
                    search_index.setdefault(f, full)
    # any dylib already inside the bundle wins
    for f in macho_files(rlib):
        search_index.setdefault(os.path.basename(f), f)

    copied = {}   # basename -> dest path
    queue = list(seeds)
    seen_files = set()
    while queue:
        f = queue.pop()
        if f in seen_files:
            continue
        seen_files.add(f)
        for dep in otool_deps(f):
            if is_system(dep):
                continue
            if dep.startswith("@"):
                # @rpath/@loader_path/@executable_path: resolve by basename
                src = search_index.get(os.path.basename(dep))
                if src is None:
                    print(f"  ! unresolved {dep} (referenced by {f})", file=sys.stderr)
                    continue
                base = os.path.basename(dep)
                dest = copied.get(base)
                if dest is None:
                    dest = os.path.join(rlib, base)
                    shutil.copy2(src, dest)
                    copied[base] = dest
                    search_index[base] = dest
                    queue.append(dest)
                continue
            if not os.path.isfile(dep):
                print(f"  ! missing dep {dep} (referenced by {f})", file=sys.stderr)
                continue
            base = os.path.basename(dep)
            dest = copied.get(base)
            if dest is None:
                dest = os.path.join(rlib, base)
                if os.path.abspath(dep) != os.path.abspath(dest):
                    shutil.copy2(dep, dest)
                copied[base] = dest
                queue.append(dest)
            # also queue the original so its own deps get walked once
            if os.path.abspath(dep) not in seen_files:
                queue.append(dep)
        # scan any newly exposed dylibs for @rpath deps as well
        if f in copied.values() and os.path.abspath(f) not in seen_files:
            queue.append(f)
    print(f"closure: {len(copied)} dylibs copied flat into Resources/lib")

    # ---- 4. Rewrite install names to @rpath, add LC_RPATHs -------------
    rpaths = [
        "@executable_path/../lib",
        "@executable_path/../Resources/lib",
        "@loader_path",
        "@loader_path/../lib",
        "@loader_path/../../lib",
        "@loader_path/../../../lib",
    ]
    targets = macho_files(res)
    for f in targets:
        # only touch real Mach-O files
        try:
            with open(f, "rb") as fh:
                if fh.read(4) not in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
                                      b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
                    continue
        except OSError:
            continue
        for dep in otool_deps(f):
            if is_system(dep):
                continue
            base = os.path.basename(dep)
            new = f"@rpath/{base}"
            if dep != new:
                subprocess.run(["install_name_tool", "-change", dep, new, f],
                               capture_output=True)
        # own id -> @rpath/basename for libraries
        if f.endswith((".dylib", ".so")) or "/lib/" in f:
            subprocess.run(["install_name_tool", "-id", f"@rpath/{os.path.basename(f)}", f],
                           capture_output=True)
        existing = subprocess.run(["otool", "-l", f], capture_output=True, text=True)
        have = set()
        for l in existing.stdout.splitlines():
            l = l.strip()
            if l.startswith("path ") and "(offset" in l:
                have.add(l[len("path "):].split(" (offset", 1)[0].strip())
        for rp in rpaths:
            if rp not in have:
                subprocess.run(["install_name_tool", "-add_rpath", rp, f],
                               capture_output=True)
        # Drop the build machine's rpaths. Otherwise dlopen() lookups made
        # through these (e.g. g_module_open("libgdk_pixbuf-2.0.0.dylib") from
        # girepository) would resolve to a *second*, brew-hosted copy of a
        # library the bundle already carries -> split GObject type systems.
        for rp in have:
            if rp.startswith(brew):
                subprocess.run(["install_name_tool", "-delete_rpath", rp, f],
                               capture_output=True)
    print("install names rewritten to @rpath; build-machine rpaths removed")

    # ---- 5. fonts.conf (system fonts only) ------------------------------
    fonts_conf = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>/System/Library/Fonts</dir>
  <dir>/Library/Fonts</dir>
  <dir>~/.Library/Fonts</dir>
  <dir>/System/Library/AssetsV2/com_apple_MobileAsset_Font7</dir>
  <cachedir>~/.cache/fontconfig</cachedir>
  <alias><family>sans-serif</family><prefer><family>Helvetica</family><family>Arial</family></prefer></alias>
  <alias><family>serif</family><prefer><family>Times</family><family>Times New Roman</family></prefer></alias>
  <alias><family>monospace</family><prefer><family>Menlo</family><family>Monaco</family><family>Courier</family></prefer></alias>
  <alias><family>sans</family><prefer><family>Helvetica</family><family>Arial</family></prefer></alias>
</fontconfig>
"""
    with open(os.path.join(res, "etc", "fonts", "fonts.conf"), "w") as fh:
        fh.write(fonts_conf)

    # ---- 6. Compile GSettings schemas ------------------------------------
    schemas = os.path.join(res, "share", "glib-2.0", "schemas")
    os.makedirs(schemas, exist_ok=True)
    compiler = os.path.join(brew, "bin", "glib-compile-schemas")
    if os.path.isfile(compiler):
        run([compiler, schemas])

    # ---- 7. Compile + install native launcher ----------------------------
    src_dir = os.path.dirname(os.path.abspath(__file__))
    launcher = os.path.join(macos, "gnome-builder-launcher")
    run(["clang", "-O2", "-Wall", "-o", launcher,
         os.path.join(src_dir, "launcher.c")])
    os.chmod(launcher, 0o755)
    subprocess.run(["install_name_tool", "-add_rpath", "@executable_path/../Resources/lib", launcher],
                   capture_output=True)

    # ---- 8. App icon (.icns from hicolor SVG) -----------------------------
    svg = os.path.join(stage, "share", "icons", "hicolor", "scalable", "apps",
                       "org.gnome.Builder.svg")
    rsvg = shutil.which("rsvg-convert") or os.path.join(brew, "bin", "rsvg-convert")
    if os.path.isfile(svg) and os.path.isfile(rsvg):
        iconset = os.path.join(res, "AppIcon.iconset")
        os.makedirs(iconset)
        pairs = [(16, "16x16"), (32, "16x16@2x"), (32, "32x32"), (64, "32x32@2x"),
                 (128, "128x128"), (256, "128x128@2x"), (256, "256x256"),
                 (512, "256x256@2x"), (512, "512x512"), (1024, "512x512@2x")]
        for px, name in pairs:
            run([rsvg, "-w", str(px), "-h", str(px), "-o",
                 os.path.join(iconset, f"icon_{name}.png"), svg])
        run(["iconutil", "-c", "icns", iconset, "-o",
             os.path.join(res, "AppIcon.icns")])
        shutil.rmtree(iconset)

    # ---- 9. Info.plist ------------------------------------------------------
    document_types = [{
        "CFBundleTypeName": "Source Code",
        "CFBundleTypeRole": "Editor",
        "CFBundleTypeOSTypes": ["TEXT"],
        "CFBundleTypeExtensions": ["c", "h", "cpp", "cc", "cxx", "hpp", "rs",
                                   "py", "js", "ts", "json", "toml", "md",
                                   "txt", "vala", "swift", "go", "java",
                                   "css", "html", "xml", "ui", "blp"],
        "LSHandlerRank": "Alternate",
    }]
    plist = {
        "CFBundleName": "GNOME Builder",
        "CFBundleDisplayName": "GNOME Builder",
        "CFBundleExecutable": "gnome-builder-launcher",
        "CFBundleIdentifier": "org.gnome.Builder",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "48.3",
        "CFBundleVersion": "48.3",
        "CFBundleIconFile": "AppIcon",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
        "NSSupportsAutomaticGraphicsSwitching": True,
        "NSPrincipalClass": "NSApplication",
        "CFBundleDocumentTypes": document_types,
    }
    with open(os.path.join(contents, "Info.plist"), "wb") as fh:
        plistlib.dump(plist, fh)

    # ---- 10. Code-sign (ad-hoc, inside-out) ---------------------------------
    for f in macho_files(res) + [launcher]:
        try:
            with open(f, "rb") as fh:
                if fh.read(4) not in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
                                      b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
                    continue
        except OSError:
            continue
        subprocess.run(["codesign", "--force", "-s", "-", f], capture_output=True)
    run(["codesign", "--force", "--deep", "-s", "-", app])
    run(["codesign", "--verify", "--verbose", app])

    size = sum(os.path.getsize(os.path.join(dp, f))
               for dp, _d, fs in os.walk(app) for f in fs)
    print(f"\nBundle complete: {app}  ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
