SWIFTC ?= swiftc
TARGET ?= $(shell uname -m)-apple-macosx15.0
PROBE = build/qoo-probe
SHARED = $(wildcard src/*.swift)
SOURCES = $(SHARED) $(wildcard probe/*.swift)
LIVE = $(SHARED) $(wildcard live/*.swift) relay/Local.swift
RELAY = src/Framing.swift src/Host.swift relay/Local.swift relay/Relay.swift
FLAGS = -target $(TARGET) -swift-version 6 -O -warnings-as-errors -module-cache-path build/cache

.PHONY: all check check-video
all: $(PROBE)

$(PROBE): $(SOURCES) Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(SOURCES) -o $@

.PHONY: host check-host check-live
host: build/qoo-mac-host build/qoo-mac-share

build/qoo-mac-host: $(RELAY) relay/main.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

build/qoo-mac-share: $(LIVE) Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(LIVE) -o $@

build/window-tests: $(filter-out live/main.swift,$(LIVE)) tests/WindowTests.swift tests/AppearanceTests.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

# Synthetic BGRA frames only, never open a picker or start capture.
build/encoder-cost: $(SHARED) live/Size.swift live/WindowSession.swift live/WindowPixels.swift live/WindowCapture.swift tests/EncoderCost.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) -D QOO_ENCODER_COST $(filter %.swift,$^) -o $@

build/relay-tests: $(RELAY) tests/RelayTests.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

.PHONY: check-relay
check-relay: build/qoo-mac-host build/relay-tests $(PROBE)
	python3 tests/check_relay.py

check-host: host build/window-tests check-relay
	build/window-tests
	python3 tests/check_timing.py
	python3 tests/check_live.py --synthetic

# Supervised only. No other target may bring up the window picker.
check-live: host
	python3 tests/check_live.py

check: $(PROBE)
	$(PROBE) self-test

check-video: $(PROBE) build/window-tests
	$(PROBE) fixture-video | python3 probe/check_video.py
	build/window-tests --edges | python3 tests/check_edges.py

# Only the explicit app target changes Qoo Probe.app.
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

# Keep the input experiment separate from both the original probe and host.
INPUT_APP = build/Qoo Input Probe.app
.PHONY: input-app check-input
build/qoo-input-probe: $(wildcard input/*.swift) Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

build/input-tests: input/Protocol.swift input/FrontPlan.swift tests/InputTests.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

check-input: build/input-tests build/qoo-input-probe
	build/input-tests

input-app: build/qoo-input-probe input/Info.plist
	mkdir -p "$(INPUT_APP)/Contents/MacOS"
	cp input/Info.plist "$(INPUT_APP)/Contents/Info.plist"
	cp build/qoo-input-probe "$(INPUT_APP)/Contents/MacOS/QooInputProbe"
	codesign --force --options runtime --sign "$(SIGN_IDENTITY)" "$(INPUT_APP)"
	codesign --verify --strict "$(INPUT_APP)"

# The menu-bar host and the command-line picker share a session implementation.
MENU = $(filter-out live/main.swift,$(LIVE)) $(filter-out menu/main.swift,$(wildcard menu/*.swift))
# Separate binary paths keep a previous build of the other variant out of the bundle.
PAIRING ?= 1
ifeq ($(PAIRING),1)
HOST_BINARY = build/QooMacHostPairing
HOST_MODE = pairing and SSH
else ifeq ($(PAIRING),0)
HOST_BINARY = build/QooMacHost
HOST_MODE = SSH only
else
$(error PAIRING must be 1 (pairing and SSH) or 0 (SSH only))
endif
HOST_APP = build/Qoo Mac Host.app
.PHONY: host-app check-menu
build/QooMacHost: $(MENU) menu/main.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

build/QooMacHostPairing: $(MENU) menu/main.swift $(wildcard pairing/*.swift) Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) -D QOO_PAIRING $(filter %.swift,$^) -o $@

host-app: $(HOST_BINARY) build/qoo-mac-host menu/Info.plist host_info.py
	mkdir -p "$(HOST_APP)/Contents/MacOS"
	python3 -B host_info.py "$(HOST_APP)/Contents/Info.plist"
	cp $(HOST_BINARY) "$(HOST_APP)/Contents/MacOS/QooMacHost"
	cp build/qoo-mac-host "$(HOST_APP)/Contents/MacOS/qoo-mac-host"
	codesign --force --options runtime --sign "$(SIGN_IDENTITY)" "$(HOST_APP)/Contents/MacOS/qoo-mac-host"
	codesign --force --options runtime --sign "$(SIGN_IDENTITY)" "$(HOST_APP)"
	codesign --verify --deep --strict "$(HOST_APP)"

.PHONY: install uninstall check-install
install:
	python3 install_host.py check
	$(MAKE) host-app
	python3 install_host.py install
	@echo "Installed Qoo Mac Host ($(HOST_MODE))"

uninstall:
	python3 install_host.py uninstall

check-install: build/qoo-mac-host build/relay-tests
	python3 -B tests/check_install.py

MENU_TESTS = tests/MenuTests.swift tests/AppTests.swift tests/WindowSetTests.swift tests/DocumentTests.swift tests/InputSessionTests.swift
build/menu-tests: $(MENU) $(MENU_TESTS) Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

check-menu: build/menu-tests build/QooMacHost
	plutil -lint menu/Info.plist
	build/menu-tests

# Gesture simulation lives under tests/ and is never linked into either app.
.PHONY: check-text-input
check-text-input: build/text-tests
	build/text-tests

build/text-tests: menu/TextNavigation.swift tests/TextNavigationTests.swift tests/SelectionGestures.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

.PHONY: check-input-order
check-input-order: build/input-order-tests
	build/input-order-tests

build/input-order-tests: src/Framing.swift src/Host.swift src/Viewer.swift tests/order/Order.swift tests/order/Decisions.swift tests/order/Checks.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) $(filter %.swift,$^) -o $@

# A separate, synthetic loopback trial. Never linked into Qoo Mac Host.
.PHONY: check-door
build/door-tests: $(MENU) pairing/PairIndex.swift pairing/Site.swift pairing/Door.swift pairing/DoorPipe.swift pairing/Setup.swift pairing/PairWindow.swift tests/TrialTrust.swift tests/DoorTests.swift tests/DoorSharing.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) -D QOO_PAIRING -D QOO_DOOR_TRIAL $(filter %.swift,$^) -o $@

check-door: build/door-tests
	python3 -B tests/check_host_info.py
	python3 -B tests/check_door.py

# Separate compile-only host. No packaging or install target selects this
# variant. Only the simulated queue tests supply a foreground port.
FOREGROUND = foreground/ForegroundTurn.swift foreground/ForegroundRoute.swift
build/QooMacHostForeground: $(MENU) menu/main.swift $(wildcard pairing/*.swift) $(FOREGROUND) Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) -D QOO_PAIRING -D QOO_FOREGROUND $(filter %.swift,$^) -o $@

# Headless simulations only. Do not run the host.
build/foreground-queue-tests: $(MENU) $(FOREGROUND) $(MENU_TESTS) tests/ForegroundQueueTests.swift tests/ForegroundWorkflowTests.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) -D QOO_FOREGROUND $(filter %.swift,$^) -o $@

.PHONY: check-foreground
check-foreground: build/foreground-tests build/foreground-queue-tests
	build/foreground-tests
	build/foreground-queue-tests

build/foreground-tests: tests/ForegroundTests.swift foreground/ForegroundTurn.swift Makefile
	mkdir -p build
	$(SWIFTC) $(FLAGS) -parse-as-library $(filter %.swift,$^) -o $@

# Render SwiftUI content into memory with synthetic state. No NSWindow.
.PHONY: preview-setup
build/preview-setup: $(MENU) pairing/Site.swift pairing/Door.swift pairing/Setup.swift pairing/PairWindow.swift tests/SetupPreview.swift Makefile
	mkdir -p build
	$(SWIFTC) $(filter-out -O,$(FLAGS)) -D QOO_PREVIEW $(filter %.swift,$^) -o $@

preview-setup: build/preview-setup
	build/preview-setup
