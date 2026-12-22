/* The Fibonacci tracer of the article, on Unicorn. Same region, same 159-byte record.

   usage: uc_trace ELF n empty|regs|OUT.trace
     empty  call back on every instruction and do nothing
     regs   also read all registers
     FILE   also write the trace                                                          */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unicorn/unicorn.h>

static uint64_t steps, sum;
static FILE *out;
static int read_registers;
static int ids[18] = {UC_X86_REG_RIP, UC_X86_REG_RAX, UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_RBX,
                      UC_X86_REG_RSP, UC_X86_REG_RBP, UC_X86_REG_RSI, UC_X86_REG_RDI, UC_X86_REG_R8,
                      UC_X86_REG_R9,  UC_X86_REG_R10, UC_X86_REG_R11, UC_X86_REG_R12, UC_X86_REG_R13,
                      UC_X86_REG_R14, UC_X86_REG_R15, UC_X86_REG_EFLAGS};

static void hook(uc_engine *uc, uint64_t address, uint32_t size, void *user)
{
    uint64_t v[18] = {0};
    void *p[18];
    uint8_t code[15];

    steps++;
    if (!read_registers) return;
    for (int i = 0; i < 18; i++) p[i] = &v[i];
    uc_reg_read_batch(uc, ids, p, 18);
    sum += v[1];
    if (!out) return;
    uc_mem_read(uc, address, code, sizeof code);
    fwrite(v, 8, 18, out);
    fwrite(code, 1, sizeof code, out);
}

int main(int argc, char **argv)
{
    static uint8_t image[1 << 25];
    FILE *f;
    if (argc != 4 || !(f = fopen(argv[1], "rb")) || !fread(image, 1, sizeof image, f)) return 2;
    fclose(f);

    uc_engine *uc;
    uc_open(UC_ARCH_X86, UC_MODE_64, &uc);
    uc_mem_map(uc, 0, 1 << 28, UC_PROT_ALL);
    uint64_t table = *(uint64_t *)(image + 32);
    uint16_t size = *(uint16_t *)(image + 54), count = *(uint16_t *)(image + 56);
    for (int i = 0; i < count; i++) {
        uint8_t *h = image + table + i * size;
        if (*(uint32_t *)h == 1)                                             /* PT_LOAD */
            uc_mem_write(uc, *(uint64_t *)(h + 16), image + *(uint64_t *)(h + 8), *(uint64_t *)(h + 32));
    }
    uc_mem_write(uc, 0x4006c0, "\xc3", 1);                                   /* VMProtectEnd */

    uint64_t n = strtoull(argv[2], 0, 0), rsp = 0xf00000, rdi = 0x4008fd, rbx;
    uc_reg_write(uc, UC_X86_REG_RSP, &rsp);
    uc_reg_write(uc, UC_X86_REG_RDI, &rdi);
    uc_reg_write(uc, UC_X86_REG_RAX, &n);
    uc_reg_write(uc, UC_X86_REG_RBX, &n);
    uc_reg_write(uc, UC_X86_REG_RBP, &n);

    uc_hook h;
    uc_hook_add(uc, &h, UC_HOOK_CODE, hook, 0, 1, 0);
    read_registers = strcmp(argv[3], "empty") != 0;
    if (read_registers && strcmp(argv[3], "regs") && !(out = fopen(argv[3], "wb"))) return 2;
    uc_err e = uc_emu_start(uc, 0x400738, 0x400765, 0, 0);
    if (out) fclose(out);
    uc_reg_read(uc, UC_X86_REG_RBX, &rbx);
    printf("%llu steps, rbx = %llu (%s)\n", (unsigned long long)steps, (unsigned long long)rbx, uc_strerror(e));
    return e != UC_ERR_OK;
}
