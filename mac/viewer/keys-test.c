/* Keys of several layouts, and what a Mac is told of them. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "keys.h"
#include "wire.h"

enum { Q = 24, D1 = 10, C = 54, Z = 52, E = 26, SEMICOLON = 47, I = 31, KP_ADD = 86, F5 = 71,
	SHIFT = 50, CTRL = 37, ALT = 64 }; // xkb's numbers for the keys of a PC

static const struct {
	const char *layout, *variant;
	xkb_keycode_t held[2];
	xkb_keycode_t key;
	uint16_t code;
	uint32_t letter;
	uint8_t mods;
	const char *text;
} CASES[] = {
	{ "us", "", { 0 }, C, 0x08, 'c', 0, "c" },
	{ "us", "", { SHIFT }, C, 0x08, 'c', WIRE_SHIFT, "C" },
	{ "us", "", { SHIFT }, D1, 0x12, '1', WIRE_SHIFT, "!" },
	{ "us", "", { ALT }, C, 0x08, 'c', WIRE_COMMAND, "" },
	{ "us", "", { ALT, SHIFT }, Z, 0x06, 'z', WIRE_COMMAND | WIRE_SHIFT, "" },
	{ "us", "", { CTRL }, C, 0x08, 'c', WIRE_CONTROL, "" },
	{ "us", "", { 0 }, KP_ADD, 0x45, 0, 0, "+" },
	{ "us", "", { 0 }, F5, 0x60, 0, 0, "" },
	{ "us", "", { 0 }, ALT, 0x37, 0, 0, "" },
	/* By what is printed on the key, not by where it is. */
	{ "us", "dvorak", { ALT }, I, 0x08, 'c', WIRE_COMMAND, "" },
	{ "fr", "", { 0 }, Q, 0x00, 'a', 0, "a" },
	{ "de", "", { ALT }, Z, 0x10, 'y', WIRE_COMMAND, "" },
	{ "de", "", { 0 }, SEMICOLON, WIRE_NO_KEY, 0xf6, 0, "\xc3\xb6" },
	/* A layout without the letters of shortcuts: from the next one, or from
	 * the place of the key. What it types is its own all the same. */
	{ "ru", "", { 0 }, C, WIRE_NO_KEY, 0x441, 0, "\xd1\x81" },
	{ "ru", "", { ALT }, C, 0x08, 0x441, WIRE_COMMAND, "" },
	{ "ru,us", ",dvorak", { ALT }, I, 0x08, 0x448, WIRE_COMMAND, "" },
};

int main(void) {
	struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
	int wrong = 0;
	for (size_t i = 0; i < sizeof(CASES) / sizeof(CASES[0]); i++) {
		struct xkb_rule_names names = { .rules = "evdev", .model = "pc105",
			.layout = CASES[i].layout, .variant = CASES[i].variant };
		struct xkb_keymap *keymap = xkb_keymap_new_from_names(context, &names,
			XKB_KEYMAP_COMPILE_NO_FLAGS);
		if (!keymap) {
			fprintf(stderr, "no keymap for %s\n", names.layout);
			return 1;
		}
		struct xkb_state *state = xkb_state_new(keymap);
		for (int k = 0; k < 2 && CASES[i].held[k]; k++) {
			xkb_state_update_key(state, CASES[i].held[k], XKB_KEY_DOWN);
		}
		struct mac_key got = mac_key_for(state, CASES[i].key, COMMAND_ALT);
		if (got.code != CASES[i].code || got.letter != CASES[i].letter ||
				got.held != CASES[i].mods || strcmp(got.text, CASES[i].text)) {
			fprintf(stderr, "case %zu (%s): key %#x letter %#x held %u text \"%s\"\n",
				i, names.layout, got.code, got.letter, got.held, got.text);
			wrong++;
		}
		xkb_state_unref(state);
		xkb_keymap_unref(keymap);
	}
	xkb_context_unref(context);
	if (wrong) {
		return 1;
	}
	puts("keys: all fine");
	return 0;
}
