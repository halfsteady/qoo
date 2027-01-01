/*
 * The sound server, by PulseAudio's own protocol: what PipeWire answers to as well
 * (pipewire-pulse), and so what a machine with sound has.
 *
 * It is spoken here, over its socket, rather than by a library or a program. libpulse
 * would bring a dozen others into the bundle for the ten commands that are needed; and
 * wpctl is a process for every step of a key that is held down, and never says that
 * somebody else has changed something. The part that is used has been the same since 2007
 * (version 12 of the protocol, which is what qoo says it speaks), and a server that knows
 * only a newer one is as good as none.
 *
 * Nothing here waits. What is sent and not taken yet is kept; a question that is not
 * answered within a few seconds means that the server hangs: then there is no sound, as
 * far as qoo is concerned, until one answers again. Nobody is asked over and over how loud
 * it is: the server says when anything changes.
 */
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include "sound.h"

enum {
	/* What is said, by number. */
	SAY_ERROR = 0, SAY_REPLY = 2, SAY_AUTH = 8, SAY_NAME = 9, SAY_SERVER = 20,
	SAY_SINKS = 22, SAY_SOURCES = 24, SAY_SUBSCRIBE = 35,
	SAY_SINK_VOLUME = 36, SAY_SOURCE_VOLUME = 38, SAY_SINK_MUTE = 39, SAY_SOURCE_MUTE = 40,
	SAY_DEFAULT_SINK = 44, SAY_DEFAULT_SOURCE = 45, SAY_EVENT = 66,

	VERSION = 12, COOKIE = 256,
	HEAD = 20, // bytes before each message: how long it is, and four more numbers
	FULL = 0x10000, // 100 %
	CHANNELS = 32,

	MOST_IN = 1024 * 1024, MOST_OUT = 64 * 1024, // more than that, and something is wrong
	ANSWER_MS = 5000, RETRY_MS = 1000, RETRY_MOST_MS = 60000,
};
#define NONE UINT32_MAX

/* What there is to ask about, and to be told of. */
enum about { OUTPUTS, INPUTS, SERVER, ABOUTS };

struct device {
	struct qoo_sound_device seen;
	int channels;
	uint32_t volume[CHANNELS]; // last nonzero levels, for the balance
};

/* What somebody wants of the device in use, until the server has done it. */
struct want {
	uint32_t id;
	bool level, mute;         // not said to the server yet,
	bool saying_level, saying_mute; // and said, but not answered
	int to;
	bool muted;
};

struct question { // that has not been answered
	uint32_t tag;
	int what;     // SAY_...
	enum qoo_sound_side side;
	uint32_t at;
};

static struct {
	struct qoo_server *server;
	int fd; // -1: there is none
	struct wl_event_source *source, *timer;
	bool ready;     // it has let us in
	int retry_ms;
	char *in, *out;
	size_t have, room, waiting, out_room;
	uint32_t tag;
	struct question questions[32];
	int nquestions;
	bool stale[ABOUTS], asking[ABOUTS];
	bool told[ABOUTS]; // it has been heard of at all
	struct device devices[QOO_SOUND_SIDES][QOO_SOUND_DEVICES];
	int count[QOO_SOUND_SIDES];
	char chosen[QOO_SOUND_SIDES][256];
	struct want want[QOO_SOUND_SIDES];
	bool news; // that nobody has been told of
	uint32_t news_since;
} pulse = {.fd = -1};

static void pulse_go_on(void);
static void say_want(enum qoo_sound_side side);

/* ---- what goes back and forth --------------------------------------------- */

static uint32_t read_u32(const void *from) {
	const unsigned char *p = from;
	return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static void write_u32(void *to, uint32_t n) {
	unsigned char *p = to;
	p[0] = (unsigned char)(n >> 24);
	p[1] = (unsigned char)(n >> 16);
	p[2] = (unsigned char)(n >> 8);
	p[3] = (unsigned char)n;
}

/* A message, one value after another: each has a letter before it that says what it is. */
struct reader {
	const char *at, *end;
	bool bad; // it is not what was expected: nothing more is read
};

static const char *take(struct reader *r, size_t bytes) {
	const char *here = r->at;
	if (r->bad || (size_t)(r->end - r->at) < bytes) {
		r->bad = true;
		return NULL;
	}
	r->at += bytes;
	return here;
}

static bool take_kind(struct reader *r, char kind) {
	const char *is = take(r, 1);
	r->bad = r->bad || *is != kind;
	return !r->bad;
}

static uint32_t take_u32(struct reader *r) {
	const char *n = take_kind(r, 'L') ? take(r, 4) : NULL;
	return n ? read_u32(n) : 0;
}

/* (Sound servers have words that are not there, too: those are "".) */
static const char *take_text(struct reader *r) {
	const char *kind = take(r, 1);
	if (!kind || *kind == 'N') {
		return "";
	} else if (*kind != 't') {
		r->bad = true;
		return "";
	}
	const char *end = memchr(r->at, '\0', (size_t)(r->end - r->at)), *text = r->at;
	if (!end) {
		r->bad = true;
		return "";
	}
	r->at = end + 1;
	return text;
}

static bool take_bool(struct reader *r) {
	const char *kind = take(r, 1);
	r->bad = r->bad || (*kind != '1' && *kind != '0');
	return !r->bad && *kind == '1';
}

struct writer {
	char bytes[1024];
	size_t n;
};

static void put(struct writer *w, char kind, const void *bytes, size_t n) {
	if (w->n + 1 + n <= sizeof(w->bytes)) { // (all of what is sent is much shorter)
		w->bytes[w->n++] = kind;
		memcpy(w->bytes + w->n, bytes, n);
		w->n += n;
	}
}

static void put_u32(struct writer *w, uint32_t n) {
	char bytes[4];
	write_u32(bytes, n);
	put(w, 'L', bytes, sizeof(bytes));
}

static void put_text(struct writer *w, const char *text) {
	put(w, text ? 't' : 'N', text ? text : "", text ? strlen(text) + 1 : 0);
}

static void pulse_close(void) {
	bool had = pulse.told[OUTPUTS] || pulse.told[INPUTS];
	if (pulse.source) wl_event_source_remove(pulse.source);
	if (pulse.fd >= 0) close(pulse.fd);
	free(pulse.in);
	free(pulse.out);
	pulse.source = NULL;
	pulse.fd = -1;
	pulse.in = pulse.out = NULL;
	pulse.have = pulse.room = pulse.waiting = pulse.out_room = 0;
	pulse.ready = pulse.news = false;
	pulse.nquestions = 0;
	memset(pulse.stale, 0, sizeof(pulse.stale));
	memset(pulse.asking, 0, sizeof(pulse.asking));
	memset(pulse.told, 0, sizeof(pulse.told));
	memset(pulse.count, 0, sizeof(pulse.count));
	memset(pulse.want, 0, sizeof(pulse.want));
	memset(pulse.chosen, 0, sizeof(pulse.chosen));
	if (!pulse.timer) {
		return; // (qoo is ending)
	}
	pulse.retry_ms = pulse.retry_ms ? pulse.retry_ms * 2 : RETRY_MS;
	pulse.retry_ms = pulse.retry_ms > RETRY_MOST_MS ? RETRY_MOST_MS : pulse.retry_ms;
	wl_event_source_timer_update(pulse.timer, pulse.retry_ms);
	if (had) qoo_sound_changed(pulse.server);
}

/* Sends what is waiting, as far as it is taken. False: there is no server any more. */
static bool flush(void) {
	size_t sent = 0;
	while (sent < pulse.waiting) {
		ssize_t n = send(pulse.fd, pulse.out + sent, pulse.waiting - sent,
			MSG_DONTWAIT | MSG_NOSIGNAL);
		if (n < 0 && errno == EINTR) continue;
		if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) break;
		if (n <= 0) return false;
		sent += (size_t)n;
	}
	pulse.waiting -= sent;
	memmove(pulse.out, pulse.out + sent, pulse.waiting);
	wl_event_source_fd_update(pulse.source, WL_EVENT_READABLE |
		(pulse.waiting ? WL_EVENT_WRITABLE : 0));
	return true;
}

/* The server hangs if the first question has been waiting for too long. */
static void watch(void) {
	if (pulse.fd >= 0) {
		int left = pulse.nquestions ?
			ANSWER_MS - (int)(qoo_now_msec() - pulse.questions[0].at) : 0;
		wl_event_source_timer_update(pulse.timer, !pulse.nquestions ? 0 : left < 1 ? 1 : left);
	}
}

/* Asks for something. (It goes out with all the rest: pulse_go_on.) */
static bool ask(int what, enum qoo_sound_side side, const struct writer *with) {
	struct writer w = {.n = 0};
	size_t size = 10 + (with ? with->n : 0), need = pulse.waiting + HEAD + size;
	if (pulse.nquestions == (int)(sizeof(pulse.questions) / sizeof(pulse.questions[0])) ||
			need > MOST_OUT) {
		return false;
	}
	if (need > pulse.out_room) {
		char *more = realloc(pulse.out, need * 2);
		if (!more) return false;
		pulse.out = more;
		pulse.out_room = need * 2;
	}
	put_u32(&w, (uint32_t)what);
	put_u32(&w, ++pulse.tag);
	char *to = pulse.out + pulse.waiting;
	memset(to, 0, HEAD);
	write_u32(to, (uint32_t)size);
	write_u32(to + 4, NONE); // (no sound, but something said)
	memcpy(to + HEAD, w.bytes, w.n);
	if (with) memcpy(to + HEAD + w.n, with->bytes, with->n);
	pulse.waiting = need;
	pulse.questions[pulse.nquestions++] = (struct question){pulse.tag, what, side, qoo_now_msec()};
	return true;
}

/* ---- what there is ---------------------------------------------------------- */

static int percent(uint32_t volume) {
	return (int)(((uint64_t)volume * 100 + FULL / 2) / FULL);
}

static uint32_t loudest(const struct device *d) {
	uint32_t most = 0;
	for (int i = 0; i < d->channels; i++) {
		most = d->volume[i] > most ? d->volume[i] : most;
	}
	return most;
}

/* The device in use, as the server has it. */
static struct device *device_in_use(enum qoo_sound_side side) {
	struct device *first = pulse.count[side] ? &pulse.devices[side][0] : NULL;
	for (int i = 0; i < pulse.count[side]; i++) {
		if (!strcmp(pulse.devices[side][i].seen.name, pulse.chosen[side])) {
			return &pulse.devices[side][i];
		}
	}
	return first; // (none of these, or not that we know: something is being plugged in)
}

/* All there is, one after the other, to the end of the message. */
static void hear_devices(struct reader *r, enum qoo_sound_side side) {
	struct device heard[QOO_SOUND_DEVICES];
	int n = 0;
	while (r->at < r->end && !r->bad) {
		struct device d = {.channels = 0};
		d.seen.id = take_u32(r);
		qoo_text_copy(d.seen.name, sizeof(d.seen.name), take_text(r));
		const char *label = take_text(r);
		qoo_text_copy(d.seen.label, sizeof(d.seen.label), label[0] ? label : d.seen.name);
		if (take_kind(r, 'a')) take(r, 6); // (samples: kind, channels, how many a second)
		const char *map = take_kind(r, 'm') ? take(r, 1) : NULL;
		if (map) take(r, (unsigned char)*map);
		take_u32(r); // (the part of the server that has it)
		const char *channels = take_kind(r, 'v') ? take(r, 1) : NULL;
		int count = channels ? (unsigned char)*channels : 0;
		r->bad = r->bad || count > CHANNELS;
		for (int i = 0; i < count && !r->bad; i++) {
			const char *volume = take(r, 4);
			d.volume[i] = volume ? read_u32(volume) : 0;
		}
		d.channels = count;
		d.seen.muted = take_bool(r);
		/* (What an output plays can be recorded: that is listed as an input of its own,
		 * and says which output it is of. It is nobody's microphone.) */
		bool monitor = take_u32(r) != NONE && side == QOO_MICROPHONE;
		take_text(r);
		if (take_kind(r, 'U')) take(r, 8);
		take_text(r);
		take_u32(r);
		/* (auto_null is where sound goes on a machine that has nothing to play it on.) */
		if (!r->bad && !monitor && count && strcmp(d.seen.name, "auto_null") &&
				n < QOO_SOUND_DEVICES) {
			uint32_t most = loudest(&d);
			d.seen.level = percent(most);
			/* At zero the server can no longer tell us the balance. Device order can change. */
			for (int i = 0; !most && i < pulse.count[side]; i++) {
				const struct device *old = &pulse.devices[side][i];
				if (old->seen.id == d.seen.id && old->channels == count &&
						!strcmp(old->seen.name, d.seen.name)) {
					memcpy(d.volume, old->volume, sizeof(d.volume));
					break;
				}
			}
			heard[n++] = d;
		}
	}
	memcpy(pulse.devices[side], heard, (size_t)n * sizeof(*heard));
	pulse.count[side] = n;
}

static void hear_server(struct reader *r) {
	for (int i = 0; i < 4; i++) {
		take_text(r); // (what it is called, its version, for whom it runs and where)
	}
	if (take_kind(r, 'a')) take(r, 6);
	const char *sink = take_text(r), *source = take_text(r);
	if (!r->bad) {
		qoo_text_copy(pulse.chosen[QOO_SPEAKER], sizeof(pulse.chosen[0]), sink);
		qoo_text_copy(pulse.chosen[QOO_MICROPHONE], sizeof(pulse.chosen[0]), source);
	}
}

static void news(void) {
	if (!pulse.news) {
		pulse.news = true;
		pulse.news_since = qoo_now_msec();
	}
}

/* False: what it says makes no sense. */
static bool hear(const char *bytes, size_t n) {
	struct reader r = {bytes, bytes + n, false};
	uint32_t said = take_u32(&r), tag = take_u32(&r);
	if (r.bad) {
		return false;
	} else if (said == SAY_EVENT) {
		uint32_t of = take_u32(&r) & 0xf; // (0: an output, 1: an input, 7: the server)
		if (of == OUTPUTS || of == INPUTS) {
			pulse.stale[of] = true;
		} else if (of == 7) {
			pulse.stale[SERVER] = true;
		}
		return !r.bad;
	} else if (said != SAY_REPLY && said != SAY_ERROR) {
		return true; // (about something we have not asked for)
	}
	struct question q = {.what = -1};
	for (int i = 0; i < pulse.nquestions && q.what < 0; i++) {
		if (pulse.questions[i].tag == tag) {
			q = pulse.questions[i];
			memmove(&pulse.questions[i], &pulse.questions[i + 1],
				(size_t)(--pulse.nquestions - i) * sizeof(q));
		}
	}
	bool no = said == SAY_ERROR;
	struct want *want = &pulse.want[q.side];
	struct device *d = device_in_use(q.side);
	d = d && d->seen.id == want->id ? d : NULL;
	switch (q.what) {
	case SAY_AUTH: {
		struct writer w = {.n = 0};
		put_text(&w, "qoo");
		return !no && take_u32(&r) > 0 && !r.bad && ask(SAY_NAME, 0, &w);
	}
	case SAY_NAME: {
		struct writer w = {.n = 0};
		put_u32(&w, 0x01 | 0x02 | 0x80); // (outputs, inputs, and which of them are in use)
		pulse.ready = !no && ask(SAY_SUBSCRIBE, 0, &w);
		memset(pulse.stale, 1, sizeof(pulse.stale));
		return pulse.ready;
	}
	case SAY_SERVER:
		pulse.asking[SERVER] = false;
		if (!no) hear_server(&r);
		pulse.told[SERVER] = true;
		news();
		return !r.bad;
	case SAY_SINKS:
	case SAY_SOURCES: {
		enum about about = q.what == SAY_SINKS ? OUTPUTS : INPUTS;
		pulse.asking[about] = false;
		if (!no) hear_devices(&r, q.side);
		pulse.told[about] = true;
		news();
		/* (Now, and not when all is quiet: somebody else may be changing it on and on.) */
		say_want(q.side);
		return !r.bad;
	}
	case SAY_SINK_VOLUME:
	case SAY_SOURCE_VOLUME:
		want->saying_level = false;
		/* (Until it says how loud it is now, it is as was asked. What it says after a no
		 * is what it was before.) */
		if (d && !no && !want->level) d->seen.level = want->to;
		pulse.stale[q.side == QOO_SPEAKER ? OUTPUTS : INPUTS] = true;
		return true;
	case SAY_SINK_MUTE:
	case SAY_SOURCE_MUTE:
		want->saying_mute = false;
		if (d && !no && !want->mute) d->seen.muted = want->muted;
		pulse.stale[q.side == QOO_SPEAKER ? OUTPUTS : INPUTS] = true;
		return true;
	case SAY_DEFAULT_SINK:
	case SAY_DEFAULT_SOURCE:
		pulse.stale[SERVER] = true;
		return true;
	default:
		return true;
	}
}

/* ---- going on --------------------------------------------------------------- */

static void say_want(enum qoo_sound_side side) {
	struct want *want = &pulse.want[side];
	struct device *d = device_in_use(side);
	if (!d || d->seen.id != want->id) {
		want->level = want->mute = false; // (it was for one that is not in use any more)
		return;
	}
	bool out = side == QOO_SPEAKER;
	/* One thing at a time: a key that is held is faster than some servers, and what counts
	 * is only where it is now. And how loud each side is to be comes of how loud each is: if
	 * that has changed and the answer is on its way, it waits for that. Else it would undo
	 * what somebody else has just done. */
	if (want->level && !want->saying_level && !pulse.asking[out ? OUTPUTS : INPUTS]) {
		struct writer w = {.n = 0};
		char volume[1 + 4 * CHANNELS];
		uint32_t most = loudest(d), to = (uint32_t)((uint64_t)want->to * FULL / 100);
		volume[0] = (char)d->channels;
		for (int i = 0; i < d->channels; i++) {
			/* (Louder on one side than on the other, it stays that way.) */
			uint32_t level = most ? (uint32_t)((uint64_t)d->volume[i] * to / most) : to;
			write_u32(volume + 1 + 4 * i, level);
		}
		put_u32(&w, d->seen.id);
		put_text(&w, NULL);
		put(&w, 'v', volume, 1 + 4 * (size_t)d->channels);
		want->level = false;
		want->saying_level = ask(out ? SAY_SINK_VOLUME : SAY_SOURCE_VOLUME, side, &w);
	}
	if (want->mute && !want->saying_mute) {
		struct writer w = {.n = 0};
		put_u32(&w, d->seen.id);
		put_text(&w, NULL);
		put(&w, want->muted ? '1' : '0', "", 0);
		want->mute = false;
		want->saying_mute = ask(out ? SAY_SINK_MUTE : SAY_SOURCE_MUTE, side, &w);
	}
}

/* Everything that is to be said now is said, and whoever is to know is told. */
static void pulse_go_on(void) {
	static const int says[ABOUTS] = {SAY_SINKS, SAY_SOURCES, SAY_SERVER};
	bool busy = false;
	for (int i = 0; pulse.ready && i < ABOUTS; i++) {
		if (pulse.stale[i] && !pulse.asking[i]) {
			pulse.asking[i] = ask(says[i], i == INPUTS ? QOO_MICROPHONE : QOO_SPEAKER, NULL);
			pulse.stale[i] = !pulse.asking[i];
		}
		busy = busy || pulse.asking[i];
	}
	for (int side = 0; pulse.ready && side < QOO_SOUND_SIDES; side++) {
		say_want(side);
	}
	if (pulse.fd >= 0 && !flush()) {
		pulse_close();
		return;
	}
	watch();
	/* (What belongs together comes in several answers: a new output, and that it is the one
	 * in use. It is not shown by halves, unless it goes on and on.) */
	if (pulse.news && pulse.told[SERVER] && pulse.told[OUTPUTS] && pulse.told[INPUTS] &&
			(!busy || qoo_now_msec() - pulse.news_since > 100)) {
		pulse.news = false;
		pulse.retry_ms = 0; // (it works)
		qoo_sound_changed(pulse.server);
	}
}

static int pulse_ready(int fd, uint32_t mask, void *data) {
	bool ended = false;
	while (!ended) {
		if (pulse.room - pulse.have < 4096) {
			size_t more = pulse.room ? pulse.room * 2 : 16384;
			char *in = more <= 2 * MOST_IN ? realloc(pulse.in, more) : NULL;
			if (!in) {
				pulse_close();
				return 0;
			}
			pulse.in = in;
			pulse.room = more;
		}
		ssize_t n = recv(fd, pulse.in + pulse.have, pulse.room - pulse.have, MSG_DONTWAIT);
		if (n < 0 && errno == EINTR) continue;
		if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) break;
		ended = n <= 0;
		pulse.have += n > 0 ? (size_t)n : 0;
		size_t at = 0;
		while (!ended && pulse.have - at >= HEAD) {
			size_t size = read_u32(pulse.in + at);
			if (size > MOST_IN) {
				ended = true;
			} else if (pulse.have - at < HEAD + size) {
				break;
			} else {
				ended = read_u32(pulse.in + at + 4) == NONE &&
					!hear(pulse.in + at + HEAD, size);
				at += HEAD + size;
			}
		}
		pulse.have -= at;
		memmove(pulse.in, pulse.in + at, pulse.have);
	}
	if (ended) {
		wlr_log(WLR_INFO, "sound: the server went away, or is not one that qoo knows");
		pulse_close();
	} else {
		pulse_go_on();
	}
	return 0;
}

/* Where a server would be. False if there is no telling. */
static bool address_of(struct sockaddr_un *to) {
	const char *told = getenv("PULSE_SERVER"), *own = getenv("PULSE_RUNTIME_PATH"),
		*runtime = getenv("XDG_RUNTIME_DIR");
	char path[512] = "";
	if (told && told[0]) {
		told = told[0] == '{' && strchr(told, '}') ? strchr(told, '}') + 1 : told;
		told = !strncmp(told, "unix:", 5) ? told + 5 : told;
		snprintf(path, sizeof(path), "%.*s", (int)strcspn(told, " "), told);
	} else if (own && own[0]) {
		snprintf(path, sizeof(path), "%s/native", own);
	} else if (runtime && runtime[0]) {
		snprintf(path, sizeof(path), "%s/pulse/native", runtime);
	}
	*to = (struct sockaddr_un){.sun_family = AF_UNIX};
	if (path[0] != '/' || strlen(path) >= sizeof(to->sun_path)) {
		return false; // (one on another machine is not this machine's sound)
	}
	memcpy(to->sun_path, path, strlen(path) + 1);
	return true;
}

static void pulse_open(void) {
	struct sockaddr_un to;
	if (pulse.fd >= 0 || !address_of(&to)) {
		return;
	}
	pulse.fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	/* (This is done at once or not at all: with a server that takes nobody in, too.) */
	if (pulse.fd < 0 || connect(pulse.fd, (struct sockaddr *)&to, sizeof(to)) < 0) {
		pulse_close();
		return;
	}
	pulse.source = wl_event_loop_add_fd(pulse.server->loop, pulse.fd, WL_EVENT_READABLE,
		pulse_ready, NULL);
	/* (It knows by the socket whose program this is. The cookie is for those of others.) */
	struct writer w = {.n = 0};
	char cookie[4 + COOKIE] = {0};
	write_u32(cookie, COOKIE);
	put_u32(&w, VERSION);
	put(&w, 'x', cookie, sizeof(cookie));
	ask(SAY_AUTH, 0, &w);
	pulse_go_on();
}

static int pulse_timer(void *data) {
	if (pulse.fd < 0) {
		pulse_open();
	} else if (pulse.nquestions && qoo_now_msec() - pulse.questions[0].at >= ANSWER_MS) {
		wlr_log(WLR_INFO, "sound: the server does not answer");
		pulse_close();
	} else {
		watch();
	}
	return 0;
}

/* ---- for the rest of qoo ----------------------------------------------------- */

/* What is wanted of it is how it is, for whoever asks. */
static struct qoo_sound_device seen(enum qoo_sound_side side, const struct device *d) {
	struct qoo_sound_device is = d->seen;
	const struct want *want = &pulse.want[side];
	is.chosen = d == device_in_use(side);
	if (is.chosen && want->id == is.id) {
		is.level = want->level || want->saying_level ? want->to : is.level;
		is.muted = want->mute || want->saying_mute ? want->muted : is.muted;
	}
	return is;
}

bool qoo_pulse_device(enum qoo_sound_side side, struct qoo_sound_device *device) {
	struct device *d = pulse.told[SERVER] ? device_in_use(side) : NULL;
	if (d) *device = seen(side, d);
	return d != NULL;
}

int qoo_pulse_devices(enum qoo_sound_side side,
		struct qoo_sound_device devices[QOO_SOUND_DEVICES]) {
	for (int i = 0; i < pulse.count[side]; i++) {
		devices[i] = seen(side, &pulse.devices[side][i]);
	}
	return pulse.count[side];
}

static struct want *want_of(enum qoo_sound_side side) {
	struct device *d = device_in_use(side);
	struct want *want = &pulse.want[side];
	if (d && want->id != d->seen.id) {
		*want = (struct want){.id = d->seen.id, .to = d->seen.level, .muted = d->seen.muted};
	}
	return d ? want : NULL;
}

void qoo_pulse_set_level(enum qoo_sound_side side, int level) {
	struct want *want = want_of(side);
	if (want) {
		want->to = level;
		want->level = true;
		pulse_go_on();
		qoo_sound_changed(pulse.server);
	}
}

void qoo_pulse_set_muted(enum qoo_sound_side side, bool muted) {
	struct want *want = want_of(side);
	if (want) {
		want->muted = muted;
		want->mute = true;
		pulse_go_on();
		qoo_sound_changed(pulse.server);
	}
}

void qoo_pulse_choose(enum qoo_sound_side side, uint32_t id) {
	for (int i = 0; i < pulse.count[side]; i++) {
		const struct qoo_sound_device *d = &pulse.devices[side][i].seen;
		if (d->id == id) {
			struct writer w = {.n = 0};
			put_text(&w, d->name);
			qoo_text_copy(pulse.chosen[side], sizeof(pulse.chosen[side]), d->name);
			ask(side == QOO_SPEAKER ? SAY_DEFAULT_SINK : SAY_DEFAULT_SOURCE, side, &w);
			pulse_go_on();
			qoo_sound_changed(pulse.server);
			return;
		}
	}
}

void qoo_pulse_try(void) {
	if (pulse.timer && pulse.fd < 0) {
		pulse.retry_ms /= 2; // (it is looked for by itself as often as before)
		pulse_open();
	}
}

void qoo_pulse_init(struct qoo_server *server) {
	pulse.server = server;
	pulse.timer = wl_event_loop_add_timer(server->loop, pulse_timer, NULL);
	pulse_open();
}

void qoo_pulse_finish(void) {
	if (pulse.timer) wl_event_source_remove(pulse.timer);
	pulse.timer = NULL;
	pulse_close();
}
