SWIFTC ?= swiftc
TARGET ?= $(shell uname -m)-apple-macosx15.0
PROBE = build/qoo-probe
SOURCES = $(wildcard src/*.swift probe/*.swift)

.PHONY: all check check-video
all: $(PROBE)

$(PROBE): $(SOURCES) Makefile
	mkdir -p build
	$(SWIFTC) -target $(TARGET) -swift-version 6 -O -warnings-as-errors -module-cache-path build/cache $(SOURCES) -o $@

check: $(PROBE)
	$(PROBE) self-test

check-video: $(PROBE)
	$(PROBE) fixture-video | python3 probe/check_video.py

# Only this explicit target changes the application that receives privacy grants.
SIGN_IDENTITY ?= -
APP = build/Qoo Probe.app
.PHONY: app
app: $(PROBE) probe/Info.plist
	mkdir -p "$(APP)/Contents/MacOS"
	cp probe/Info.plist "$(APP)/Contents/Info.plist"
	cp $(PROBE) "$(APP)/Contents/MacOS/QooProbe"
	codesign --force --options runtime --sign "$(SIGN_IDENTITY)" "$(APP)"
	codesign --verify --strict "$(APP)"

.PHONY: check-pipe
check-pipe: $(PROBE)
	python3 probe/check_pipe.py

EXAMPLES ?= ../tests/wire.txt
.PHONY: check-examples
check-examples: $(PROBE)
	$(PROBE) check-examples "$(EXAMPLES)"
