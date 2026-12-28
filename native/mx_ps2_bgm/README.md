# MX PS2 streaming adapter

Original MIPS-I adapter code; no game binary, library, music or license is
distributed. The app requires the exact NGYSND, NGYHSYN, NGYCDVD, MODHSYN,
MODMIDI and LIBSD hashes before reconstructing a module from the user's ISO.
The hook's original instructions are also checked. Code begins after the
original module's BSS, at 0x84000, with original relocations preserved.

Build with Zig 0.13.0 and LLVM ld.lld:

```sh
zig cc -target mipsel-freestanding-none -mcpu=mips1 -msoft-float -fno-pic -mno-abicalls -G0 -nostdlib -fno-stack-protector -fno-unwind-tables -fno-function-sections -fno-data-sections -Os -c native/mx_ps2_bgm/stream.c -o stream.o
ld.lld -T native/mx_ps2_bgm/stream.ld --emit-relocs stream.o -o stream.elf
python scripts/package_srw_z_stream.py stream.elf retro_trans/resources/mx-ps2-stream.json --profile mx_ps2
```

The 917,504-byte mono ring is filled through the game's sound DMA allocator.
The worker polls the active SPU voice and refills only the completed half.
Disc reads use the game's NGYCDVD queue, with bounded waits. A replacement
matches its exact source-bank LBA and ring size. An overlapping native transfer
stops the worker; ordinary music and effects keep the original playback path.
The adapter supports whole-song, custom and no-loop playback. Missed refill
deadlines and read/transfer failures stop streaming and set diagnostic counters.
Physical PS2 disc latency has not been validated.
