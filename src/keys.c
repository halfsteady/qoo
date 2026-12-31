/*
 * What a key means: which letter or digit a shortcut goes by, whatever the
 * keyboard writes with.
 */
#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "qoo.h"

static xkb_keysym_t sym_at(struct xkb_keymap *keymap, xkb_keycode_t code,
		xkb_layout_index_t layout, xkb_level_index_t level) {
	const xkb_keysym_t *syms;
	return xkb_keymap_key_get_syms_by_level(keymap, code, layout, level, &syms) > 0 ?
		syms[0] : XKB_KEY_NoSymbol;
}

/* Does that layout write with our letters? (Not by any one key: Greek has a semicolon
 * where the Q is, and Hebrew a comma.) */
bool qoo_writes_latin(struct xkb_keymap *keymap, xkb_layout_index_t layout) {
	static const uint8_t rows[][2] = {{KEY_Q, KEY_P}, {KEY_A, KEY_L}, {KEY_Z, KEY_M}};
	int letters = 0;
	for (int row = 0; row < 3; row++) {
		for (xkb_keycode_t code = rows[row][0]; code <= rows[row][1]; code++) {
			xkb_keysym_t sym = sym_at(keymap, code + 8, layout, 0);
			letters += sym >= XKB_KEY_a && sym <= XKB_KEY_z;
		}
	}
	return letters > 13;
}

static struct xkb_keymap *plain_keymap(void) {
	static struct xkb_keymap *plain;
	static bool tried;
	if (!tried) {
		tried = true;
		struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
		struct xkb_rule_names us = {.layout = "us"};
		plain = context ? xkb_keymap_new_from_names(context, &us,
			XKB_KEYMAP_COMPILE_NO_FLAGS) : NULL;
		xkb_context_unref(context);
	}
	return plain;
}

/* What shortcuts call this key: what is on it without Shift, in the layout that is in use.
 * If that does not write with our letters (Greek, Russian, Hebrew), it is what the key is
 * in another of this keyboard's layouts that does, or else on an American one. */
xkb_keysym_t qoo_key_sym(struct wlr_keyboard *kb, uint32_t keycode) {
	xkb_keycode_t code = keycode + 8;
	xkb_layout_index_t layout = xkb_state_key_get_layout(kb->xkb_state, code);
	xkb_keysym_t sym = layout == XKB_LAYOUT_INVALID ? XKB_KEY_NoSymbol :
		sym_at(kb->keymap, code, layout, 0);
	if (sym == XKB_KEY_NoSymbol || keycode > KEY_SPACE || (sym >= 0xfe00 && sym <= 0xffff) ||
			qoo_writes_latin(kb->keymap, layout)) {
		return sym; // (past the space bar no key has letters, nor do Enter and the like)
	}
	xkb_layout_index_t layouts = xkb_keymap_num_layouts_for_key(kb->keymap, code);
	for (xkb_layout_index_t i = 0; i < layouts; i++) {
		if (qoo_writes_latin(kb->keymap, i)) {
			return sym_at(kb->keymap, code, i, 0);
		}
	}
	xkb_keysym_t plain = plain_keymap() ? sym_at(plain_keymap(), code, 0, 0) : XKB_KEY_NoSymbol;
	return plain != XKB_KEY_NoSymbol ? plain : sym;
}

/* Which of its layouts an app is told of, while Ctrl or Command is held. An app looks for its
 * shortcuts among the letters it is told, and not all of them know what to do about a Greek
 * one. So there it is the layout that has ours, as on a Mac; if the keyboard has none, the
 * one that is in use. */
uint32_t qoo_key_group(struct wlr_keyboard *kb) {
	uint32_t now = kb->modifiers.group;
	if (!kb->keymap || qoo_writes_latin(kb->keymap, now)) {
		return now;
	}
	xkb_layout_index_t layouts = xkb_keymap_num_layouts(kb->keymap);
	for (xkb_layout_index_t i = 0; i < layouts; i++) {
		if (qoo_writes_latin(kb->keymap, i)) {
			return i;
		}
	}
	return now;
}

/* The digit on it, also where that takes Shift (as in France). -1: there is none. */
int qoo_key_digit(struct wlr_keyboard *kb, uint32_t keycode) {
	xkb_keysym_t sym = qoo_key_sym(kb, keycode);
	if (keycode >= KEY_1 && keycode <= KEY_0 && (sym < XKB_KEY_0 || sym > XKB_KEY_9)) {
		sym = sym_at(kb->keymap, keycode + 8,
			xkb_state_key_get_layout(kb->xkb_state, keycode + 8), 1);
	}
	return sym >= XKB_KEY_0 && sym <= XKB_KEY_9 ? (int)(sym - XKB_KEY_0) : -1;
}
