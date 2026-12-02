#!/bin/sh
# Build the simulated X2Cscope device from an X2Cscope library source tree (Linux, gcc).
#
#   sh tests/firmware_sim/build_sim.sh <library source dir> <output binary>
#
# The library version is detected from its interface files (SIM_API), streaming from Scope_Stream.c.
# The output binary has debug information: it is also the ELF file pyX2Cscope reads.
set -e
lib=$1
out=$2
here=$(dirname "$0")

if grep -q "X2CscopeComm_SendByte" "$lib/interface/X2CscopeComm.h"; then
    api=32
elif grep -q "bool *isSendReady" "$lib/interface/X2CscopeComm.h"; then
    api=31
elif grep -q "flushSerial" "$lib/interface/X2CscopeComm.h"; then
    api=30
else
    api=21
fi
extra=""
if [ -f "$lib/X2CScope/src/Scope_Stream.c" ]; then
    extra="-DSIM_STREAMING"
fi

# The library is compiled as it is: its own warnings are not errors (old versions on a new gcc).
# __GENERIC_ARM_ARMV7__: 8-bit data, 32-bit addresses like x86, and a processor ID pyX2Cscope knows
# (0x8310, 32-bit), so the host uses 32-bit addresses. __GENERIC_X86__ reports an unknown processor.
# -gdwarf-4: bitfields described like the XC compilers do (DW_AT_bit_offset), as pyX2Cscope expects.
gcc -std=gnu99 -O1 -g -gdwarf-4 -no-pie -w -Wno-error=incompatible-pointer-types -Wno-error=int-conversion \
    -D__GENERIC_ARM_ARMV7__ -DSIM_API=$api $extra \
    -I"$lib/X2CScope/inc" -I"$lib/interface" -I"$here/stub" \
    "$here/x2cscope_sim.c" "$lib/interface/X2Cscope.c" "$lib"/X2CScope/src/*.c -lm -o "$out"
echo "built $out (SIM_API $api${extra:+, streaming})"
