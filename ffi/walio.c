// Durable append for vitakv's WAL. Input: "<path>\t<bytes>". Output: "ok" or "err <reason>".
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>
#include <stdio.h>
static char out[256];
static const char *res(const char *s, size_t *n){ *n=strlen(s); return s; }
const char *vita_text_wal_append(const char *d, size_t len, size_t *n){
  const char *tab=memchr(d,'\t',len); if(!tab) return res("err bad input",n);
  char path[4096]; size_t pl=tab-d; if(pl==0||pl>=sizeof path) return res("err bad path",n);
  memcpy(path,d,pl); path[pl]=0;
  int fd=open(path,O_WRONLY|O_CREAT|O_APPEND|O_CLOEXEC,0644);
  if(fd<0){ snprintf(out,sizeof out,"err %s",strerror(errno)); return res(out,n); }
  const char *p=tab+1; size_t left=len-pl-1;
  while(left){ ssize_t w=write(fd,p,left); if(w<0){ if(errno==EINTR) continue; snprintf(out,sizeof out,"err %s",strerror(errno)); close(fd); return res(out,n);} p+=w; left-=w; }
  if(fsync(fd)!=0){ snprintf(out,sizeof out,"err fsync %s",strerror(errno)); close(fd); return res(out,n); }
  close(fd); return res("ok",n);
}
