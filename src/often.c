/*
 * Which apps somebody starts most from Apps: those come first there. It is kept
 * by person, in settings.often beside the settings, and says no more than the
 * names of desktop files and how often. An app that is not used any more makes
 * room by itself. `often = off` in the settings, and nothing of it is kept.
 */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "shell.h"

#define EACH 24        // apps that are remembered of one person,
#define MOST (EACH * 16) // and of all of them
#define HALF_LIFE 14   // days until a start counts for half
#define ONE 1000       // what a start counts for

struct used {
	char who[48], app[128];
	int score, day;
};

static struct used *all;
static int count;
static bool loaded;

static int today(void) {
	return (int)(time(NULL) / 86400);
}

/* What it is worth by now. */
static int worth(const struct used *u, int day) {
	int score = u->score, age = day - u->day;
	for (; age >= HALF_LIFE && score; age -= HALF_LIFE) {
		score /= 2;
	}
	return age > 0 ? score - score * age / (2 * HALF_LIFE) : score;
}

/* (Whoever has a desktop of their own is known by that: a name can change, or be given
 * to somebody else.) */
static bool key_of(struct qoo_person *who, char *key, size_t size) {
	if (!who || who->agent || who->outside || (!who->seat && !who->stays)) {
		return false;
	} else if (who->seat) {
		snprintf(key, size, "c:%u", who->seat);
	} else if (who->enrollment) {
		snprintf(key, size, "e:%016" PRIx64, who->enrollment);
	} else {
		snprintf(key, size, "%c:%s", who->account[0] ? 'a' : 'n',
			who->account[0] ? who->account : who->name);
	}
	return true;
}

static bool path_of(struct qoo_server *server, char *path, size_t size) {
	char base[512];
	qoo_settings_path(base, sizeof(base));
	return base[0] && !server->settings_unread &&
		snprintf(path, size, "%s.often", base) < (int)size;
}

static bool on(struct qoo_server *server) {
	const char *said = qoo_setting_get(server, "often");
	return !said || strcmp(said, "off");
}

static void load(struct qoo_server *server) {
	char path[528], line[256];
	if (loaded) {
		return;
	}
	loaded = true;
	int fd = path_of(server, path, sizeof(path)) ?
		open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC) : -1;
	struct stat st;
	FILE *file = fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode) ? fdopen(fd, "r") : NULL;
	if (!file) {
		if (fd >= 0) close(fd);
		return;
	}
	while (count < MOST && fgets(line, sizeof(line), file)) {
		struct used u = {0};
		if (sscanf(line, "%47[^|\n]|%127[^|\n]|%d|%d", u.who, u.app, &u.score, &u.day) == 4 &&
				u.score > 0 && u.score < 1000000 && u.day > 0 && u.day <= today() + 1) {
			all = realloc(all, (count + 1) * sizeof(*all));
			all[count++] = u;
		}
	}
	fclose(file);
}

/* (Not to the disk before this goes on: it is nothing that would be missed.) */
static void save(struct qoo_server *server) {
	char path[528], tmp[544];
	if (!path_of(server, path, sizeof(path))) {
		return;
	}
	if (!count) {
		unlink(path);
		return;
	}
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	unlink(tmp);
	int fd = open(tmp, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600);
	FILE *file = fd >= 0 ? fdopen(fd, "w") : NULL;
	if (!file) {
		if (fd >= 0) close(fd);
		return; // (there is no such folder yet: next time)
	}
	for (int i = 0; i < count; i++) {
		fprintf(file, "%s|%s|%d|%d\n", all[i].who, all[i].app, all[i].score, all[i].day);
	}
	bool good = !ferror(file);
	if (fclose(file) || !good || rename(tmp, path)) {
		unlink(tmp);
	}
}

static void drop(int i) {
	memmove(all + i, all + i + 1, (size_t)(--count - i) * sizeof(*all));
}

/* Of theirs, or (NULL) of everybody's, the one worth least. */
static int least(const char *who, int *n) {
	int at = -1, day = today();
	*n = 0;
	for (int i = 0; i < count; i++) {
		if (!who || !strcmp(all[i].who, who)) {
			++*n;
			at = at < 0 || worth(&all[i], day) < worth(&all[at], day) ? i : at;
		}
	}
	return at;
}

/* They have started it from Apps. (What an agent starts says nothing about a person.) */
void qoo_often_count(struct qoo_cursor *cursor, const char *app) {
	struct qoo_server *server = cursor->server;
	char who[48];
	if (qoo_lent(cursor) || !on(server) || !app || !app[0] || strlen(app) >= sizeof(all->app) ||
			strpbrk(app, "|\n") || !key_of(cursor->who, who, sizeof(who))) {
		return;
	}
	load(server);
	int day = today(), i = 0;
	while (i < count && (strcmp(all[i].who, who) || strcmp(all[i].app, app))) {
		i++;
	}
	if (i == count) {
		int n, out = least(who, &n);
		if (n >= EACH) drop(out);
		out = least(NULL, &n);
		if (n >= MOST) drop(out);
		all = realloc(all, (count + 1) * sizeof(*all));
		i = count++;
		all[i] = (struct used){.day = day};
		snprintf(all[i].who, sizeof(all[i].who), "%s", who);
		snprintf(all[i].app, sizeof(all[i].app), "%s", app);
	}
	all[i].score = worth(&all[i], day) + ONE;
	all[i].day = day;
	save(server);
}

/* Theirs, the most used first. (Good until something is started.) */
int qoo_often(struct qoo_cursor *cursor, const char *apps[QOO_OFTEN]) {
	char who[48];
	int best[QOO_OFTEN], n = 0, day = today();
	if (qoo_lent(cursor) || !on(cursor->server) || !key_of(cursor->who, who, sizeof(who))) {
		return 0;
	}
	load(cursor->server);
	for (int i = 0; i < count; i++) {
		int score = worth(&all[i], day), at = n;
		if (strcmp(all[i].who, who) || score < ONE / 4) {
			continue;
		}
		while (at > 0 && score > worth(&all[best[at - 1]], day)) at--;
		if (at == QOO_OFTEN) continue;
		n = n < QOO_OFTEN ? n + 1 : n;
		memmove(best + at + 1, best + at, (size_t)(n - 1 - at) * sizeof(*best));
		best[at] = i;
	}
	for (int i = 0; i < n; i++) {
		apps[i] = all[best[i]].app;
	}
	return n;
}

/* The next one of that name or number is somebody else. NULL: nobody's is to be kept. */
void qoo_often_forget(struct qoo_server *server, struct qoo_person *who) {
	char key[48];
	if (who && !key_of(who, key, sizeof(key))) {
		return;
	}
	load(server);
	int before = count;
	for (int i = count - 1; i >= 0; i--) {
		if (!who || !strcmp(all[i].who, key)) drop(i);
	}
	if (count != before) {
		save(server);
	}
}
