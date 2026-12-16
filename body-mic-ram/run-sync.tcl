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
    resume 0x20004400
    wait_halt 17000
    set report [read_memory 0x20000000 32 8]
    echo [format {INMP441_STATE status=0x%08x samples=%d elapsed=%d late=%d clock=0x%08x rate=%d markers=%d max_marker_late=%d} {*}$report]
    if {[lindex $report 0] != 0x494d3434 || [lindex $report 1] != 8000} {
        error "Probe did not finish with a valid sample count"
    }
    dump_image [file join $scratch body-mic-samples.bin] 0x20000040 16000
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
