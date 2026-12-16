// XCE public preview. Resolve relative to the executable, never to caller cwd or PATH.
#include <stdint.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <limits.h>
#include <sys/stat.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#else
// Portable launch contract test, never used in Apple bundles.
static int _NSGetExecutablePath(char *dest, uint32_t *size){
  ssize_t n = readlink("/proc/self/exe", dest, *size);
  if (n<0 || n>=*size) return -1;
  dest[n]=0;
  return 0;
}
#endif

static int join(char *dest, const char *prefix, const char *suffix) {
  int n = snprintf(dest, PATH_MAX, "%s/Resources/%s", prefix, suffix);
  return n < 0 || n >= PATH_MAX;
}

int main(void) {
  char exe[PATH_MAX], dir[PATH_MAX], py[PATH_MAX], start[PATH_MAX], app[PATH_MAX];
  uint32_t len=sizeof(exe);
  if (_NSGetExecutablePath(exe, &len) || !realpath(exe,dir)) return 70;
  const char tail[]="/MacOS/XCE";
  size_t size=strlen(dir);
  if (size<=strlen(tail) || strcmp(dir+size-strlen(tail),tail)) return 71;
  dir[size-strlen(tail)]=0;
  if (join(py,dir,"runtime/bin/python3.12") || join(start,dir,"app/start.py") || join(app,dir,"app")) return 72;
  if (access(py,X_OK) || access(start,R_OK) || chdir(app)) return 73;
  umask(0077);
  if (unsetenv("__PYVENV_LAUNCHER__") || unsetenv("PYTHONEXECUTABLE") ||
      unsetenv("BROWSER") || unsetenv("PYTHONPATH") || unsetenv("PYTHONHOME")) return 74;
  char *args[]={py, "-I", "-B", "-X", "utf8", start, "launcher", NULL};
  execv(py,args);
  return 75;
}
