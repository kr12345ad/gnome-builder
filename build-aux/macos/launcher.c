/*
 * launcher.c — native macOS launcher for the GNOME Builder .app bundle.
 *
 * This tiny Mach-O is the bundle's CFBundleExecutable. It resolves the
 * bundle layout relative to its own location (so the .app can be moved
 * freely), sets the environment GTK/GLib need on macOS, then execs the
 * real gnome-builder binary from Contents/Resources/bin.
 *
 * A shell script cannot be used here: it breaks codesigning and Finder
 * launches provide no PATH/locale environment.
 */
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <limits.h>
#include <libgen.h>
#include <sys/stat.h>
#include <sys/types.h>

static void
setenv_default (const char *name, const char *value)
{
  if (getenv (name) == NULL && value != NULL && value[0] != '\0')
    setenv (name, value, 0);
}

static void
prepend_path (const char *name, const char *entry)
{
  const char *old = getenv (name);
  char *joined;

  if (entry == NULL || entry[0] == '\0')
    return;
  if (old == NULL || old[0] == '\0')
    {
      setenv (name, entry, 1);
      return;
    }
  if (strstr (old, entry) != NULL)
    return;
  joined = NULL;
  if (asprintf (&joined, "%s:%s", entry, old) < 0)
    return;
  setenv (name, joined, 1);
  free (joined);
}

int
main (int argc, char **argv)
{
  char exe_path[PATH_MAX];
  char resolved[PATH_MAX];
  char *resources = NULL;
  char buf[PATH_MAX];
  char *bin_dir = NULL;
  char *real_bin = NULL;
  uint32_t size = sizeof (exe_path);

  if (_NSGetExecutablePath (exe_path, &size) != 0 ||
      realpath (exe_path, resolved) == NULL)
    {
      fprintf (stderr, "gnome-builder-launcher: cannot locate executable\n");
      return 1;
    }

  /* exe is <bundle>/Contents/MacOS/gnome-builder-launcher */
  {
    char *tmp = strdup (resolved);
    char *macos_dir = dirname (tmp);          /* .../Contents/MacOS */
    char *contents_dir = dirname (macos_dir); /* .../Contents */
    if (asprintf (&resources, "%s/Resources", contents_dir) < 0)
      return 1;
    free (tmp);
  }

  /* --- GTK / GLib environment (bundle-relative) --- */
  setenv_default ("GDK_BACKEND", "macos");

  snprintf (buf, sizeof buf, "%s/share", resources);
  setenv_default ("XDG_DATA_DIRS", buf);
  prepend_path ("XDG_DATA_DIRS", buf);
  snprintf (buf, sizeof buf, "%s/share/gnome-builder", resources);
  prepend_path ("XDG_DATA_DIRS", buf);

  snprintf (buf, sizeof buf, "%s/share/glib-2.0/schemas", resources);
  setenv_default ("GSETTINGS_SCHEMA_DIR", buf);
  /* No dconf on macOS: use the keyfile backend so preferences persist. */
  setenv_default ("GSETTINGS_BACKEND", "keyfile");

  snprintf (buf, sizeof buf, "%s/lib/gnome-builder/girepository-1.0", resources);
  setenv_default ("GI_TYPELIB_PATH", buf);
  prepend_path ("GI_TYPELIB_PATH", buf);
  snprintf (buf, sizeof buf, "%s/lib/girepository-1.0", resources);
  prepend_path ("GI_TYPELIB_PATH", buf);
  setenv ("GNOME_BUILDER_TYPELIB_DIR", "", 1);
  snprintf (buf, sizeof buf, "%s/lib/gnome-builder/girepository-1.0", resources);
  setenv ("GNOME_BUILDER_TYPELIB_DIR", buf, 1);

  snprintf (buf, sizeof buf, "%s/libexec", resources);
  setenv ("GNOME_BUILDER_LIBEXEC_DIR", buf, 1);

  snprintf (buf, sizeof buf, "%s/share/gnome-builder/icons", resources);
  setenv ("GNOME_BUILDER_ICONDIR", buf, 1);

  setenv_default ("GTK_DATA_PREFIX", resources);
  setenv_default ("GTK_EXE_PREFIX", resources);
  setenv_default ("GTK_PATH", resources);

  /* gdk-pixbuf reads a loaders.cache with absolute paths. The bundle ships
   * a template with @@RES@@ as the bundle root; materialize it for the
   * current location into a per-user cache and point gdk-pixbuf there.
   * (GDK_PIXBUF_MODULEDIR only affects the query tool, not the library.) */
  {
    char *tpl = NULL;
    char *out = NULL;
    if (asprintf (&tpl, "%s/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache.template",
                  resources) >= 0)
      {
        FILE *in = fopen (tpl, "rb");
        if (in != NULL)
          {
            fseek (in, 0, SEEK_END);
            long n = ftell (in);
            fseek (in, 0, SEEK_SET);
            char *buf = malloc ((size_t)n + 1);
            if (buf != NULL && fread (buf, 1, (size_t)n, in) == (size_t)n)
              {
                buf[n] = '\0';
                const char *home = getenv ("HOME");
                char *cachefile = NULL;
                if (home != NULL &&
                    asprintf (&cachefile, "%s/Library/Caches/org.gnome.Builder",
                              home) >= 0)
                  {
                    char *dir = strdup (cachefile);
                    char *p;
                    for (p = dir + 1; *p; p++)
                      if (*p == '/' && p[1] != '\0')
                        {
                          *p = '\0';
                          mkdir (dir, 0700);
                          *p = '/';
                        }
                    mkdir (dir, 0700);
                    free (dir);

                    size_t tl = strlen (buf), rl = strlen (resources);
                    size_t cap = tl + (rl * 8) + 1;
                    char *exp = malloc (cap);
                    const char *tok = "@@RES@@";
                    size_t toklen = strlen (tok);
                    const char *s = buf;
                    char *d = exp;
                    const char *hit;
                    while ((hit = strstr (s, tok)) != NULL)
                      {
                        size_t pre = (size_t)(hit - s);
                        memcpy (d, s, pre);
                        d += pre;
                        memcpy (d, resources, rl);
                        d += rl;
                        s = hit + toklen;
                      }
                    strcpy (d, s);

                    if (asprintf (&out, "%s/loaders.cache", cachefile) >= 0)
                      {
                        FILE *of = fopen (out, "wb");
                        if (of != NULL)
                          {
                            fputs (exp, of);
                            fclose (of);
                            setenv ("GDK_PIXBUF_MODULE_FILE", out, 1);
                          }
                        free (out);
                      }
                    free (exp);
                    free (cachefile);
                  }
              }
            free (buf);
            fclose (in);
          }
        free (tpl);
      }
  }

  snprintf (buf, sizeof buf, "%s/lib/gio/modules", resources);
  setenv_default ("GIO_MODULE_DIR", buf);

  /* Fontconfig: bundle fonts.conf points at system font dirs */
  snprintf (buf, sizeof buf, "%s/etc/fonts/fonts.conf", resources);
  setenv_default ("FONTCONFIG_FILE", buf);
  snprintf (buf, sizeof buf, "%s/etc/fonts", resources);
  setenv_default ("FONTCONFIG_PATH", buf);

  /* PATH for Builder's host runtime: bundled helpers first, then the
   * usual tool locations (so git/meson/ninja/clangd/rust-analyzer/... 
   * installed on the machine are found by the editor's features). */
  {
    const char *home = getenv ("HOME");
    char *path = NULL;
    if (home != NULL)
      {
        if (asprintf (&path,
                      "%s/bin:%s/libexec:%s/homebrew-old/bin:%s/homebrew/bin:"
                      "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:%s/.cargo/bin:%s/bin",
                      resources, resources, home, home, home, home) >= 0)
          {
            prepend_path ("PATH", path);
            free (path);
          }
      }
  }

  if (getenv ("LANG") == NULL && getenv ("LC_ALL") == NULL)
    setenv ("LANG", "en_US.UTF-8", 0);

  /* --- exec the real binary --- */
  if (asprintf (&bin_dir, "%s/bin", resources) < 0)
    return 1;
  if (asprintf (&real_bin, "%s/gnome-builder", bin_dir) < 0)
    return 1;

  execv (real_bin, argv);
  perror ("gnome-builder-launcher: exec failed");
  fprintf (stderr, "  tried: %s\n", real_bin);
  return 127;
}
