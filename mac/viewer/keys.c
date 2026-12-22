#include "keys.h"

#include <stdio.h>
#include <string.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "wire.h"

enum { LEFT_COMMAND = 0x37, LEFT_SHIFT = 0x38, LEFT_OPTION = 0x3a, LEFT_CONTROL = 0x3b,
	RIGHT_COMMAND = 0x36, RIGHT_SHIFT = 0x3c, RIGHT_OPTION = 0x3d, RIGHT_CONTROL = 0x3e };

/*
 * By meaning, not by place: someone with a French layout in qoo presses A to
 * type an A, wherever that key is, and has to get one. The host turns the
 * letter back into a key of the Mac's own layout where that matters.
 */
static const struct {
	xkb_keysym_t sym;
	uint16_t code;
} KEYS[] = {
	{ XKB_KEY_a, 0x00 }, { XKB_KEY_s, 0x01 }, { XKB_KEY_d, 0x02 },
	{ XKB_KEY_f, 0x03 }, { XKB_KEY_h, 0x04 }, { XKB_KEY_g, 0x05 },
	{ XKB_KEY_z, 0x06 }, { XKB_KEY_x, 0x07 }, { XKB_KEY_c, 0x08 },
	{ XKB_KEY_v, 0x09 }, { XKB_KEY_b, 0x0b }, { XKB_KEY_q, 0x0c },
	{ XKB_KEY_w, 0x0d }, { XKB_KEY_e, 0x0e }, { XKB_KEY_r, 0x0f },
	{ XKB_KEY_y, 0x10 }, { XKB_KEY_t, 0x11 }, { XKB_KEY_o, 0x1f },
	{ XKB_KEY_u, 0x20 }, { XKB_KEY_i, 0x22 }, { XKB_KEY_p, 0x23 },
	{ XKB_KEY_l, 0x25 }, { XKB_KEY_j, 0x26 }, { XKB_KEY_k, 0x28 },
	{ XKB_KEY_n, 0x2d }, { XKB_KEY_m, 0x2e },

	{ XKB_KEY_1, 0x12 }, { XKB_KEY_exclam, 0x12 },
	{ XKB_KEY_2, 0x13 }, { XKB_KEY_at, 0x13 },
	{ XKB_KEY_3, 0x14 }, { XKB_KEY_numbersign, 0x14 },
	{ XKB_KEY_4, 0x15 }, { XKB_KEY_dollar, 0x15 },
	{ XKB_KEY_5, 0x17 }, { XKB_KEY_percent, 0x17 },
	{ XKB_KEY_6, 0x16 }, { XKB_KEY_asciicircum, 0x16 },
	{ XKB_KEY_7, 0x1a }, { XKB_KEY_ampersand, 0x1a },
	{ XKB_KEY_8, 0x1c }, { XKB_KEY_asterisk, 0x1c },
	{ XKB_KEY_9, 0x19 }, { XKB_KEY_parenleft, 0x19 },
	{ XKB_KEY_0, 0x1d }, { XKB_KEY_parenright, 0x1d },
	{ XKB_KEY_equal, 0x18 }, { XKB_KEY_plus, 0x18 },
	{ XKB_KEY_minus, 0x1b }, { XKB_KEY_underscore, 0x1b },
	{ XKB_KEY_bracketright, 0x1e }, { XKB_KEY_braceright, 0x1e },
	{ XKB_KEY_bracketleft, 0x21 }, { XKB_KEY_braceleft, 0x21 },
	{ XKB_KEY_apostrophe, 0x27 }, { XKB_KEY_quotedbl, 0x27 },
	{ XKB_KEY_semicolon, 0x29 }, { XKB_KEY_colon, 0x29 },
	{ XKB_KEY_backslash, 0x2a }, { XKB_KEY_bar, 0x2a },
	{ XKB_KEY_comma, 0x2b }, { XKB_KEY_less, 0x2b },
	{ XKB_KEY_slash, 0x2c }, { XKB_KEY_question, 0x2c },
	{ XKB_KEY_period, 0x2f }, { XKB_KEY_greater, 0x2f },
	{ XKB_KEY_grave, 0x32 }, { XKB_KEY_asciitilde, 0x32 },
	{ XKB_KEY_space, 0x31 },

	{ XKB_KEY_Return, 0x24 }, { XKB_KEY_Tab, 0x30 },
	{ XKB_KEY_ISO_Left_Tab, 0x30 }, { XKB_KEY_BackSpace, 0x33 },
	{ XKB_KEY_Escape, 0x35 }, { XKB_KEY_Delete, 0x75 },
	{ XKB_KEY_Home, 0x73 }, { XKB_KEY_End, 0x77 },
	{ XKB_KEY_Page_Up, 0x74 }, { XKB_KEY_Page_Down, 0x79 },
	{ XKB_KEY_Left, 0x7b }, { XKB_KEY_Right, 0x7c },
	{ XKB_KEY_Down, 0x7d }, { XKB_KEY_Up, 0x7e },
	{ XKB_KEY_Insert, 0x72 }, { XKB_KEY_Help, 0x72 },
	{ XKB_KEY_Menu, 0x6e },
	{ XKB_KEY_F1, 0x7a }, { XKB_KEY_F2, 0x78 }, { XKB_KEY_F3, 0x63 },
	{ XKB_KEY_F4, 0x76 }, { XKB_KEY_F5, 0x60 }, { XKB_KEY_F6, 0x61 },
	{ XKB_KEY_F7, 0x62 }, { XKB_KEY_F8, 0x64 }, { XKB_KEY_F9, 0x65 },
	{ XKB_KEY_F10, 0x6d }, { XKB_KEY_F11, 0x67 }, { XKB_KEY_F12, 0x6f },
	{ XKB_KEY_F13, 0x69 }, { XKB_KEY_F14, 0x6b }, { XKB_KEY_F15, 0x71 },

	{ XKB_KEY_KP_0, 0x52 }, { XKB_KEY_KP_1, 0x53 }, { XKB_KEY_KP_2, 0x54 },
	{ XKB_KEY_KP_3, 0x55 }, { XKB_KEY_KP_4, 0x56 }, { XKB_KEY_KP_5, 0x57 },
	{ XKB_KEY_KP_6, 0x58 }, { XKB_KEY_KP_7, 0x59 }, { XKB_KEY_KP_8, 0x5b },
	{ XKB_KEY_KP_9, 0x5c }, { XKB_KEY_KP_Decimal, 0x41 },
	{ XKB_KEY_KP_Multiply, 0x43 }, { XKB_KEY_KP_Add, 0x45 },
	{ XKB_KEY_KP_Divide, 0x4b }, { XKB_KEY_KP_Enter, 0x4c },
	{ XKB_KEY_KP_Subtract, 0x4e }, { XKB_KEY_KP_Equal, 0x51 },
	{ XKB_KEY_KP_Home, 0x73 }, { XKB_KEY_KP_End, 0x77 },
	{ XKB_KEY_KP_Page_Up, 0x74 }, { XKB_KEY_KP_Page_Down, 0x79 },
	{ XKB_KEY_KP_Left, 0x7b }, { XKB_KEY_KP_Right, 0x7c },
	{ XKB_KEY_KP_Down, 0x7d }, { XKB_KEY_KP_Up, 0x7e },
	{ XKB_KEY_KP_Delete, 0x75 }, { XKB_KEY_KP_Insert, 0x72 },

	{ XKB_KEY_Shift_L, LEFT_SHIFT }, { XKB_KEY_Shift_R, RIGHT_SHIFT },
	{ XKB_KEY_Caps_Lock, 0x39 },
};

bool command_key_from_name(const char *name, enum command_key *key) {
	static const char *const names[] = { "alt", "super", "ctrl" };
	for (int i = 0; i < 3; i++) {
		if (!strcmp(name, names[i])) {
			*key = (enum command_key)i;
			return true;
		}
	}
	return false;
}

/*
 * Which key here is which there. Command goes on the chosen one; the other
 * two keep their meaning as far as they can.
 *
 *   command =   Ctrl      Alt       Super
 *   alt         control   command   option
 *   super       control   option    command
 *   ctrl        command   option    control
 */
static uint8_t meaning(enum command_key command, enum command_key here) {
	if (here == command) {
		return WIRE_COMMAND;
	}
	switch (here) {
	case COMMAND_ALT:
		return WIRE_OPTION;
	case COMMAND_SUPER:
		return command == COMMAND_ALT ? WIRE_OPTION : WIRE_CONTROL;
	default:
		return WIRE_CONTROL;
	}
}

static bool active(struct xkb_state *state, const char *name) {
	return xkb_state_mod_name_is_active(state, name, XKB_STATE_MODS_EFFECTIVE) > 0;
}

uint8_t mac_held(struct xkb_state *state, enum command_key command) {
	uint8_t held = 0;
	if (active(state, XKB_MOD_NAME_SHIFT)) {
		held |= WIRE_SHIFT;
	}
	if (active(state, XKB_MOD_NAME_CAPS)) {
		held |= WIRE_CAPS;
	}
	if (active(state, XKB_MOD_NAME_CTRL)) {
		held |= meaning(command, COMMAND_CTRL);
	}
	if (active(state, XKB_MOD_NAME_ALT)) {
		held |= meaning(command, COMMAND_ALT);
	}
	if (active(state, XKB_MOD_NAME_LOGO)) {
		held |= meaning(command, COMMAND_SUPER);
	}
	return held;
}

static uint16_t modifier_code(xkb_keysym_t sym, enum command_key command) {
	enum command_key here;
	bool right = false;
	switch (sym) {
	case XKB_KEY_Control_R: right = true; // fallthrough
	case XKB_KEY_Control_L: here = COMMAND_CTRL; break;
	case XKB_KEY_Alt_R: right = true; // fallthrough
	case XKB_KEY_Alt_L: here = COMMAND_ALT; break;
	case XKB_KEY_Super_R: right = true; // fallthrough
	case XKB_KEY_Super_L: here = COMMAND_SUPER; break;
	default: return WIRE_NO_KEY;
	}
	switch (meaning(command, here)) {
	case WIRE_COMMAND: return right ? RIGHT_COMMAND : LEFT_COMMAND;
	case WIRE_OPTION: return right ? RIGHT_OPTION : LEFT_OPTION;
	default: return right ? RIGHT_CONTROL : LEFT_CONTROL;
	}
}

uint8_t mac_modifier(uint16_t code) {
	switch (code) {
	case LEFT_SHIFT: case RIGHT_SHIFT: return WIRE_SHIFT;
	case LEFT_CONTROL: case RIGHT_CONTROL: return WIRE_CONTROL;
	case LEFT_OPTION: case RIGHT_OPTION: return WIRE_OPTION;
	case LEFT_COMMAND: case RIGHT_COMMAND: return WIRE_COMMAND;
	default: return 0;
	}
}

static uint16_t code_of(xkb_keysym_t sym) {
	xkb_keysym_t plain = xkb_keysym_to_lower(sym);
	for (size_t i = 0; i < sizeof(KEYS) / sizeof(KEYS[0]); i++) {
		if (KEYS[i].sym == sym || KEYS[i].sym == plain) {
			return KEYS[i].code;
		}
	}
	return WIRE_NO_KEY;
}

/* What a key says with nothing held, in one of the keyboard's layouts. */
static xkb_keysym_t printed(struct xkb_keymap *keymap, xkb_keycode_t key,
		xkb_layout_index_t layout) {
	const xkb_keysym_t *syms;
	int count = xkb_keymap_key_get_syms_by_level(keymap, key, layout, 0, &syms);
	return count == 1 ? syms[0] : XKB_KEY_NoSymbol;
}

/* Someone who writes Russian copies with the key that has a C on it too: in
 * another of their layouts, or where it is on an American keyboard. */
static uint16_t code_elsewhere(struct xkb_keymap *keymap, xkb_keycode_t key) {
	static const struct {
		xkb_keycode_t first;
		const char *letters;
	} rows[] = { { 24, "qwertyuiop" }, { 38, "asdfghjkl" }, { 52, "zxcvbnm" } };
	xkb_layout_index_t layouts = xkb_keymap_num_layouts_for_key(keymap, key);
	for (xkb_layout_index_t i = 0; i < layouts; i++) {
		uint16_t code = code_of(printed(keymap, key, i));
		if (code != WIRE_NO_KEY) {
			return code;
		}
	}
	for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
		if (key >= rows[i].first && key < rows[i].first + strlen(rows[i].letters)) {
			return code_of((xkb_keysym_t)rows[i].letters[key - rows[i].first]);
		}
	}
	return WIRE_NO_KEY;
}

static uint32_t letter_of(xkb_keysym_t sym) {
	uint32_t letter = xkb_keysym_to_utf32(sym);
	bool keypad = sym >= XKB_KEY_KP_Space && sym <= XKB_KEY_KP_9;
	return letter >= 0x20 && letter != 0x7f && !keypad ? letter : 0;
}

struct mac_key mac_key_for(struct xkb_state *state, xkb_keycode_t key,
		enum command_key command) {
	struct mac_key out = { .code = WIRE_NO_KEY, .held = mac_held(state, command) };
	struct xkb_keymap *keymap = xkb_state_get_keymap(state);
	xkb_keysym_t sym = xkb_state_key_get_one_sym(state, key);
	uint16_t modifier = modifier_code(sym, command);
	if (modifier != WIRE_NO_KEY) {
		out.code = modifier;
		return out;
	}
	out.code = code_of(sym);
	out.letter = letter_of(xkb_keysym_to_lower(printed(keymap, key,
		xkb_state_key_get_layout(state, key))));
	/* (From the symbol, not from the state, which would make a control
	 * character of a letter with Ctrl.) */
	uint32_t types = xkb_keysym_to_utf32(sym);
	if (out.held & (WIRE_CONTROL | WIRE_OPTION | WIRE_COMMAND)) {
		if (out.code == WIRE_NO_KEY) {
			out.code = code_elsewhere(keymap, key);
		}
	} else if (types >= 0x20 && types != 0x7f) {
		xkb_keysym_to_utf8(sym, out.text, sizeof(out.text));
	}
	return out;
}
