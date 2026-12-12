// LD_PRELOAD shim: the FAIL_NTH-th fsync/fdatasync on a file named wal.log
// fails with EIO (and only that one). Used by tests/walio/appendfail.sh.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>

static int count;

static int hit(int fd) {
    char link[64], path[4096];
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, path, sizeof path - 1);
    if (n < 0) return 0;
    path[n] = 0;
    size_t l = strlen(path);
    if (l < 7 || strcmp(path + l - 7, "wal.log") != 0) return 0;
    const char *e = getenv("FAIL_NTH");
    return e && ++count == atoi(e);
}

int fsync(int fd) {
    static int (*real)(int);
    if (!real) real = dlsym(RTLD_NEXT, "fsync");
    if (hit(fd)) { errno = EIO; return -1; }
    return real(fd);
}

int fdatasync(int fd) {
    static int (*real)(int);
    if (!real) real = dlsym(RTLD_NEXT, "fdatasync");
    if (hit(fd)) { errno = EIO; return -1; }
    return real(fd);
}
