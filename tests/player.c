/*
 * A program that plays something, as far as it says: for the tests, on their session bus.
 * player NAME FOLDER. What it is asked to do goes to FOLDER/NAME, a word on a line; what it
 * is at comes in on lines of their own: "status Playing", "title Something", "artist Somebody",
 * "next no". It does nothing by itself: somebody who is told to pause says so when they do.
 */
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <systemd/sd-bus.h>
#include <unistd.h>

#define PLAYER "org.mpris.MediaPlayer2.Player"
#define AT "/org/mpris/MediaPlayer2"

static const char *folder, *name;
static char status[32] = "Stopped", title[256], artist[256];
static int next = 1;

static int asked(sd_bus_message *m, void *data, sd_bus_error *error) {
	char path[512];
	snprintf(path, sizeof(path), "%s/%s", folder, name);
	FILE *file = fopen(path, "a");
	fprintf(file, "%s\n", sd_bus_message_get_member(m));
	fclose(file);
	return sd_bus_reply_method_return(m, "");
}

static int say(sd_bus *bus, const char *path, const char *interface, const char *property,
		sd_bus_message *reply, void *data, sd_bus_error *error) {
	if (!strcmp(property, "Identity")) {
		return sd_bus_message_append(reply, "s", name);
	} else if (!strcmp(property, "PlaybackStatus")) {
		return sd_bus_message_append(reply, "s", status);
	} else if (!strcmp(property, "CanGoNext")) {
		return sd_bus_message_append(reply, "b", next);
	} else if (!strcmp(property, "Metadata")) {
		/* (With what qoo has no use for, too.) */
		return artist[0] ? sd_bus_message_append(reply, "a{sv}", 4, "mpris:length", "x",
			(int64_t)180000000, "xesam:title", "s", title, "xesam:artist", "as", 1, artist,
			"mpris:trackid", "o", "/track/1") :
			sd_bus_message_append(reply, "a{sv}", 2, "mpris:length", "x", (int64_t)180000000,
			"xesam:title", "s", title);
	}
	return sd_bus_message_append(reply, "b", 1);
}

static const sd_bus_vtable root[] = {
	SD_BUS_VTABLE_START(0),
	SD_BUS_PROPERTY("Identity", "s", say, 0, 0),
	SD_BUS_VTABLE_END,
};

static const sd_bus_vtable table[] = {
	SD_BUS_VTABLE_START(0),
	SD_BUS_METHOD("PlayPause", "", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("Play", "", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("Pause", "", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("Stop", "", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("Next", "", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("Previous", "", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_PROPERTY("PlaybackStatus", "s", say, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
	SD_BUS_PROPERTY("Metadata", "a{sv}", say, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
	SD_BUS_PROPERTY("CanGoNext", "b", say, 0, SD_BUS_VTABLE_PROPERTY_EMITS_INVALIDATION),
	SD_BUS_PROPERTY("CanGoPrevious", "b", say, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
	SD_BUS_PROPERTY("CanPlay", "b", say, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
	SD_BUS_PROPERTY("CanPause", "b", say, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
	SD_BUS_PROPERTY("CanControl", "b", say, 0, SD_BUS_VTABLE_PROPERTY_CONST),
	SD_BUS_VTABLE_END,
};

int main(int argc, char **argv) {
	sd_bus *bus = NULL;
	char at[256], line[300], word[16];
	name = argv[1];
	folder = argv[2];
	snprintf(at, sizeof(at), "org.mpris.MediaPlayer2.%s", name);
	if (sd_bus_open_user(&bus) < 0 ||
			sd_bus_add_object_vtable(bus, NULL, AT, "org.mpris.MediaPlayer2", root, NULL) < 0 ||
			sd_bus_add_object_vtable(bus, NULL, AT, PLAYER, table, NULL) < 0 ||
			sd_bus_request_name(bus, at, 0) < 0) {
		return 1;
	}
	setvbuf(stdin, NULL, _IONBF, 0);
	puts("ready");
	fflush(stdout);
	for (;;) {
		while (sd_bus_process(bus, NULL) > 0) {
		}
		sd_bus_flush(bus);
		struct pollfd fds[2] = {{.fd = sd_bus_get_fd(bus), .events = POLLIN}, {.fd = 0, .events = POLLIN}};
		if (poll(fds, 2, -1) < 0 || (fds[0].revents & POLLHUP)) {
			return 0;
		}
		if (!(fds[1].revents & (POLLIN | POLLHUP))) {
			continue;
		}
		if (!fgets(line, sizeof(line), stdin)) {
			return 0;
		}
		line[strcspn(line, "\n")] = '\0';
		const char *said = strchr(line, ' ') ? strchr(line, ' ') + 1 : "", *is = "Metadata";
		sscanf(line, "%15s", word);
		if (!strcmp(word, "status")) {
			snprintf(status, sizeof(status), "%s", said);
			is = "PlaybackStatus";
		} else if (!strcmp(word, "title")) {
			snprintf(title, sizeof(title), "%s", said);
		} else if (!strcmp(word, "artist")) {
			snprintf(artist, sizeof(artist), "%s", said);
		} else {
			next = strcmp(said, "no");
			is = "CanGoNext";
		}
		sd_bus_emit_properties_changed(bus, AT, PLAYER, is, NULL);
	}
}
