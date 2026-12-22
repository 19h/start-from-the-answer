use rax::isa::x86_64::X86_64Vcpu;
use rax::vm::vcpu::{Registers, SystemRegisters, VCpu};
use std::{
    fs,
    io::{BufWriter, Write},
    sync::Arc,
};
use vm_memory::{Bytes, GuestAddress, GuestMemoryMmap};

use clap::Parser;
use goblin::elf::{Elf, header, program_header::PT_LOAD};

fn number(s: &str) -> Result<u64, std::num::ParseIntError> {
    match s.strip_prefix("0x") {
        Some(hex) => u64::from_str_radix(hex, 16),
        None => s.parse(),
    }
}

#[derive(Parser)]
#[command(about = "Single-step a fixed-address x86-64 ELF region with RAX")]
struct Args {
    elf: String,
    /// Initialize guest memory from address:file, in command-line order.
    #[arg(long)]
    load: Vec<String>,
    /// Save an output range as address:byte-count:file at the stop PC.
    #[arg(long)]
    dump: Vec<String>,
    #[arg(long,value_parser=number)]
    start: u64,
    #[arg(long,value_parser=number)]
    stop: u64,
    /// Initial register, e.g. rdi=42. Repeatable.
    #[arg(long)]
    reg: Vec<String>,
    /// Replace an external marker with RET. Repeatable.
    #[arg(long,value_parser=number)]
    stub: Vec<u64>,
    #[arg(long)]
    trace: Option<String>,
    /// Full register or little-endian guest address:byte-count (1..8).
    #[arg(long, default_value = "rax")]
    result: String,
    /// Increment a register before a zero-based step, e.g. 17:rax.
    #[arg(long)]
    bump: Option<String>,
    /// Record registers and memory whenever execution reaches an address:
    /// pc:spec,spec,... A spec is base/byte-count, the base a register or a
    /// number, read when the address is reached. A spec starting with '@' is
    /// read when the call entered at pc returns, and a bare '@' asks for the
    /// return record alone. Repeatable; records go to the --probes file.
    #[arg(long)]
    probe: Vec<String>,
    #[arg(long)]
    probes: Option<String>,
    /// Optional instruction ceiling. By default run until stop PC or guest failure.
    #[arg(long)]
    limit: Option<usize>,
}

fn register<'a>(r: &'a mut Registers, name: &str) -> &'a mut u64 {
    match name {
        "rax" => &mut r.rax,
        "rcx" => &mut r.rcx,
        "rdx" => &mut r.rdx,
        "rbx" => &mut r.rbx,
        "rsp" => &mut r.rsp,
        "rbp" => &mut r.rbp,
        "rsi" => &mut r.rsi,
        "rdi" => &mut r.rdi,
        "r8" => &mut r.r8,
        "r9" => &mut r.r9,
        "r10" => &mut r.r10,
        "r11" => &mut r.r11,
        "r12" => &mut r.r12,
        "r13" => &mut r.r13,
        "r14" => &mut r.r14,
        "r15" => &mut r.r15,
        "rflags" => &mut r.rflags,

        _ => panic!("unknown register: {name}"),
    }
}
/// Where a probe reads memory: a register's value or a fixed address, and a byte count.
enum Base {
    Reg(String),
    Abs(u64),
}
struct Probe {
    pc: u64,
    now: Vec<(Base, usize)>,
    at_return: Vec<(Base, usize)>,
    wants_return: bool,
}
fn parse_probe(text: &str) -> Probe {
    let (pc, specs) = text.split_once(':').expect("use --probe pc:spec,spec");
    let mut probe = Probe {
        pc: number(pc).unwrap(),
        now: Vec::new(),
        at_return: Vec::new(),
        wants_return: false,
    };
    for spec in specs.split(',').filter(|s| !s.is_empty()) {
        let (deferred, spec) = match spec.strip_prefix('@') {
            Some(rest) => (true, rest),
            None => (false, spec),
        };
        probe.wants_return |= deferred;
        if spec.is_empty() {
            continue;
        }
        let (base, len) = spec.split_once('/').expect("use base/byte-count");
        let base = match number(base) {
            Ok(addr) => Base::Abs(addr),
            Err(_) => Base::Reg(base.to_string()),
        };
        let item = (base, number(len).unwrap() as usize);
        if deferred {
            probe.at_return.push(item);
        } else {
            probe.now.push(item);
        }
    }
    probe
}
/// One probe record: kind (1 reached, 2 returned), probe index, step, 18 registers in trace order, payload.
fn probe_record(
    out: &mut impl Write,
    kind: u32,
    index: u32,
    step: usize,
    r: &Registers,
    memory: &GuestMemoryMmap<()>,
    ranges: &[(u64, usize)],
) {
    out.write_all(&kind.to_le_bytes()).unwrap();
    out.write_all(&index.to_le_bytes()).unwrap();
    out.write_all(&(step as u64).to_le_bytes()).unwrap();
    for v in [
        r.rip, r.rax, r.rcx, r.rdx, r.rbx, r.rsp, r.rbp, r.rsi, r.rdi, r.r8, r.r9, r.r10, r.r11,
        r.r12, r.r13, r.r14, r.r15, r.rflags,
    ] {
        out.write_all(&v.to_le_bytes()).unwrap();
    }
    for &(addr, len) in ranges {
        let mut buf = vec![0; len];
        memory.read_slice(&mut buf, GuestAddress(addr)).unwrap();
        out.write_all(&buf).unwrap();
    }
}
fn main() {
    let args = Args::parse();
    const SIZE: usize = 0x140600000;
    let memory = Arc::new(GuestMemoryMmap::<()>::from_ranges(&[(GuestAddress(0), SIZE)]).unwrap());
    let bytes = fs::read(&args.elf).unwrap();
    let elf = Elf::parse(&bytes).unwrap();
    assert!(
        elf.is_64
            && elf.little_endian
            && elf.header.e_machine == header::EM_X86_64
            && elf.header.e_type == header::ET_EXEC,
        "expected x86-64 ET_EXEC"
    );
    for ph in elf.program_headers.iter().filter(|ph| ph.p_type == PT_LOAD) {
        assert!(
            ph.p_filesz <= ph.p_memsz
                && ph
                    .p_vaddr
                    .checked_add(ph.p_memsz)
                    .is_some_and(|end| end <= SIZE as u64),
            "segment outside flat guest memory"
        );
        let end = ph.p_offset.checked_add(ph.p_filesz).unwrap();
        memory
            .write_slice(
                &bytes[ph.p_offset as usize..end as usize],
                GuestAddress(ph.p_vaddr),
            )
            .unwrap();
    }
    for spec in args.load {
        let (addr, path) = spec.split_once(':').expect("use --load address:file");
        memory
            .write_slice(
                &fs::read(path).unwrap(),
                GuestAddress(number(addr).unwrap()),
            )
            .unwrap();
    }
    for addr in args.stub {
        memory.write_slice(&[0xc3], GuestAddress(addr)).unwrap();
    }
    let mut regs = Registers {
        rip: args.start,
        rsp: 0xf00000,
        rflags: 2,
        ..Default::default()
    };
    for pair in args.reg {
        let (key, value) = pair.split_once('=').expect("use --reg name=value");
        *register(&mut regs, key) = number(value).unwrap();
    }
    let mut sregs = SystemRegisters::default();
    // Set up 64-bit long mode without paging
    sregs.cr0 = 0x21; // Just PE | NE (no paging)
    sregs.cr4 = 0x20; // PAE
    sregs.efer = 0x500; // LMA | LME (long mode active)

    // Set up code segment for 64-bit mode
    sregs.cs.base = 0;
    sregs.cs.limit = 0xFFFFFFFF;
    sregs.cs.selector = 0x8;
    sregs.cs.type_ = 0xB; // Execute/Read, accessed
    sregs.cs.present = true;
    sregs.cs.dpl = 0;
    sregs.cs.db = false;
    sregs.cs.s = true;
    sregs.cs.l = true; // 64-bit code segment
    sregs.cs.g = true;

    // Data segments
    sregs.ds.base = 0;
    sregs.ds.limit = 0xFFFFFFFF;
    sregs.ds.selector = 0x10;
    sregs.ds.type_ = 0x3; // Read/Write, accessed
    sregs.ds.present = true;
    sregs.ds.dpl = 0;
    sregs.ds.db = true;
    sregs.ds.s = true;
    sregs.ds.g = true;

    sregs.es = sregs.ds.clone();
    sregs.fs = sregs.ds.clone();
    sregs.gs = sregs.ds.clone();
    sregs.ss = sregs.ds.clone();

    // Create vCPU and set initial state
    let mut vcpu = X86_64Vcpu::new(0, memory.clone());
    vcpu.set_regs(&regs).expect("Failed to set registers");
    vcpu.set_sregs(&sregs)
        .expect("Failed to set system registers");
    let bump = args.bump.as_deref().map(|b| {
        let (step, key) = b.split_once(':').expect("use --bump step:register");
        (step.parse::<usize>().unwrap(), key)
    });
    let mut out = args
        .trace
        .map(|path| BufWriter::new(fs::File::create(path).unwrap()));
    let probes: Vec<Probe> = args.probe.iter().map(|p| parse_probe(p)).collect();
    let by_pc: std::collections::HashMap<u64, u32> = probes
        .iter()
        .enumerate()
        .map(|(n, p)| (p.pc, n as u32))
        .collect();
    let mut probe_out = args
        .probes
        .map(|path| BufWriter::new(fs::File::create(path).unwrap()));
    assert!(
        probes.is_empty() || probe_out.is_some(),
        "--probe needs --probes file"
    );
    // calls entered at a probe and not yet returned: (return address, rsp after return, probe, ranges)
    let mut pending: Vec<(u64, u64, u32, Vec<(u64, usize)>)> = Vec::new();
    let mut applied = false;
    for i in 0usize.. {
        let mut r = vcpu.get_regs().unwrap();
        if let Some(out) = &mut probe_out {
            if let Some(top) = pending.last()
                && top.0 == r.rip
                && top.1 == r.rsp
            {
                let (_, _, index, ranges) = pending.pop().unwrap();
                probe_record(out, 2, index, i, &r, &memory, &ranges);
            }
            if let Some(&index) = by_pc.get(&r.rip) {
                let probe = &probes[index as usize];
                let resolve = |items: &Vec<(Base, usize)>, r: &mut Registers| -> Vec<(u64, usize)> {
                    items
                        .iter()
                        .map(|(base, len)| match base {
                            Base::Abs(addr) => (*addr, *len),
                            Base::Reg(name) => (*register(r, name), *len),
                        })
                        .collect()
                };
                let now = resolve(&probe.now, &mut r);
                probe_record(out, 1, index, i, &r, &memory, &now);
                if probe.wants_return {
                    let mut ret = [0; 8];
                    memory.read_slice(&mut ret, GuestAddress(r.rsp)).unwrap();
                    let later = resolve(&probe.at_return, &mut r);
                    pending.push((u64::from_le_bytes(ret), r.rsp + 8, index, later));
                }
            }
        }
        if let Some((step, key)) = bump
            && i == step
            && r.rip != args.stop
        {
            let v = register(&mut r, key);
            *v = v.wrapping_add(1);
            vcpu.set_regs(&r).unwrap();
            applied = true;
        }
        if let Some(out) = &mut out {
            for v in [
                r.rip, r.rax, r.rcx, r.rdx, r.rbx, r.rsp, r.rbp, r.rsi, r.rdi, r.r8, r.r9, r.r10,
                r.r11, r.r12, r.r13, r.r14, r.r15, r.rflags,
            ] {
                out.write_all(&v.to_le_bytes()).unwrap();
            }
            let mut bytes = [0; 15];
            memory.read_slice(&mut bytes, GuestAddress(r.rip)).unwrap();
            out.write_all(&bytes).unwrap();
        }
        if r.rip == args.stop {
            assert_eq!(applied, bump.is_some(), "intervention step never reached");
            if let Some(out) = &mut out {
                out.flush().unwrap();
            }
            if let Some(out) = &mut probe_out {
                out.flush().unwrap();
            }
            for spec in &args.dump {
                let mut fields = spec.splitn(3, ':');
                let base = number(fields.next().unwrap()).unwrap();
                let len = number(fields.next().unwrap()).unwrap();
                assert!(len <= SIZE as u64);
                let mut buf = vec![0; len as usize];
                memory.read_slice(&mut buf, GuestAddress(base)).unwrap();
                fs::write(
                    fields.next().expect("use --dump address:byte-count:file"),
                    buf,
                )
                .unwrap();
            }
            let value = if let Some((base, width)) = args.result.split_once(':') {
                let width = width.parse::<usize>().unwrap();
                assert!((1..=8).contains(&width));
                let mut buf = [0; 8];
                memory
                    .read_slice(&mut buf[..width], GuestAddress(number(base).unwrap()))
                    .unwrap();
                u64::from_le_bytes(buf)
            } else {
                *register(&mut r, &args.result)
            };
            println!("{i} steps result={value}");
            return;
        }
        if Some(i) == args.limit {
            break;
        }
        match vcpu.step() {
            Ok(None) => (),
            exit => panic!("{i} {:x}: {exit:?}", r.rip),
        }
    }
    panic!("step limit")
}
