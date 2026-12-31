/*
 * The machine's sound: how loud it is, where it comes out, and what is playing.
 *
 * pulse.c speaks with the sound server, media.c with the programs that play something,
 * and sound.c has what is left: the keys, who may, and what is shown of it. The last one
 * knows nothing of how the first two find out.
 */
#ifndef QOO_SOUND_H
#define QOO_SOUND_H

#include <cairo.h>

#include "qoo.h"

/* What the machine is heard by, and what it hears by. */
enum qoo_sound_side { QOO_SPEAKER, QOO_MICROPHONE, QOO_SOUND_SIDES };

struct qoo_sound_device {
	uint32_t id;
	char name[256]; // for programs,
	char label[128]; // and for people
	int level;      // in percent, as everybody's volume controls count
	bool muted;
	bool chosen;    // the one that is in use
};
#define QOO_SOUND_DEVICES 16

/*
 * pulse.c: a client of the sound server. Nothing in it waits for an answer. What was
 * asked for counts at once, as far as anybody here can see, and what the server says after
 * that puts it right.
 */
void qoo_pulse_init(struct qoo_server *server);
void qoo_pulse_finish(void);
void qoo_pulse_try(void); // somebody wants it now: do not wait to look for it again
bool qoo_pulse_device(enum qoo_sound_side side, struct qoo_sound_device *device);
int qoo_pulse_devices(enum qoo_sound_side side, struct qoo_sound_device devices[QOO_SOUND_DEVICES]);
void qoo_pulse_set_level(enum qoo_sound_side side, int level);
void qoo_pulse_set_muted(enum qoo_sound_side side, bool muted);
void qoo_pulse_choose(enum qoo_sound_side side, uint32_t id);

/* media.c: the programs that play something, and say so (MPRIS) */
enum qoo_media_do { QOO_MEDIA_TOGGLE, QOO_MEDIA_PLAY, QOO_MEDIA_PAUSE, QOO_MEDIA_STOP,
	QOO_MEDIA_NEXT, QOO_MEDIA_PREVIOUS, QOO_MEDIA_DOES };
struct qoo_player {
	uint32_t id;
	char name[64];              // of the program
	char title[200], artist[120];
	bool playing;
	bool can[QOO_MEDIA_DOES];
	int32_t pid;                // 0: not known, or not one of this machine's
};
#define QOO_PLAYERS 8
int qoo_media_players(struct qoo_player players[QOO_PLAYERS]); // the one that keys are for is first
bool qoo_media_do(uint32_t id, enum qoo_media_do what); // (0: the one that keys are for)

#ifdef HAVE_SDBUS
struct sd_bus;
void qoo_media_bus(struct qoo_server *server, struct sd_bus *bus,
	struct wl_event_source *source, bool foreign_pids);
void qoo_media_bus_gone(struct sd_bus *bus);
#endif

/* sound.c, told by the two above that something is different */
void qoo_sound_changed(struct qoo_server *server);
void qoo_media_changed(struct qoo_server *server);

/* sound.c, for the rest of qoo: may they change it; and what the bar shows */
bool qoo_sound_may(struct qoo_cursor *cursor);
bool qoo_sound_now(int *level, bool *muted);
bool qoo_sound_step(struct qoo_cursor *by, int steps);
void qoo_sound_describe(FILE *out);
const char *qoo_sound_command(const char *cmd, char *rest);

/* level.c: how loud it is now, over everything on one screen for a moment */
enum qoo_level_of { QOO_LEVEL_SPEAKER, QOO_LEVEL_MICROPHONE, QOO_LEVEL_BRIGHTNESS };
void qoo_level_show(struct qoo_output *output, enum qoo_level_of what, int percent, bool off,
	const char *instead);
void qoo_level_follow(enum qoo_level_of what, int percent, bool off);
void qoo_level_describe(FILE *out);
void qoo_level_finish(void);
void qoo_draw_speaker(cairo_t *cr, double x, double y, double size, int level, bool muted,
	const float color[4]);
void qoo_draw_microphone(cairo_t *cr, double x, double y, double size, bool muted,
	const float color[4]);

#endif
