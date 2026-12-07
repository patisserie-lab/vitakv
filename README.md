# vitakv

A small key-value database with snapshots and transactions, written in
[vita](https://github.com/phosphorus-lab/vita). Its main purpose is to stress-test
the language (shared values, copy-on-write, `Result`/enums, checked arithmetic,
file I/O, interpreter vs native).

- Vita version pinned in [`VITA_REF`](VITA_REF).
- Language oddities found while building this go in [`VITA_NOTES.md`](VITA_NOTES.md).

Status: scaffold. Docs to be expanded by Madeleine.
