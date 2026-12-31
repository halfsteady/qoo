/*
 * A logind that switches nothing off: for the tests, on a bus of their own.
 * logind ADDRESS FOLDER. What it answers is in FOLDER/answers, a word for each
 * method ("CanPowerOff yes"); what it was asked goes to FOLDER/asked. A screen is as bright
 * as it is told to be if there is one in FOLDER/machine, as qoo sees it there.
 */
#include <stdio.h>
#include <string.h>
#include <systemd/sd-bus.h>

static const char *folder;

static void word_for(const char *method, char *word, size_t size) {
	char path[512], line[128], name[64], value[64];
	snprintf(path, sizeof(path), "%s/answers", folder);
	snprintf(word, size, "no");
	FILE *file = fopen(path, "r");
	while (file && fgets(line, sizeof(line), file)) {
		if (sscanf(line, "%63s %63s", name, value) == 2 && !strcmp(name, method)) {
			snprintf(word, size, "%s", value);
		}
	}
	if (file) fclose(file);
}

static int asked(sd_bus_message *m, void *data, sd_bus_error *error) {
	const char *method = sd_bus_message_get_member(m);
	char path[512], word[64];
	int ask = 0;
	snprintf(path, sizeof(path), "%s/asked", folder);
	word_for(method, word, sizeof(word));
	if (!strncmp(method, "Can", 3)) {
		return sd_bus_reply_method_return(m, "s", word);
	}
	sd_bus_message_read(m, "b", &ask);
	FILE *file = fopen(path, "a");
	fprintf(file, "%s %s\n", method, ask ? "interactive" : "plain");
	fclose(file);
	return strcmp(word, "yes") ? sd_bus_error_set(error,
		"org.freedesktop.login1.OperationInhibited", "Something is being installed.") :
		sd_bus_reply_method_return(m, "");
}

static int brightness(sd_bus_message *m, void *data, sd_bus_error *error) {
	const char *kind, *name;
	char path[512], word[64];
	unsigned value;
	word_for("SetBrightness", word, sizeof(word));
	if (sd_bus_message_read(m, "ssu", &kind, &name, &value) < 0 || strcmp(word, "yes")) {
		return sd_bus_error_set(error, "org.freedesktop.DBus.Error.AccessDenied", "Not for you.");
	}
	snprintf(path, sizeof(path), "%s/asked", folder);
	FILE *file = fopen(path, "a");
	fprintf(file, "SetBrightness %s %s %u\n", kind, name, value);
	fclose(file);
	snprintf(path, sizeof(path), "%s/machine/sys/class/%s/%s/brightness", folder, kind, name);
	file = fopen(path, "r+");
	if (file) {
		fprintf(file, "%u\n", value);
		fclose(file);
	}
	return sd_bus_reply_method_return(m, "");
}

static const sd_bus_vtable session[] = {
	SD_BUS_VTABLE_START(0),
	SD_BUS_METHOD("SetBrightness", "ssu", "", brightness, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_VTABLE_END,
};

static const sd_bus_vtable table[] = {
	SD_BUS_VTABLE_START(0),
	SD_BUS_METHOD("CanPowerOff", "", "s", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("CanReboot", "", "s", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("PowerOff", "b", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("Reboot", "b", "", asked, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_VTABLE_END,
};

int main(int argc, char **argv) {
	sd_bus *bus = NULL;
	folder = argv[2];
	if (sd_bus_new(&bus) < 0 || sd_bus_set_address(bus, argv[1]) < 0 ||
			sd_bus_set_bus_client(bus, 1) < 0 || sd_bus_start(bus) < 0 ||
			sd_bus_add_object_vtable(bus, NULL, "/org/freedesktop/login1",
				"org.freedesktop.login1.Manager", table, NULL) < 0 ||
			sd_bus_add_object_vtable(bus, NULL, "/org/freedesktop/login1/session/auto",
				"org.freedesktop.login1.Session", session, NULL) < 0 ||
			sd_bus_request_name(bus, "org.freedesktop.login1", 0) < 0) {
		return 1;
	}
	puts("ready");
	fflush(stdout);
	for (;;) {
		int r = sd_bus_process(bus, NULL);
		if (r < 0 || (r == 0 && sd_bus_wait(bus, UINT64_MAX) < 0)) {
			return 0;
		}
	}
}
