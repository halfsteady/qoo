/*
 * What is playing, and telling it to go on, to stop or to play the next one.
 *
 * Programs that play something say so on the session bus, all in the same way (MPRIS):
 * music players, and browsers with a film in them. It is the bus that notifications come
 * from (notify.c), and the same connection; one of a container's is listened to as well.
 *
 * Keys are for the one that is playing. If several are, that is the one that began last,
 * and if none is, the one that something was last done with.
 */
#include <stdlib.h>
#include <string.h>

#include "sound.h"

#ifdef HAVE_SDBUS
#include <systemd/sd-bus.h>

#define PLAYERS "org.mpris.MediaPlayer2" // (and a dot, and a name of its own)
#define PLAYER_AT "/org/mpris/MediaPlayer2"
#define PLAYER_OF PLAYERS ".Player"
#define BUS "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus"
#define PROPERTIES "org.freedesktop.DBus.Properties"
#define MOST 32 // (a program that is on the bus under more names than that is up to something)

struct bus {
	struct wl_list link;
	struct qoo_server *server;
	sd_bus *bus;
	struct wl_event_source *source;
	bool foreign_pids;
};

struct player {
	struct wl_list link;
	struct bus *bus;
	char at[256], owner[64]; // the name it goes by, and the connection that is
	struct qoo_player is;
	bool controlled, stopped; // it can be told what to do; it has nothing on
	uint64_t since;           // when something was last done with it, in order
};

static struct wl_list buses, players;
static uint32_t last_id;
static uint64_t order;

static struct player *player_at(struct bus *bus, const char *name, bool owner) {
	struct player *player;
	wl_list_for_each(player, &players, link) {
		if (player->bus == bus && !strcmp(owner ? player->owner : player->at, name)) {
			return player;
		}
	}
	return NULL;
}

/* (An answer can come after the one that was asked has gone.) */
static struct player *player_by_id(uint32_t id) {
	struct player *player;
	wl_list_for_each(player, &players, link) {
		if (player->is.id == id) {
			return player;
		}
	}
	return NULL;
}

/* Is the next value, in its wrapping, of the kind it should be? If not it is passed over. */
static bool is_a(sd_bus_message *m, const char *kind) {
	const char *is = NULL;
	char type = 0;
	if (sd_bus_message_peek_type(m, &type, &is) > 0 && type == 'v' && is && !strcmp(is, kind)) {
		return true;
	}
	sd_bus_message_skip(m, "v");
	return false;
}

static bool value(sd_bus_message *m, const char *kind, void *to) {
	return is_a(m, kind) && sd_bus_message_read(m, "v", kind, to) > 0;
}

static void yes_or_no(sd_bus_message *m, bool *to) {
	int is = 0;
	if (value(m, "b", &is)) *to = is;
}

static void read_artists(sd_bus_message *m, struct player *player) {
	char *to = player->is.artist;
	const size_t size = sizeof(player->is.artist);
	const char *text;
	sd_bus_message_enter_container(m, 'v', "as");
	sd_bus_message_enter_container(m, 'a', "s");
	while (sd_bus_message_read(m, "s", &text) > 0) {
		size_t n = strlen(to);
		qoo_text_copy(to + n, size - n, n && text[0] ? ", " : "");
		n = strlen(to);
		qoo_text_copy(to + n, size - n, text);
	}
	sd_bus_message_exit_container(m);
	sd_bus_message_exit_container(m);
}

/* What is on. All of it comes at once: what is not said is not so any more. */
static void read_metadata(sd_bus_message *m, struct player *player) {
	const char *key, *text;
	player->is.title[0] = player->is.artist[0] = '\0';
	if (!is_a(m, "a{sv}")) {
		return;
	}
	sd_bus_message_enter_container(m, 'v', "a{sv}");
	sd_bus_message_enter_container(m, 'a', "{sv}");
	while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
		if (sd_bus_message_read(m, "s", &key) <= 0) break;
		if (!strcmp(key, "xesam:title")) {
			if (value(m, "s", &text)) {
				qoo_text_copy(player->is.title, sizeof(player->is.title), text);
			}
		} else if (!strcmp(key, "xesam:artist")) {
			if (is_a(m, "as")) {
				read_artists(m, player);
			}
		} else {
			sd_bus_message_skip(m, "v");
		}
		sd_bus_message_exit_container(m);
	}
	sd_bus_message_exit_container(m);
	sd_bus_message_exit_container(m);
}

/* What it says of itself: all of it, or what is different. */
static void read_player(sd_bus_message *m, struct player *player) {
	struct qoo_player was = player->is;
	bool had = player->controlled, had_stopped = player->stopped;
	const char *key, *text;
	if (sd_bus_message_enter_container(m, 'a', "{sv}") <= 0) {
		return;
	}
	while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
		if (sd_bus_message_read(m, "s", &key) <= 0) break;
		if (!strcmp(key, "PlaybackStatus")) {
			if (value(m, "s", &text)) {
				player->is.playing = !strcmp(text, "Playing");
				player->stopped = !strcmp(text, "Stopped");
			}
		} else if (!strcmp(key, "Metadata")) {
			read_metadata(m, player);
		} else if (!strcmp(key, "Identity")) {
			if (value(m, "s", &text)) {
				qoo_text_copy(player->is.name, sizeof(player->is.name), text);
			}
		} else if (!strcmp(key, "CanGoNext")) {
			yes_or_no(m, &player->is.can[QOO_MEDIA_NEXT]);
		} else if (!strcmp(key, "CanGoPrevious")) {
			yes_or_no(m, &player->is.can[QOO_MEDIA_PREVIOUS]);
		} else if (!strcmp(key, "CanPlay")) {
			yes_or_no(m, &player->is.can[QOO_MEDIA_PLAY]);
		} else if (!strcmp(key, "CanPause")) {
			yes_or_no(m, &player->is.can[QOO_MEDIA_PAUSE]);
		} else if (!strcmp(key, "CanControl")) {
			yes_or_no(m, &player->controlled);
		} else {
			sd_bus_message_skip(m, "v");
		}
		sd_bus_message_exit_container(m);
	}
	sd_bus_message_exit_container(m);
	bool *can = player->is.can;
	can[QOO_MEDIA_STOP] = player->controlled;
	can[QOO_MEDIA_TOGGLE] = can[QOO_MEDIA_PLAY] || can[QOO_MEDIA_PAUSE];
	if (player->is.playing != was.playing) {
		player->since = ++order;
	}
	if (memcmp(&was, &player->is, sizeof(was)) || had != player->controlled ||
			had_stopped != player->stopped) {
		qoo_media_changed(player->bus->server);
	}
}

static int heard_player(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct player *player = player_by_id((uint32_t)(uintptr_t)data);
	if (player && !sd_bus_message_is_method_error(m, NULL)) {
		read_player(m, player);
	}
	return 0;
}

static int heard_pid(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct player *player = player_by_id((uint32_t)(uintptr_t)data);
	uint32_t pid;
	if (player && !sd_bus_message_is_method_error(m, NULL) &&
			sd_bus_message_read(m, "u", &pid) > 0) {
		player->is.pid = (int32_t)pid;
		qoo_media_changed(player->bus->server);
	}
	return 0;
}

static void ask_player(struct player *player, const char *about) {
	sd_bus_call_method_async(player->bus->bus, NULL, player->owner, PLAYER_AT, PROPERTIES,
		"GetAll", heard_player, (void *)(uintptr_t)player->is.id, "s", about);
}

static void player_gone(struct player *player) {
	wl_list_remove(&player->link);
	free(player);
}

/* That name is this connection's now ("": nobody's). */
static void player_owned(struct bus *bus, const char *name, const char *owner) {
	struct player *player = player_at(bus, name, false);
	/* (playerctld is none itself. It repeats what the others say.) */
	if (!strcmp(name, PLAYERS ".playerctld") || (!player && !owner[0]) ||
			(player && !strcmp(player->owner, owner))) {
		return;
	}
	bool had = player != NULL;
	if (player) {
		player_gone(player);
	}
	/* (Some go by two names. They are one all the same.) */
	player = owner[0] && !player_at(bus, owner, true) && wl_list_length(&players) < MOST ?
		calloc(1, sizeof(*player)) : NULL;
	if (player) {
		player->bus = bus;
		player->is.id = ++last_id;
		player->controlled = player->stopped = true; // (until it says otherwise)
		qoo_text_copy(player->at, sizeof(player->at), name);
		qoo_text_copy(player->owner, sizeof(player->owner), owner);
		/* (Until it says what it is called: "firefox.instance_1_84" is firefox.) */
		const char *called = name + strlen(PLAYERS ".");
		snprintf(player->is.name, sizeof(player->is.name), "%.*s",
			(int)strcspn(called, "."), called);
		wl_list_insert(players.prev, &player->link);
		ask_player(player, PLAYERS);
		ask_player(player, PLAYER_OF);
		if (!bus->foreign_pids) {
			sd_bus_call_method_async(bus->bus, NULL, BUS, "GetConnectionUnixProcessID",
				heard_pid, (void *)(uintptr_t)player->is.id, "s", owner);
		}
	}
	if (had) qoo_media_changed(bus->server);
}

static struct bus *bus_of(sd_bus *of) {
	struct bus *bus;
	wl_list_for_each(bus, &buses, link) {
		if (bus->bus == of) {
			return bus;
		}
	}
	return NULL;
}

static bool is_player(const char *name) {
	return !strncmp(name, PLAYERS ".", strlen(PLAYERS "."));
}

static int heard_owner(sd_bus_message *m, void *data, sd_bus_error *e) {
	const char *name, *was, *now;
	struct bus *bus = data;
	if (sd_bus_message_read(m, "sss", &name, &was, &now) > 0 && is_player(name)) {
		player_owned(bus, name, now);
	}
	return 0;
}

static int heard_changed(sd_bus_message *m, void *data, sd_bus_error *e) {
	const char *of, *from = sd_bus_message_get_sender(m), *name;
	struct bus *bus = data;
	if (!from || sd_bus_message_read(m, "s", &of) <= 0 ||
			(strcmp(of, PLAYER_OF) && strcmp(of, PLAYERS))) {
		return 0;
	}
	struct player *player = player_at(bus, from, true);
	if (player) {
		read_player(m, player);
		if (sd_bus_message_enter_container(m, 'a', "s") > 0 &&
				sd_bus_message_read(m, "s", &name) > 0) {
			ask_player(player, of); // (something is different, and it does not say how)
		}
	}
	return 0;
}

struct named { // whose name is that? (Freed with the answer.)
	sd_bus *bus;
	char name[256];
};

static int heard_whose(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct named *named = data;
	struct bus *bus = bus_of(named->bus);
	const char *owner;
	if (bus && !sd_bus_message_is_method_error(m, NULL) &&
			sd_bus_message_read(m, "s", &owner) > 0) {
		player_owned(bus, named->name, owner);
	}
	return 0;
}

static int heard_names(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct bus *bus = data;
	const char *name;
	if (sd_bus_message_is_method_error(m, NULL) ||
			sd_bus_message_enter_container(m, 'a', "s") <= 0) {
		return 0;
	}
	for (int n = 0; n < MOST && sd_bus_message_read(m, "s", &name) > 0;) {
		struct named *named = is_player(name) ? calloc(1, sizeof(*named)) : NULL;
		sd_bus_slot *slot = NULL;
		if (!named) continue;
		n++;
		named->bus = bus->bus;
		qoo_text_copy(named->name, sizeof(named->name), name);
		if (sd_bus_call_method_async(bus->bus, &slot, BUS, "GetNameOwner", heard_whose, named,
				"s", name) < 0) {
			free(named);
			continue;
		}
		sd_bus_slot_set_destroy_callback(slot, free);
		sd_bus_slot_set_floating(slot, 1);
		sd_bus_slot_unref(slot);
	}
	return 0;
}

/* (From notify.c, which has opened it and goes on reading it.) */
void qoo_media_bus(struct qoo_server *server, sd_bus *on, struct wl_event_source *source,
		bool foreign_pids) {
	if (!buses.next) {
		wl_list_init(&buses);
		wl_list_init(&players);
	}
	struct bus *bus = calloc(1, sizeof(*bus));
	bus->server = server;
	bus->bus = on;
	bus->source = source;
	bus->foreign_pids = foreign_pids;
	wl_list_insert(&buses, &bus->link);
	sd_bus_add_match_async(on, NULL, "type='signal',sender='org.freedesktop.DBus',"
		"interface='org.freedesktop.DBus',member='NameOwnerChanged',"
		"arg0namespace='" PLAYERS "'", heard_owner, NULL, bus);
	sd_bus_add_match_async(on, NULL, "type='signal',interface='" PROPERTIES "',"
		"member='PropertiesChanged',path='" PLAYER_AT "'", heard_changed, NULL, bus);
	sd_bus_call_method_async(on, NULL, BUS, "ListNames", heard_names, bus, NULL);
}

void qoo_media_bus_gone(sd_bus *of) {
	struct bus *bus = buses.next ? bus_of(of) : NULL;
	struct player *player, *next;
	if (!bus) {
		return;
	}
	bool any = false;
	wl_list_for_each_safe(player, next, &players, link) {
		if (player->bus == bus) {
			player_gone(player);
			any = true;
		}
	}
	struct qoo_server *server = bus->server;
	wl_list_remove(&bus->link);
	free(bus);
	if (any) qoo_media_changed(server);
}

/* ---- for the rest of qoo ----------------------------------------------------- */

static bool before(const struct player *a, const struct player *b) {
	return a->is.playing != b->is.playing ? a->is.playing : a->since > b->since;
}

/* The ones that have something on, or could go on. */
int qoo_media_players(struct qoo_player out[QOO_PLAYERS]) {
	const struct player *in[MOST], *player;
	int n = 0;
	if (!players.next) {
		return 0;
	}
	wl_list_for_each(player, &players, link) {
		if (!player->controlled || (player->stopped && !player->is.can[QOO_MEDIA_PLAY])) {
			continue;
		}
		int at = n++;
		for (; at > 0 && before(player, in[at - 1]); at--) {
			in[at] = in[at - 1];
		}
		in[at] = player;
	}
	n = n < QOO_PLAYERS ? n : QOO_PLAYERS;
	for (int i = 0; i < n; i++) {
		out[i] = in[i]->is;
	}
	return n;
}

/* False if there is nobody to do it. (That it is told is all: what it does, it says.) */
bool qoo_media_do(uint32_t id, enum qoo_media_do what) {
	static const char *const says[QOO_MEDIA_DOES] = {"PlayPause", "Play", "Pause", "Stop",
		"Next", "Previous"};
	struct qoo_player first[QOO_PLAYERS];
	if (!id && qoo_media_players(first)) {
		id = first[0].id;
	}
	struct player *player = id && players.next ? player_by_id(id) : NULL;
	sd_bus_message *m = NULL;
	if (!player) {
		return false;
	}
	if (sd_bus_message_new_method_call(player->bus->bus, &m, player->owner, PLAYER_AT,
			PLAYER_OF, says[what]) >= 0) {
		sd_bus_message_set_expect_reply(m, 0);
		sd_bus_message_set_auto_start(m, 0);
		sd_bus_send(player->bus->bus, m, NULL);
		sd_bus_message_unref(m);
		player->since = ++order;
		/* (What does not go out at once goes when there is room.) */
		wl_event_source_fd_update(player->bus->source, WL_EVENT_READABLE | WL_EVENT_WRITABLE);
	}
	return true;
}
#else
int qoo_media_players(struct qoo_player out[QOO_PLAYERS]) {
	return 0;
}

bool qoo_media_do(uint32_t id, enum qoo_media_do what) {
	return false;
}
#endif
