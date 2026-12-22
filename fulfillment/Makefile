# How the three binaries were built. Set VMP to a directory with VMProtect's SDK (sdk/, bin/)
# and VMPROTECT_CON to its command-line compiler. Rebuilding changes every address, so the
# scripts expect the binaries that are in this directory.
CXX = g++
VMP ?= /opt/vmprotect
VMPROTECT_CON ?= $(VMP)/bin/vmprotect_con
CXXFLAGS = -O1 -fno-tree-vectorize -fno-reorder-blocks -fno-reorder-blocks-and-partition -fno-if-conversion -fno-if-conversion2 -no-pie -Wl,-z,noseparate-code -I$(VMP)/sdk
PY = ../experiment/.venv/bin/python
SHA256SUM := $(shell command -v sha256sum >/dev/null 2>&1 && echo sha256sum || echo shasum -a 256)

.PHONY: help
help:
	@echo "make replay-check     analyze checkout.raw, on any machine"
	@echo "make verify           the same, and compare with the native programs (x86-64 Linux)"
	@echo "make snapshot-check   analyze the captured image in payload/, on any machine"
	@echo "make recapture        make a second capture in recapture/ and compare the two. Without an"
	@echo "                      x86-64 Linux loader on the machine, add SYSROOT=/a/linux/root"
	@echo "make snapshot         capture again and replace the image in payload/ (x86-64 Linux)"
	@echo "make rebuild          build and protect the program again (needs VMProtect)"

.PHONY: rebuild
rebuild:
	$(CXX) $(CXXFLAGS) main.cpp -o checkout -L$(VMP)/bin -lVMProtectSDK64 -Wl,-rpath,$(VMP)/bin
	LD_LIBRARY_PATH=$(VMP)/bin $(VMPROTECT_CON) checkout checkout.protected -pf project.vmp
	LD_LIBRARY_PATH=$(VMP)/bin $(VMPROTECT_CON) checkout checkout.raw -pf raw.vmp

.PHONY: verify replay-check
verify:
	cd ../experiment && cargo build --locked
	mkdir -p results
	$(PY) cases.py
	$(PY) check.py $(CHECK)
	$(PY) slices.py
	$(PY) analyze.py
	$(PY) credit_probe.py $(PROBE)

replay-check:
	$(MAKE) verify CHECK=--no-native PROBE=--no-native

.PHONY: snapshot-tools snapshot snapshot-check
snapshot-tools:
	cd ../experiment && CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_PROFILE_RELEASE_CODEGEN_UNITS=128 cargo build --locked --release --bins

# Capture from the recorded packed build. Never implicitly rebuild or replace it.
snapshot: snapshot-tools
	grep '  checkout.protected$$' SHA256SUMS | $(SHA256SUM) -c -
	../experiment/target/release/checkout_capture < mixed.txt 2>payload/entry.log
	$(PY) payload/assemble.py
	cd payload && $(SHA256SUM) checkout.snapshot.elf entry.regs main.bin vm.bin runtime.bin data.bin heap.bin > SHA256SUMS

# The same in a directory of its own. SYSROOT reaches checkout_capture through the environment.
.PHONY: recapture
recapture: snapshot-tools
	grep '  checkout.protected$$' SHA256SUMS | $(SHA256SUM) -c -
	mkdir -p recapture
	../experiment/target/release/checkout_capture recapture < mixed.txt
	$(PY) payload/assemble.py recapture
	$(PY) payload/recapture.py recapture

# This stage runs from the saved image, with no executable dependency on either checkout build.
snapshot-check: snapshot-tools
	cd payload && $(SHA256SUM) -c SHA256SUMS
	cd payload && ../$(PY) ../cases.py && ../$(PY) measure.py
	../experiment/target/release/checkout_replay
	cd payload && mkdir -p results && ../$(PY) ../slices.py && ../$(PY) ../analyze.py && ../$(PY) ../credit_probe.py --no-native
