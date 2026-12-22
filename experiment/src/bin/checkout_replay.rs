//! Independent check with RAX Linux guest page permissions and captured registers.
use rax::user::{
    cpu::x86_64::X86Exit,
    debug::UserDebugTarget,
    linux::{LinuxConfig, LinuxProcess, arch::GuestCpu, loader::ImageFile},
};
use std::{
    fs,
    io::{BufReader, Read},
};
fn main() {
    let path = "payload/checkout.snapshot.elf";
    let mut p = LinuxProcess::spawn(
        LinuxConfig::new(path, vec![path.as_bytes().to_vec()], vec![]),
        ImageFile::new(fs::read(path).unwrap(), path),
    )
    .unwrap();
    let tid = p.thread_ids()[0];
    let regs = fs::read("payload/entry.regs").unwrap();
    assert!(p.write_registers(tid, &regs));
    let GuestCpu::X86_64(cpu) = &mut p.threads[0].cpu else {
        panic!()
    };
    let mut reference = BufReader::new(fs::File::open("payload/mixed.trace").unwrap());
    for i in 0u64.. {
        let pc = cpu.vcpu().user_regs().rip;
        let mut row = [0; 159];
        reference.read_exact(&mut row).unwrap();
        assert_eq!(
            pc,
            u64::from_le_bytes(row[..8].try_into().unwrap()),
            "different PC at {i}"
        );
        if pc == 0x400ada {
            let mut output = [0; 56];
            cpu.space().read_raw(0x402280, &mut output).unwrap();
            assert_eq!(
                output.as_slice(),
                fs::read("payload/orders/mixed.out").unwrap()
            );
            assert_eq!(reference.read(&mut row).unwrap(), 0);
            println!("{i} steps. All PCs and seven outputs match.");
            return;
        }
        if pc == 0x400840 {
            cpu.space().write_raw(pc, &[0xc3]).unwrap();
        }
        match cpu.step() {
            X86Exit::Yield => (),
            other => panic!("step {i} at {pc:x}: {other:?}"),
        }
    }
}
