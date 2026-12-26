/*
 * The Mac's apps in the launcher here: a .desktop file and an icon for each,
 * where every launcher looks for them ($XDG_DATA_HOME or ~/.local/share).
 */
#ifndef QOO_MAC_LAUNCHER_H
#define QOO_MAC_LAUNCHER_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

/* How qoo-mac is to be started for this Mac: what goes before the app. */
struct launcher {
	const char *mac;          // as it was given
	const char *const *words; // options and the Mac, NULL at the end
};

/* The same Mac and app as in the entry name, and the Mac's window number. */
bool launcher_window_tag(char *to, size_t size, const struct launcher *launcher,
	const char *bundle, uint32_t number);
/* Can there be entries for this Mac at all? Says why not. */
bool launcher_possible(const struct launcher *launcher, FILE *err);
/* Hold this directory open across a change to the entries. Close it to unlock. */
int launcher_lock(bool create, FILE *err);
/* `icon`: PNG, or NULL. False: this app has a name or an id no entry can have,
 * or (after a word about it) it could not be written. */
bool launcher_add(const struct launcher *launcher, const char *bundle, const char *name,
	const uint8_t *icon, size_t size, FILE *err);
/* One for the Mac itself, that shows whatever it shares. (With it, qoo-mac puts
 * the Mac's apps beside it each time it is connected.) */
bool launcher_add_mac(const struct launcher *launcher, const char *label, FILE *err);
bool launcher_has_mac(const char *mac);
bool launcher_drop_mac(const char *mac); // (true: there was one)
/* Take away the entries of this Mac's apps, but for those `keep` says yes to (NULL:
 * all). Returns how many went. */
int launcher_sweep(const char *mac, bool (*keep)(void *data, const char *bundle),
	void *data);

#endif
