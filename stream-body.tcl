gdb port disabled
tcl port disabled
telnet port disabled
init
poll off

proc word {addr} {return [lindex [read_memory $addr 32 1] 0]}
if {[word 0xe0042000] != 0x13030410 || [word 0xe000ed00] != 0x412fc231} {
    error "Target does not match Body"
}
adapter speed 1000
if {[catch {word 0xe0042000} id] || $id != 0x13030410} {
    adapter speed 100
}
if {([word 0x40021004] & 0xfc) != 0 || ([word 0x40021000] & 0x1000000) != 0} {
    error "Unexpected Body clock; no live state changed"
}

set scratch [file dirname [info script]]
set regs {r0 r1 r2 r3 r4 r5 r6 r7 r8 r9 r10 r11 r12 lr pc xpsr msp psp primask basepri faultmask control}
set original_motor [expr {[word 0x4001080c] & 0x80}]
set original_apb2 [word 0x40021018]
set original_pa_ctl0 [word 0x40010800]
set original_uart_out [expr {[word 0x4001080c] & 4}]
set original_pb_config [word 0x40010c04]
set original_pb_out [word 0x40010c0c]
set original_demcr [word 0xe000edfc]
set original_dwt [word 0xe0001000]
mww 0x40010814 0x80
set restored 0
set copied 0
set injected 0
set running [catch {
    halt
    wait_halt 1000
    set prior [get_reg -force $regs]
    echo [format {BODY original_pc=0x%08x} [dict get $prior pc]]
    if {([dict get $prior xpsr] & 0x1ff) != 0} {error "Body halted in an interrupt"}
    dump_image [file join $scratch body-sram-before.bin] 0x20000000 0x5000
    set copied 1
    set injected 1
    load_image [file join $scratch probe.elf]
    verify_image [file join $scratch probe.elf]
    set_reg {msp 0x20005000 psp 0x20005000 control 0 primask 1 basepri 0 faultmask 0 xpsr 0x01000000}
    source [file join $scratch duration.tcl]
    mww 0x20000000 0
    mww 0x20000010 $limit
    resume 0x20004400
    set got 0
    set timeout 0
    set stopping 0
    while {$got < $limit} {
        sleep 12
        if {!$stopping && [file exists [file join $scratch stop]]} {
            mww 0x20000004 1
            set stopping 1
        }
        set end [word 0x20000000]
        if {$end > $limit || $end-$got >= 8} {error "Body ring overrun"}
        while {$got < $end} {
            set addr [expr {0x20000100+($got%8)*1920}]
            set path [file join $scratch b$got.bin]
            dump_image $path $addr 1920
            if {[word 0x20000000]-$got > 8} {error "Body read overrun"}
            incr got
            set timeout 0
        }
        if {[word 0x2000000c] == 0x444f4e45 && [word 0x20000000] == $got} {break}
        incr timeout
        if {$timeout > 300} {error "Body capture stalled"}
    }
    wait_halt 2000
    echo [format {BODY_STREAM blocks=%d late=%d state=%x} $got [word 0x20000008] [word 0x2000000c]]
} result]

set cleanup [catch {
    poll
    halt
    wait_halt 1000
    if {$injected} {
        if {([word 0x40021004] & 0xfc) != 0} {
            mww 0x40021004 0
            sleep 1
        }
        if {[word 0x40021000] & 0x1000000} {
            mww 0x40021000 [expr {[word 0x40021000] & ~0x01000000}]
        }
        if {[word 0x40021018] != $original_apb2} {
            mww 0x40010c04 $original_pb_config
            mww 0x40010c0c $original_pb_out
            mww 0x40021018 $original_apb2
        }
        mww 0x40010800 $original_pa_ctl0
        if {$original_uart_out} {mww 0x40010810 4} else {mww 0x40010814 4}
        mww 0xe0001000 $original_dwt
        mww 0xe000edfc $original_demcr
    }
    if {$copied} {
        load_image [file join $scratch body-sram-before.bin] 0x20000000 bin
        verify_image [file join $scratch body-sram-before.bin] 0x20000000 bin
        set_reg $prior
    }
    if {$original_motor != 0} {mww 0x40010810 0x80}
    resume
    set restored 1
} cleanup_result]
if {$cleanup} {error [format {Body state restoration failed: %s} $cleanup_result]}
echo [format {BODY_RESTORED=%d motor_enable=%d} $restored [expr {$original_motor != 0}]]
if {$running} {error $result}
shutdown
