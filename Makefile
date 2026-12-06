# W9xRunner build and test.
#
#   make test                 host tests: C core (C89, gcc) and the Python suite
#   make sanitize             C core under AddressSanitizer and UBSan (clang)
#   make runner WATCOM=DIR    build build/ow/W9XRUN.EXE with OpenWatcom v2
#   make inspect WATCOM=DIR   static inspection of the built executable
#   make clean
#
# Everything is written below build/. Nothing here touches a share.

CC       = gcc
CLANG    = clang
PYTHON   ?= python3
B        := build
OW       := $(B)/ow

CORE_SRC := runner/ini.c runner/names.c runner/crc32.c runner/job.c
WIN_SRC  := runner/fs.c runner/proc.c runner/main.c
HDRS     := runner/w9x.h runner/win.h
HOST_CFLAGS := -std=c89 -pedantic -Wall -Wextra -Werror -O2

.PHONY: all test test-c test-py sanitize runner inspect clean check-watcom

all: test

$(B):
	mkdir -p $@

$(B)/test_core: $(CORE_SRC) runner/tests/test_core.c runner/w9x.h | $(B)
	$(CC) $(HOST_CFLAGS) -o $@ $(CORE_SRC) runner/tests/test_core.c

test-c: $(B)/test_core
	$(B)/test_core vectors

test-py: $(B)/test_core
	W9X_TEST_CORE=$(B)/test_core $(PYTHON) -m unittest discover -s tests

test: test-c test-py

$(B)/test_core_san: $(CORE_SRC) runner/tests/test_core.c runner/w9x.h | $(B)
	$(CLANG) -std=c89 -pedantic -Wall -Wextra -Werror -O1 -g -fno-omit-frame-pointer \
	    -fsanitize=address,undefined -fno-sanitize-recover=all \
	    -o $@ $(CORE_SRC) runner/tests/test_core.c

sanitize: $(B)/test_core_san
	$(B)/test_core_san vectors
	W9X_TEST_CORE=$(B)/test_core_san $(PYTHON) -m unittest discover -s tests

# ---------------------------------------------------------------- OpenWatcom
# -bt=nt   Win32 target            -3r   i386 instructions, register calling
# -fpc     floating point by calls (no x87 code emitted for our sources)
# -ox      optimize                -za   strict ANSI (portable sources only)
# -wx -we  all warnings, as errors

OWENV = WATCOM="$(WATCOM)" PATH="$(WATCOM)/binl64:$$PATH" INCLUDE="$(WATCOM)/h:$(WATCOM)/h/nt"
OWFLAGS := -q -bt=nt -3r -fpc -ox -wx -we
CORE_OBJ := $(patsubst runner/%.c,$(OW)/%.obj,$(CORE_SRC))
WIN_OBJ  := $(patsubst runner/%.c,$(OW)/%.obj,$(WIN_SRC))

check-watcom:
	@test -n "$(WATCOM)" -a -x "$(WATCOM)/binl64/wcc386" || \
	    { echo "set WATCOM to the OpenWatcom v2 install directory" >&2; exit 2; }

$(OW): | $(B)
	mkdir -p $@

$(CORE_OBJ): $(OW)/%.obj: runner/%.c $(HDRS) | check-watcom $(OW)
	$(OWENV) wcc386 $(OWFLAGS) -za -fo=$@ $<

$(WIN_OBJ): $(OW)/%.obj: runner/%.c $(HDRS) | check-watcom $(OW)
	$(OWENV) wcc386 $(OWFLAGS) -fo=$@ $<

$(OW)/W9XRUN.EXE: $(CORE_OBJ) $(WIN_OBJ)
	cd $(OW) && $(OWENV) wlink option quiet system nt option map=w9xrun.map \
	    name W9XRUN.EXE file { $(notdir $(CORE_OBJ) $(WIN_OBJ)) }

runner: $(OW)/W9XRUN.EXE
	@ls -l $<

inspect: $(OW)/W9XRUN.EXE
	$(OWENV) $(PYTHON) tools/inspect.py $(OW)

clean:
	rm -rf $(B)
