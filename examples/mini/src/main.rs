use goblin::elf::{Elf, program_header::PT_LOAD};
use rax::isa::x86_64::X86_64Vcpu;
use rax::vm::timing::{ClockMode, TimingContext};
use rax::vm::vcpu::{Registers, SystemRegisters, VCpu};
use std::{env, error::Error, fs, io::{BufWriter, Write}, sync::Arc};
use vm_memory::{Bytes, GuestAddress, GuestMemoryMmap};

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<String> = env::args().collect();
    let (image, n) = (fs::read(&args[1])?, args[2].parse()?);

    // The address space: 256 MiB of flat guest memory, the image at its own addresses.
    let memory = Arc::new(GuestMemoryMmap::<()>::from_ranges(&[(GuestAddress(0), 0x1000_0000)])?);
    for ph in Elf::parse(&image)?.program_headers.iter().filter(|p| p.p_type == PT_LOAD) {
        let file = ph.p_offset as usize..(ph.p_offset + ph.p_filesz) as usize;
        memory.write_slice(&image[file], GuestAddress(ph.p_vaddr))?;
    }
    memory.write_slice(&[0xc3], GuestAddress(0x4006c0))?; // VMProtectEnd: just return

    // The CPU: 64-bit code, no paging, and the state the native code has at the entry.
    let mut sregs = SystemRegisters::default();
    (sregs.cr0, sregs.cr4, sregs.efer) = (0x21, 0x20, 0x500);
    (sregs.cs.selector, sregs.cs.present, sregs.cs.s, sregs.cs.l) = (8, true, true, true);
    let mut cpu = X86_64Vcpu::new(0, memory.clone());
    cpu.set_sregs(&sregs)?;
    cpu.set_regs(&Registers {
        rip: 0x400738, rsp: 0xf00000, rflags: 2,
        rax: n, rbx: n, rbp: n, rdi: 0x4008fd,
        ..Default::default()
    })?;

    // Time: RDTSC counts retired instructions, so two runs are the same run.
    let clock = Arc::new(TimingContext::with_mode(ClockMode::Retired));
    let _bound = clock.enter();

    let mut trace = BufWriter::new(fs::File::create(&args[3])?);
    for step in 0u64.. {
        let r = cpu.get_regs()?;
        for v in [r.rip, r.rax, r.rcx, r.rdx, r.rbx, r.rsp, r.rbp, r.rsi, r.rdi, r.r8, r.r9,
                  r.r10, r.r11, r.r12, r.r13, r.r14, r.r15, r.rflags] {
            trace.write_all(&v.to_le_bytes())?;
        }
        let mut code = [0; 15];
        memory.read_slice(&mut code, GuestAddress(r.rip))?;
        trace.write_all(&code)?;
        if r.rip == 0x400765 {
            println!("{step} steps, rbx = {}", r.rbx);
            break;
        }
        if let Some(exit) = cpu.step()? {
            return Err(format!("step {step} at {:#x}: {exit:?}", r.rip).into());
        }
        clock.advance_retired(1)?;
    }
    Ok(trace.flush()?)
}
