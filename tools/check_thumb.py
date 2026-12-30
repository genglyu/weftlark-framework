"""Run the same Rust no_std probes in a flat Cortex-M4 memory map."""

import sys
from pathlib import Path

import unicorn as u
from elftools.elf.elffile import ELFFile
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP


def check(path, flag, expected):
    vm = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_THUMB | u.UC_MODE_MCLASS)
    vm.ctl_set_cpu_model(u.arm_const.UC_CPU_ARM_CORTEX_M4)
    stop = 0xF0000
    ram = 0x2000_0000
    vm.mem_map(0x10000, 0x100000, u.UC_PROT_READ | u.UC_PROT_EXEC)
    vm.mem_map(ram, 0x10000, u.UC_PROT_READ | u.UC_PROT_WRITE)
    with path.open("rb") as file:
        elf = ELFFile(file)
        for segment in elf.iter_segments():
            if segment.header.p_type == "PT_LOAD":
                vm.mem_write(segment.header.p_vaddr, segment.data())
        entry = elf.header.e_entry
    # Approximate high-water mark for these probes, including compiler
    # temporaries. It is not a bound for an arbitrary program or interrupt.
    vm.mem_write(ram, b"\xa5" * 0x10000)
    vm.reg_write(UC_ARM_REG_R0, flag)
    vm.reg_write(UC_ARM_REG_SP, ram + 0x10000)
    vm.reg_write(UC_ARM_REG_LR, stop | 1)
    vm.emu_start(entry | 1, stop, count=5_000_000)
    if vm.reg_read(UC_ARM_REG_PC) != stop or vm.reg_read(UC_ARM_REG_R0) != expected:
        raise ValueError(f"probe {flag} failed at {vm.reg_read(UC_ARM_REG_PC):#x}")
    return len(bytes(vm.mem_read(ram, 0x10000)).lstrip(b"\xa5"))


if __name__ == "__main__":
    probes = (1, 0, 0, 3, 64, 52, 2, 32, 20, 4, 19, 41_666_667)
    for flag, expected in enumerate(probes):
        touched = check(Path(sys.argv[1]), flag, expected)
        print(f"Thumb probe {flag} touched ~{touched} stack bytes")
    print(f"Thumb Cortex-M4: all {len(probes)} probes passed")
