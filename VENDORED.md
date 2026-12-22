# Third-party source in this repository

Two directories are copies of other repositories. They are here so that the harness builds from this repository alone, with exactly the code that produced the results. Apart from the omissions listed below, nothing in them was changed. Each keeps its own license.

| Directory | Upstream | Commit | License |
|---|---|---|---|
| [rax/](rax/) | <https://github.com/HexRaysSA/rax> | `2fb910cee326b180f34e2a981c46cd85bb6a9bd9` | [MIT](rax/LICENSE) for RAX's own code. Parts come from elsewhere under other terms (BSD-3-Clause, GPL-2.0-or-later, Unicode): see [the notices](rax/THIRD_PARTY_NOTICES.md), and the comments in several files under `src/isa/` and `src/devices/` that name QEMU as their source |
| [linux-loader/](linux-loader/) | <https://github.com/19h/linux-loader>, a fork of [rust-vmm/linux-loader](https://github.com/rust-vmm/linux-loader) 0.13.2 | `f745b555942c4e840a784bca61e6f3976d101960` | [Apache-2.0](linux-loader/LICENSE-APACHE) and [BSD-3-Clause](linux-loader/LICENSE-BSD-3-Clause) |

## rax

RAX's repository is more than 3 GB, most of it tests, reference documents and guest images. This copy has what the library needs: `src/`, `vendor/vm-memory/`, the manifest, the lock file and the license texts, among them the [Unicode license](rax/docs/specifications/windows/crt-startup/unicode/LICENSE) for one code page table in `src/user/windows/`. Two Markdown files inside `src/` were left out, because they link to documents that are not here.

The manifest still names the tests and the C interface of the full repository. Cargo ignores them when RAX is a dependency, as it is here. To work on RAX itself, clone the original.

`vendor/vm-memory/` is RAX's own patched copy of vm-memory 0.17.1. [RAX-PATCHES.md](rax/vendor/vm-memory/RAX-PATCHES.md) describes the patches.

## linux-loader

RAX depends on this fork, which switches off one default feature of a dependency. RAX's manifest refers to it by its address on GitHub. The manifests in [experiment/](experiment/Cargo.toml) and [examples/mini/](examples/mini/Cargo.toml) point to the copy instead. It has the library source, the manifest, the change log and the licenses, but not the benchmarks and the documentation.

## Compare with upstream

```sh
git clone https://github.com/HexRaysSA/rax /tmp/rax
git -C /tmp/rax checkout 2fb910cee326b180f34e2a981c46cd85bb6a9bd9
diff -r /tmp/rax/src rax/src
diff -r /tmp/rax/vendor rax/vendor
```

The first `diff` should name the two Markdown files and nothing else. The second should print nothing.

## Everything else

The other Rust crates come from crates.io, in the versions that [experiment/Cargo.lock](experiment/Cargo.lock) names. The Python packages come from PyPI: iced-x86 1.22.0, z3-solver 5.5.0.0 and unicorn 2.1.4.
