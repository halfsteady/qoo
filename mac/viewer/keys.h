/* From what a key means here to the key that means it on a Mac. */
#ifndef QOO_MAC_KEYS_H
#define QOO_MAC_KEYS_H

#include <stdbool.h>
#include <stdint.h>
#include <xkbcommon/xkbcommon.h>

/* The key to the left of the space bar that shortcuts are made with. */
enum command_key { COMMAND_ALT, COMMAND_SUPER, COMMAND_CTRL };
bool command_key_from_name(const char *name, enum command_key *key);

struct mac_key {
	uint16_t code;   // kVK_*, as on an American keyboard; WIRE_NO_KEY: none
	uint32_t letter; // what is printed on it here, small; 0: nothing
	uint8_t held;    // enum wire_held, this key not counted
	char text[32];   // what it types; nothing with Control, Option or Command
};
struct mac_key mac_key_for(struct xkb_state *state, xkb_keycode_t key,
	enum command_key command);
/* What of `enum wire_held` the key with this code holds. 0: it is no such key.
 * (Caps Lock is a light that is on or off, not something held.) */
uint8_t mac_modifier(uint16_t code);
/* The modifiers alone, for the host to check its own idea of them with. */
uint8_t mac_held(struct xkb_state *state, enum command_key command);

#endif
