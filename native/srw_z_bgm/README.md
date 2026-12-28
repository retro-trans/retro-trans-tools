# SRW Z streaming adapter

Original MIPS-I code, built without a console SDK. No game binary, music, library, or license is distributed. Runtime reconstruction accepts only the known MODULE.BN SHA-256 in `srw_z_bgm.py`, checks the two replaced function prologues, preserves original relocations, and adds relocations for this adapter. The code starts beyond the original module's BSS.

Build with Zig 0.13.0 (compile only) and LLVM `ld.lld`:

```sh
zig cc -target mipsel-freestanding-none -mcpu=mips1 -msoft-float -fno-pic -mno-abicalls -G0 -nostdlib -fno-stack-protector -fno-unwind-tables -fno-function-sections -fno-data-sections -Os -c native/srw_z_bgm/stream.c -o stream.o
ld.lld -T native/srw_z_bgm/stream.ld --emit-relocs stream.o -o stream.elf
python scripts/package_srw_z_stream.py stream.elf retro_trans/resources/srw-z-stream.json
```

The packaged JSON contains only allocated sections from our linked ELF, symbol addresses, relocations, and a normalized source hash. Uninitialized buffers are allocated as zeros at reconstruction time. Windows, macOS and Linux use the same PS2 adapter; only the existing offline FFmpeg audio decoder is host-specific.

The driver uses a 917,504-byte mono ring at the game's BGM destination. An IOP worker polls active SPU voices, refills the completed half from disc in bounded chunks, and serializes its transfers with this module's native bank transfers. Transfers that overlap the active music buffer stop the worker. Fades, voice allocation and song changes stay game-controlled. Read failures and missed refill deadlines stop streaming and leave diagnostic counters in the adapter state. This is experimental software; physical PS2 disc latency and battle streaming still require validation.
