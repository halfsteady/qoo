#include "launcher.h"

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#define PREFIX "qoo-mac."
#define MARK "X-Qoo-Mac="
#define TEMP ".qoo-new-"
#define BUNDLE_MAX 150
#define ICON_MAX (1u << 20)

/* Everything here comes from another machine and ends up in a file that a
 * launcher runs: so only what cannot mean anything special goes in. */
static bool plain(const char *text, const char *also, size_t most) {
	size_t length = strlen(text);
	for (size_t i = 0; i < length; i++) {
		unsigned char c = (unsigned char)text[i];
		if (!(c < 0x80 && isalnum(c)) && !strchr(also, c)) {
			return false;
		}
	}
	return length > 0 && length <= most;
}

static bool good_bundle(const char *bundle) {
	return plain(bundle, ".-_", BUNDLE_MAX) && bundle[0] != '.';
}

static bool data_home(char *to, size_t size) {
	const char *data = getenv("XDG_DATA_HOME"), *home = getenv("HOME");
	int length = data && data[0] == '/' ? snprintf(to, size, "%s", data) :
		home && home[0] == '/' ? snprintf(to, size, "%s/.local/share", home) : -1;
	return length > 0 && (size_t)length < size;
}

static bool make_folders(const char *path) {
	char part[1024];
	if (snprintf(part, sizeof(part), "%s", path) >= (int)sizeof(part)) {
		return false;
	}
	for (char *c = part + 1; ; c++) {
		if (*c == '/' || !*c) {
			char was = *c;
			*c = '\0';
			if (mkdir(part, 0755) != 0 && errno != EEXIST) {
				return false;
			}
			if (!(*c = was)) {
				return true;
			}
		}
	}
}

/* An automatic update and --no-launcher can come from different processes.
 * Hold this only while writing, never while waiting for icons from the Mac. */
int launcher_lock(bool create, FILE *err) {
	char home[700];
	if (!data_home(home, sizeof(home))) {
		errno = EINVAL;
		return -1;
	}
	int fd = (!create || make_folders(home)) ?
		open(home, O_RDONLY | O_DIRECTORY | O_CLOEXEC) : -1;
	if (fd >= 0 && flock(fd, LOCK_EX) == 0) {
		return fd;
	}
	int why = errno;
	if (fd >= 0) close(fd);
	if (create || why != ENOENT) {
		fprintf(err, "qoo-mac: cannot update %s: %s\n", home, strerror(why));
	}
	errno = why;
	return -1;
}

/* Two Macs may have the same app. */
static unsigned sum(const char *mac) {
	unsigned s = 0x811c9dc5u; // (FNV-1a)
	for (; *mac; mac++) {
		s = (s ^ (unsigned char)*mac) * 0x01000193u;
	}
	return s;
}

static bool entry_name(char *to, size_t size, const char *mac, const char *bundle) {
	int length = snprintf(to, size, PREFIX "%08x.%s", sum(mac), bundle);
	return length > 0 && (size_t)length < size;
}

bool launcher_window_tag(char *to, size_t size, const struct launcher *launcher,
		const char *bundle, uint32_t number) {
	if (!good_bundle(bundle) || !entry_name(to, size, launcher->mac, bundle)) return false;
	size_t used = strlen(to);
	int length = snprintf(to + used, size - used, ".%u", number);
	return length > 0 && (size_t)length < size - used;
}

/* All of it or nothing: a launcher may be reading. */
static bool put_file(const char *path, const void *data, size_t size, FILE *err) {
	char beside[1200];
	int length = snprintf(beside, sizeof(beside), "%s" TEMP "XXXXXX", path);
	int fd = length < (int)sizeof(beside) ? mkstemp(beside) : -1;
	const char *at = data;
	bool good = fd >= 0;
	while (good && size > 0) {
		ssize_t put = write(fd, at, size);
		good = put > 0 || (put < 0 && errno == EINTR);
		at += put > 0 ? put : 0;
		size -= put > 0 ? (size_t)put : 0;
	}
	good = good && fchmod(fd, 0644) == 0;
	int why = errno;
	if (fd >= 0 && close(fd) != 0 && good) {
		why = errno;
		good = false;
	}
	if (good && rename(beside, path) == 0) {
		return true;
	}
	fprintf(err, "qoo-mac: cannot write %s: %s\n", path, strerror(good ? errno : why));
	if (fd >= 0) {
		unlink(beside);
	}
	return false;
}

#define WORD "/@._:+,=~-"

bool launcher_possible(const struct launcher *launcher, FILE *err) {
	for (const char *const *word = launcher->words; *word; word++) {
		if (!plain(*word, WORD " ", 1000)) {
			fprintf(err, "qoo-mac: a launcher entry cannot have \"%s\" in it: only "
				"letters, digits, spaces and " WORD "\n", *word);
			return false;
		}
	}
	return true;
}

/* A label from a Mac can be shown, never used as a command or a file name. */
static void put_name(FILE *out, const char *name, const char *fallback) {
	bool named = false;
	for (const char *c = name; *c; c++) {
		/* (A backslash would be the start of something in this format.) */
		unsigned char u = (unsigned char)*c;
		if (u >= 0x20 && u != 0x7f && u != '\\') {
			named = true;
			fputc(u, out);
		}
	}
	if (!named) {
		fputs(fallback, out);
	}
}

static bool mac_path(char *to, size_t size, const char *mac) {
	char home[700];
	return data_home(home, sizeof(home)) && snprintf(to, size,
		"%s/applications/" PREFIX "%08x.desktop", home, sum(mac)) < (int)size;
}

/* What a paired Mac is called in its own entry: six letters of its number, and its name.
 * Two may have the same name, and what they are known by here is only a path. */
static bool paired_label(char *to, size_t size, const char *mac) {
	char path[1100], line[1200];
	FILE *in = mac_path(path, sizeof(path), mac) ? fopen(path, "re") : NULL;
	bool found = false;
	while (in && !found && fgets(line, sizeof(line), in)) {
		const char *said = line + 8;
		size_t n = strcspn(line, "\n");
		found = !strncmp(line, "Comment=", 8) && line[n] == '\n' && n - 8 < size &&
			strspn(said, "0123456789abcdef") == 6 && !strncmp(said + 6, " \u00b7 ", 4);
		if (found) {
			line[n] = '\0';
			strcpy(to, said);
		}
	}
	if (in) {
		fclose(in);
	}
	return found;
}

bool launcher_add(const struct launcher *launcher, const char *bundle, const char *name,
		const uint8_t *icon, size_t size, FILE *err) {
	char home[700], folder[800], path[1100], entry[256];
	if (!good_bundle(bundle) || !entry_name(entry, sizeof(entry), launcher->mac, bundle) ||
			!data_home(home, sizeof(home))) {
		return false;
	}
	bool pictured = icon && size > 24 && size <= ICON_MAX &&
		!memcmp(icon, "\x89PNG\r\n\x1a\n", 8);
	char *text = NULL;
	size_t length = 0;
	FILE *out = open_memstream(&text, &length);
	if (!out) {
		return false;
	}
	char image[1100];
	snprintf(folder, sizeof(folder), "%s/icons/hicolor/128x128/apps", home);
	snprintf(image, sizeof(image), "%s/%s.png", folder, entry);
	if (pictured) {
		pictured = make_folders(folder) && put_file(image, icon, size, err);
	}
	fputs("[Desktop Entry]\nType=Application\nName=", out);
	put_name(out, name, bundle);
	char label[600];
	bool paired = paired_label(label, sizeof(label), launcher->mac);
	fprintf(out, "\nComment=%s%s\nExec=", paired ? "" : "On the Mac ", paired ? label : launcher->mac);
	for (const char *const *word = launcher->words; *word; word++) {
		fprintf(out, "\"%s\" ", *word);
	}
	fprintf(out, "\"%s\"\n", bundle);
	if (pictured) {
		fprintf(out, "Icon=%s\n", entry);
	}
	/* (Its windows say they are this, so a bar finds the icon.) */
	fprintf(out, "StartupWMClass=%s\n" MARK "%s\n", bundle, launcher->mac);
	bool good = fclose(out) == 0;
	snprintf(folder, sizeof(folder), "%s/applications", home);
	snprintf(path, sizeof(path), "%s/%s.desktop", folder, entry);
	good = good && make_folders(folder) && put_file(path, text, length, err);
	// On failure the previous entry, if any, may still need its icon.
	if ((good && !pictured) || (!good && pictured && access(path, F_OK) < 0 && errno == ENOENT)) {
		unlink(image);
	}
	free(text);
	return good;
}

/* (No app's: theirs have one more part.) */
bool launcher_add_mac(const struct launcher *launcher, const char *label, FILE *err) {
	char path[1100], *text = NULL;
	size_t length = 0;
	FILE *out = mac_path(path, sizeof(path), launcher->mac) ?
		open_memstream(&text, &length) : NULL;
	if (!out) {
		return false;
	}
	fputs("[Desktop Entry]\nType=Application\nName=Mac windows\nComment=", out);
	if (label) {
		put_name(out, label, launcher->mac);
	} else {
		fprintf(out, "What %s shares", launcher->mac);
	}
	fputs("\nKeywords=mac;apple;\nIcon=computer\nExec=", out);
	for (const char *const *word = launcher->words; *word; word++) {
		fprintf(out, "%s\"%s\"", word == launcher->words ? "" : " ", *word);
	}
	fprintf(out, "\n" MARK "%s\n", launcher->mac);
	bool good = fclose(out) == 0;
	char *name = strrchr(path, '/');
	*name = '\0';
	good = good && make_folders(path);
	*name = '/';
	good = good && put_file(path, text, length, err);
	free(text);
	return good;
}

/* Is it one of ours, and for this Mac? The name says so, and then the file. */
static bool is_for(const char *path, const char *mac) {
	FILE *file = fopen(path, "re");
	char line[2048];
	bool found = false;
	while (file && !found && fgets(line, sizeof(line), file)) {
		line[strcspn(line, "\n")] = '\0';
		found = !strncmp(line, MARK, strlen(MARK)) && !strcmp(line + strlen(MARK), mac);
	}
	if (file) {
		fclose(file);
	}
	return found;
}

bool launcher_has_mac(const char *mac) {
	char path[1100];
	return mac_path(path, sizeof(path), mac) && is_for(path, mac);
}

bool launcher_drop_mac(const char *mac) {
	char path[1100];
	return launcher_has_mac(mac) && mac_path(path, sizeof(path), mac) && unlink(path) == 0;
}

/* A crash can leave a mkstemp file or an icon whose entry was never installed.
 * Only names of our form, and only for this Mac. The writer holds the same lock. */
static void leftovers(const char *home, const char *start, bool icons) {
	char folder[800], path[1100];
	snprintf(folder, sizeof(folder), "%s/%s", home,
		icons ? "icons/hicolor/128x128/apps" : "applications");
	DIR *dir = opendir(folder);
	if (!dir) return;
	struct dirent *file;
	size_t length = strlen(start);
	while ((file = readdir(dir))) {
		if (strncmp(file->d_name, start, length)) continue;
		char name[256];
		if (snprintf(name, sizeof(name), "%s", file->d_name) >= (int)sizeof(name)) continue;
		char *end = strrchr(name, '.');
		const char *tail = end && !strncmp(end, TEMP, strlen(TEMP)) ? end + strlen(TEMP) : NULL;
		bool temp = tail && strlen(tail) == 6 && plain(tail, "", 6);
		if (temp) {
			*end = '\0';
			end = strrchr(name, '.');
		}
		if (!end || strcmp(end, icons ? ".png" : ".desktop")) continue;
		*end = '\0';
		bool menu = end == name + length - 1;
		if (menu && icons) continue;
		if (!menu && !good_bundle(name + length)) continue;
		if (!temp) {
			if (!icons) continue;
			snprintf(path, sizeof(path), "%s/applications/%s.desktop", home, name);
			if (access(path, F_OK) == 0 || errno != ENOENT) continue;
		}
		unlinkat(dirfd(dir), file->d_name, 0);
	}
	closedir(dir);
}

int launcher_sweep(const char *mac, bool (*keep)(void *data, const char *bundle),
		void *data) {
	char home[700], folder[800], path[1100], start[64];
	if (!data_home(home, sizeof(home))) {
		return 0;
	}
	snprintf(folder, sizeof(folder), "%s/applications", home);
	int length = snprintf(start, sizeof(start), PREFIX "%08x.", sum(mac)), gone = 0;
	DIR *dir = opendir(folder);
	struct dirent *file;
	while (dir && (file = readdir(dir))) {
		char *end = strrchr(file->d_name, '.');
		if (strncmp(file->d_name, start, (size_t)length) || !end ||
				strcmp(end, ".desktop") || end - file->d_name <= length) {
			continue;
		}
		snprintf(path, sizeof(path), "%s/%s", folder, file->d_name);
		*end = '\0';
		if (!is_for(path, mac) || (keep && keep(data, file->d_name + length))) {
			continue;
		}
		gone += unlink(path) == 0;
	}
	if (dir) {
		closedir(dir);
	}
	leftovers(home, start, false);
	leftovers(home, start, true);
	return gone;
}
