.globl main
main:
    j body
    slli a0,a1,2
body:
    add a0,a1,a1
    add a0,a0,a0
    addi a0,a0,3
    ret
