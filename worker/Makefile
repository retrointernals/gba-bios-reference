# GBA BIOS worker ROM — multiboot build (loads into EWRAM at 0x02000000,
# uploaded to a real GBA over the link cable by the Pico host).

DEVKITARM ?= /opt/devkitpro/devkitARM
PREFIX    := $(DEVKITARM)/bin/arm-none-eabi-
CC        := $(PREFIX)gcc
OBJCOPY   := $(PREFIX)objcopy
GBAFIX    := $(DEVKITPRO)/tools/bin/gbafix

TARGET  := bios_worker
BUILD   := build
SRCDIR  := source

ARCH    := -mthumb -mthumb-interwork
CFLAGS  := -mcpu=arm7tdmi -mtune=arm7tdmi $(ARCH) \
           -O2 -Wall -Wextra -fno-strict-aliasing -ffreestanding
ASFLAGS := -mcpu=arm7tdmi $(ARCH) -x assembler-with-cpp
LDFLAGS := -specs=gba_mb.specs $(ARCH) -Wl,-Map,$(BUILD)/$(TARGET).map

COBJS  := $(BUILD)/main.o
SOBJS  := $(BUILD)/swi_exec.o
OBJS   := $(COBJS) $(SOBJS)

.PHONY: all clean
all: $(TARGET)_mb.gba

$(BUILD):
	@mkdir -p $(BUILD)

$(BUILD)/%.o: $(SRCDIR)/%.c | $(BUILD)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/%.o: $(SRCDIR)/%.s | $(BUILD)
	$(CC) $(ASFLAGS) -c $< -o $@

$(BUILD)/$(TARGET).elf: $(OBJS)
	$(CC) $(LDFLAGS) $(OBJS) -o $@

$(TARGET)_mb.gba: $(BUILD)/$(TARGET).elf
	$(OBJCOPY) -O binary $< $@
	$(GBAFIX) $@ -t"BIOSWORKER" -c0000 -m00
	@echo "built multiboot image: $@"

clean:
	rm -rf $(BUILD) $(TARGET)_mb.gba
