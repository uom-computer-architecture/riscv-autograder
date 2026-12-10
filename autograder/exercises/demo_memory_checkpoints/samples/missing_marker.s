.data
seed: .word 0
cell: .word 0
.text
la t0,seed
lw t1,0(t0)
addi t1,t1,9
la t0,cell
sw t1,0(t0)
sw zero,0(t0)
li a7,93
ecall
