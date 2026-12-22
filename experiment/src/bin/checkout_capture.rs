//! Capture our checkout fixture at entry to calculate's Ultra marker.
//! No startup trace or instruction ceiling. Scheduler turns only poll for restoration.
//!
//! usage: checkout_capture [DIRECTORY] < mixed.txt        the default directory is payload
//!
//! The program needs an x86-64 Linux loader, a C library and libstdc++. Where the host has
//! none, SYSROOT names a directory that does, such as the root of an unpacked Ubuntu image.
use rax::user::{
    debug::UserDebugTarget,
    linux::{LinuxConfig, LinuxProcess, loader::ImageFile, sched::RunStatus},
};
use std::{fs, sync::atomic::AtomicBool, time::Instant};
const ENTRY: u64 = 0x400957;
const JUMP: [u8; 5] = [0xe9, 0x34, 0xcb, 0x28, 0];
fn main() {
    let start = Instant::now();
    let path = "./checkout.protected";
    let mut config = LinuxConfig::new(path, vec![path.as_bytes().to_vec()], vec![]);
    config.strace = std::env::var_os("CAPTURE_LOG").is_some();
    config.sysroot = std::env::var_os("SYSROOT").map(Into::into);
    let out = std::env::args().nth(1).unwrap_or("payload".into());
    let mut p = LinuxProcess::spawn(config, ImageFile::new(fs::read(path).unwrap(), path)).unwrap();
    let cancel = AtomicBool::new(false);
    let mut last = Instant::now();
    let tid = p.thread_ids()[0];
    loop {
        let pc = p.thread_pc(tid).unwrap();
        let mut marker = [0; 5];
        p.space().read_raw(ENTRY, &mut marker).unwrap();
        if last.elapsed().as_secs() >= 10 {
            let regs = p.read_registers(tid).unwrap();
            eprintln!(
                "elapsed {:?} pc {pc:x} rax {:x} marker {marker:x?}",
                start.elapsed(),
                u64::from_le_bytes(regs[0..8].try_into().unwrap())
            );
            last = Instant::now();
        }
        if marker == JUMP && !(0x800000..0xa6b000).contains(&pc) {
            eprintln!("restored {marker:x?} at {pc:x} after {:?}", start.elapsed());
            if pc != ENTRY {
                p.state.config.threading_mode = rax::user::sched::UserThreadingMode::Deterministic;
                let status = p.continue_until(&[ENTRY].into(), &cancel);
                assert_eq!(
                    p.thread_pc(tid),
                    Some(ENTRY),
                    "did not reach checkout marker: {status:?}"
                );
            }
            fs::create_dir_all(&out).unwrap();
            for (base, len, name) in [
                (0x400000, 0x3000, "main.bin"),
                (0x600000, 0x14f000, "vm.bin"),
                (0x800000, 0x26b000, "runtime.bin"),
                (0xc6a000, 0x1000, "data.bin"),
                (0xc6b000, 0x33000, "heap.bin"),
            ] {
                let mut bytes = vec![0; len];
                p.space().read_raw(base, &mut bytes).unwrap();
                fs::write(format!("{out}/{name}"), bytes).unwrap();
            }
            fs::write(format!("{out}/entry.regs"), p.read_registers(tid).unwrap()).unwrap();
            eprintln!("snapshot at {ENTRY:#x} after {:?}", start.elapsed());
            return;
        }
        if let RunStatus::Complete(status) = p.run_slice(1, &cancel) {
            panic!("{status:?} at {pc:x}")
        }
    }
}
