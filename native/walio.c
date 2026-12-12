// Optional durable file writes for vitakv (VITA_NOTES VN-024: vita's `file`
// planet has no append and no fsync). Used only with --wal-backend=walio.
//
// Both callbacks take "<path>\t<bytes>" and return "ok", "ok nosync <reason>"
// or "err <reason>", so a failure never terminates the program (unlike
// file::write, VN-015).
//
// "err" means the file was NOT changed. Once rename() has succeeded the new
// file is visible, so a later failure to sync the directory is reported as
// "ok nosync <reason>": written, but not known to survive power loss. The
// caller must treat it as success (advance its sequence number), or a
// restart would replay a record the client was told failed.
//
//   wal_write:  write <path>.walio-tmp, fsync it, rename over <path>, fsync
//               the parent directory. Same all-or-nothing visibility as
//               file::try_write, plus durability across power loss.
//   wal_append: O_APPEND write + fsync + close, one call per record. Used for
//               the single-file log (wal.log); wal_write creates/replaces it.
//
// Build: cc -O2 -shared -fPIC native/walio.c -o libwalio.so
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static char reply[512];

static const char *done(const char *s, size_t *n) { *n = strlen(s); return s; }
static const char *fail(const char *what, size_t *n) {
    snprintf(reply, sizeof reply, "err %s %s", what, strerror(errno));
    return done(reply, n);
}
static const char *nosync(const char *what, size_t *n) {
    snprintf(reply, sizeof reply, "ok nosync %s %s", what, strerror(errno));
    return done(reply, n);
}
static int split(const char *d, size_t len, char *path, size_t cap, const char **body, size_t *blen) {
    const char *tab = memchr(d, '\t', len);
    if (!tab) return -1;
    size_t pl = (size_t)(tab - d);
    if (pl == 0 || pl >= cap || memchr(d, 0, pl)) return -1;
    memcpy(path, d, pl); path[pl] = 0;
    *body = tab + 1; *blen = len - pl - 1;
    return 0;
}
static int write_all(int fd, const char *p, size_t left) {
    while (left) {
        ssize_t w = write(fd, p, left);
        if (w < 0) { if (errno == EINTR) continue; return -1; }
        if (w == 0) { errno = EIO; return -1; }
        p += w; left -= (size_t)w;
    }
    return 0;
}

const char *vita_text_wal_write(const char *d, size_t len, size_t *n) {
    char path[4096], tmp[4200], dir[4096];
    const char *body; size_t blen;
    if (split(d, len, path, sizeof path, &body, &blen)) return done("err bad input", n);
    snprintf(tmp, sizeof tmp, "%s.walio-tmp", path);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return fail("open", n);
    if (write_all(fd, body, blen) || fsync(fd)) { int e = errno; close(fd); unlink(tmp); errno = e; return fail("write", n); }
    if (close(fd)) { unlink(tmp); return fail("close", n); }
    if (rename(tmp, path)) { int e = errno; unlink(tmp); errno = e; return fail("rename", n); }
    const char *slash = strrchr(path, '/');
    if (!slash) strcpy(dir, ".");
    else if (slash == path) strcpy(dir, "/");
    else { memcpy(dir, path, (size_t)(slash - path)); dir[slash - path] = 0; }
    int dfd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    // From here on the file is visible: never report "err".
    if (dfd < 0) return nosync("open dir", n);
    if (fsync(dfd)) { int e = errno; close(dfd); errno = e; return nosync("fsync dir", n); }
    close(dfd);
    return done("ok", n);
}

const char *vita_text_wal_append(const char *d, size_t len, size_t *n) {
    char path[4096]; const char *body; size_t blen;
    if (split(d, len, path, sizeof path, &body, &blen)) return done("err bad input", n);
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (fd < 0) return fail("open", n);
    if (write_all(fd, body, blen) || fsync(fd)) { int e = errno; close(fd); errno = e; return fail("write", n); }
    close(fd);
    return done("ok", n);
}
