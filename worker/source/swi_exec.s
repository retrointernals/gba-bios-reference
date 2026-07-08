@ swi_exec.s — execute an arbitrary BIOS SWI with controlled input registers
@ and measure its cost with the hardware timers.
@
@ void run_swi(uint32_t num, const uint32_t in[4], uint32_t out[4], uint32_t *cycles);
@
@ num       : SWI index 0x00..0x2A, or SWI_CAL_INDEX (0x2B) for the no-op baseline.
@ in        : four input register values loaded into r0..r3 before the call.
@ out       : four output register values (r0..r3) captured after the call.
@ cycles    : raw TM0/TM1 delta across the call (subtract a CALIBRATE run to get
@             the net SWI cost; the fixed harness overhead is identical every run).
@
@ Timing: TM0 runs at prescaler F/1 (one tick per system cycle); TM1 is cascaded
@ to capture the high 16 bits. Interrupts are assumed already disabled (IME=0) by
@ the caller so nothing perturbs the measurement.
@
@ Any ARM `swi #(N<<16)` reaches the right BIOS entry regardless of whether that
@ entry is ARM or THUMB, because the BIOS dispatcher reads the comment field and
@ branches through its own mode-aware jump table.

    .section .iwram, "ax", %progbits
    .arm
    .align 2
    .global run_swi
    .type run_swi, %function
run_swi:
    push    {r4-r11, lr}
    push    {r1, r2, r3}          @ save in_ptr, out_ptr, cycles_ptr on the stack
    mov     r4, r0                @ r4 = SWI index (consumed before the call)

    @ --- prepare timers (stopped, reloads = 0) ---
    ldr     r8, =0x04000100       @ TM0CNT_L base
    mov     r9, #0
    strh    r9, [r8, #2]          @ TM0CNT_H = 0 (stop)
    strh    r9, [r8, #6]          @ TM1CNT_H = 0 (stop)
    strh    r9, [r8, #0]          @ TM0 reload = 0
    strh    r9, [r8, #4]          @ TM1 reload = 0
    mov     r9, #0x0084           @ TM1: enable | cascade
    strh    r9, [r8, #6]

    @ --- load input registers ---
    ldr     r5, [sp, #0]          @ r5 = in_ptr
    ldmia   r5, {r0-r3}           @ r0..r3 = input args

    @ --- compute stub address = stubs_base + num*8 ---
    ldr     r11, =swi_stub_base
    add     r11, r11, r4, lsl #3

    @ ================= timed region =================
    mov     r10, #0x0080          @ TM0: enable, prescaler F/1
    strh    r10, [r8, #2]         @ start counting
    adr     lr, 1f
    bx      r11                   @ enter stub: `swi #(N<<16); bx lr`
1:
    ldr     r4, =0x04000100       @ reload base (r0..r3 hold results — do not touch)
    mov     r5, #0
    strh    r5, [r4, #2]          @ TM0 stop
    @ ===============================================

    ldrh    r6, [r4, #0]          @ TM0 count (low 16)
    ldrh    r7, [r4, #4]          @ TM1 count (high 16)
    orr     r6, r6, r7, lsl #16   @ r6 = raw cycles

    ldr     r5, [sp, #4]          @ out_ptr
    stmia   r5, {r0-r3}           @ store result registers
    ldr     r5, [sp, #8]          @ cycles_ptr
    str     r6, [r5]

    add     sp, sp, #12           @ discard saved in/out/cycles pointers
    pop     {r4-r11, lr}
    bx      lr

@ void run_swi_regs(uint32_t num, const uint32_t in[4], uint32_t out[4], uint32_t *cycles);
@
@ Clobbered-register audit variant of run_swi: calls the SWI with r4-r12
@ preloaded with per-register canaries (r4=0xC4C4C4C4 .. r12=0xCCCCCCCC) and
@ stores a full post-call snapshot to the scratch buffer at 0x02010000:
@   scratch[0..12] = r0-r12 immediately after the SWI returns
@   scratch[13]    = CPSR immediately before the SWI
@   scratch[14]    = CPSR immediately after the SWI (STM does not alter flags)
@ num may be SWI_CAL_INDEX (0x2B) for the no-op baseline (canaries must survive).
@ The timed region includes the canary/input loads (constant, ~a dozen cycles
@ more than run_swi's) — calibrate with a 0x2B run through THIS entry point.
    .align 2
    .global run_swi_regs
    .type run_swi_regs, %function
run_swi_regs:
    push    {r4-r11, lr}
    push    {r1, r2, r3}          @ save in_ptr, out_ptr, cycles_ptr

    @ --- prepare timers (stopped, reloads = 0, TM1 cascaded) ---
    ldr     r8, =0x04000100
    mov     r9, #0
    strh    r9, [r8, #2]
    strh    r9, [r8, #6]
    strh    r9, [r8, #0]
    strh    r9, [r8, #4]
    mov     r9, #0x0084
    strh    r9, [r8, #6]

    @ --- stash stub address in a pc-reachable slot (no free register during call) ---
    ldr     r11, =swi_stub_base
    add     r11, r11, r0, lsl #3
    adr     r10, stub_slot
    str     r11, [r10]

    @ --- CPSR before ---
    mrs     r9, cpsr
    ldr     r10, =0x02010000
    str     r9, [r10, #13*4]

    @ ================= timed region =================
    mov     r10, #0x0080
    strh    r10, [r8, #2]         @ TM0 start
    adr     r4, canaries
    ldmia   r4, {r4-r12}          @ canaries into r4-r12 (base in list: loaded r4 wins)
    ldr     r3, [sp, #0]          @ in_ptr
    ldmia   r3, {r0-r3}           @ inputs (base in list: loaded r3 wins)
    adr     lr, 1f
    ldr     pc, stub_slot         @ enter stub: `swi #(N<<16); bx lr`
1:
    stmfd   sp!, {r0-r12}         @ snapshot every register touching only sp
    mrs     r1, cpsr              @ CPSR after (r1 already saved above)
    ldr     r4, =0x04000100
    mov     r5, #0
    strh    r5, [r4, #2]          @ TM0 stop
    @ ===============================================

    ldrh    r6, [r4, #0]
    ldrh    r7, [r4, #4]
    orr     r6, r6, r7, lsl #16   @ raw cycles

    ldr     r0, =0x02010000
    str     r1, [r0, #14*4]       @ scratch[14] = CPSR after
    mov     r2, #0
2:  ldr     r3, [sp, r2, lsl #2]  @ copy 13-word snapshot to scratch[0..12]
    str     r3, [r0, r2, lsl #2]
    add     r2, r2, #1
    cmp     r2, #13
    blt     2b
    add     sp, sp, #13*4         @ drop stack snapshot

    ldr     r5, [sp, #4]          @ out_ptr: mirror r0-r3-after into out[]
    ldmia   r0, {r1-r4}
    stmia   r5, {r1-r4}
    ldr     r5, [sp, #8]          @ cycles_ptr
    str     r6, [r5]

    add     sp, sp, #12
    pop     {r4-r11, lr}
    bx      lr

    .align 2
stub_slot:
    .word   0
canaries:
    .word   0xC4C4C4C4, 0xC5C5C5C5, 0xC6C6C6C6, 0xC7C7C7C7
    .word   0xC8C8C8C8, 0xC9C9C9C9, 0xCACACACA, 0xCBCBCBCB
    .word   0xCCCCCCCC
    .size run_swi_regs, . - run_swi_regs

    @ --- SWI stub table: entries 0x00..0x2A call the matching SWI; entry 0x2B
    @ --- is a no-op used to measure pure harness overhead. Each entry is 8 bytes.
    .align 2
swi_stub_base:
    .set    n, 0
    .rept   0x2B
    swi     (n << 16)
    bx      lr
    .set    n, n + 1
    .endr
    @ index 0x2B: calibration no-op (leaves r0..r3 unchanged)
    mov     r0, r0
    bx      lr

    .pool
    .size run_swi, . - run_swi
