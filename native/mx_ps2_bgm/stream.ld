ENTRY(bg_transfer)
DelayThread = 0x11688;
CpuSuspendIntr = 0x114e8;
CpuResumeIntr = 0x114f0;
Ngysnd_DmaGetFreeChannel = 0x380;
Ngysnd_DmaReturnChannel = 0x460;
ngyHSyn_VoiceTrans = 0x11394;
Ngycdvd_Sync = 0x11320;
Ngycdvd_OpenLsn = 0x11330;
Ngycdvd_Read = 0x11338;
Ngycdvd_Close = 0x11340;
CreateThread = 0x11630;
StartThread = 0x11640;
SECTIONS {
 . = 0x84000;
 .text : { *(.text*) }
 .rodata : { *(.rodata*) }
 .data : { *(.data*) }
 .bss : { *(.bss*) *(COMMON) }
 /DISCARD/ : { *(.MIPS.abiflags) *(.reginfo) *(.eh_frame*) *(.comment) }
}
