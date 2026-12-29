"""Two synthetic authority probes under Thumb emulation with a flat code and RAM map."""

from pathlib import Path

import unicorn as u
from elftools.elf.elffile import ELFFile
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP


def check(revoke):
    vm = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_THUMB | u.UC_MODE_MCLASS)
    vm.ctl_set_cpu_model(u.arm_const.UC_CPU_ARM_CORTEX_M3)
    flash = 0x10000
    ram = 0x2000_0000
    stop = 0xF0000
    vm.mem_map(flash, 0x100000, u.UC_PROT_READ | u.UC_PROT_EXEC)
    vm.mem_map(ram, 0x10000, u.UC_PROT_READ | u.UC_PROT_WRITE)
    with Path("runtime.arm.elf").open("rb") as file:
        elf = ELFFile(file)
        for s in elf.iter_segments():
            if s.header.p_type == "PT_LOAD":
                vm.mem_write(s.header.p_vaddr, s.data())
        entry = elf.header.e_entry
    vm.reg_write(UC_ARM_REG_R0, revoke)
    vm.reg_write(UC_ARM_REG_SP, ram + 0x10000)
    vm.reg_write(UC_ARM_REG_LR, stop | 1)
    vm.emu_start(entry | 1, stop, count=2000000)
    assert vm.reg_read(UC_ARM_REG_PC) == stop, hex(vm.reg_read(UC_ARM_REG_PC))
    n = vm.reg_read(UC_ARM_REG_R0)
    print("Thumb Cortex-M3", "revoke first", revoke, "writes", n)
    assert n == 1 - revoke


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    for flag in (0, 1):
        check(flag)
