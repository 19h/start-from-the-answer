# A second fixture with a memory output, a flag-based loop and unused arithmetic.
.global _start, done, result
.text
_start:
    mov $1, %eax
    test %edi, %edi
    jz store
again:
    imul %rdi, %rax
    add $17, %r8
    dec %edi
    jnz again
store:
    mov %rax, result(%rip)
done:
    hlt
.data
result: .quad 0
