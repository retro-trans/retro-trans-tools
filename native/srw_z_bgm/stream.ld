ENTRY(bg_transfer)
CpuSuspendIntr = 0x40;
CpuResumeIntr = 0x48;
voice_trans = 0x23c;
cd_read = 0x1c4;
cd_sync = 0x1d4;
cd_error = 0x1cc;
bgm_lba = 0x1494;
CreateThread = 0x12c;
StartThread = 0x134;
SECTIONS {
 . = 0x3000;
 .text : { *(.text*) }
 .rodata : { *(.rodata*) }
 .data : { *(.data*) }
 .bss : { *(.bss*) *(COMMON) }
 /DISCARD/ : { *(.MIPS.abiflags) *(.reginfo) *(.eh_frame*) *(.comment) }
}
