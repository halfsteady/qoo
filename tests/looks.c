/*
 * Counts how often the scene works out again what can be seen of all that is in it
 * (LD_PRELOAD, see test_what_going_to_another_window_costs). It does so for each thing that
 * is said of something on the screen, goes through all the scene for it, and says nothing
 * about it. But it asks how far a region reaches once each time, and hardly ever else (once
 * for a picture, at most): those calls are counted, in the first eight bytes of $LOOKS.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <pixman.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

static uint64_t *counted(void) {
	static uint64_t *count;
	const char *path = getenv("LOOKS");
	if (!count && path) {
		int fd = open(path, O_RDWR | O_CLOEXEC);
		void *data = fd < 0 ? MAP_FAILED : mmap(NULL, sizeof(*count), PROT_READ | PROT_WRITE,
			MAP_SHARED, fd, 0);
		count = data == MAP_FAILED ? NULL : data;
		if (fd >= 0) {
			close(fd);
		}
	}
	return count;
}

pixman_box32_t *pixman_region32_extents(const pixman_region32_t *region) {
	static __typeof__(&pixman_region32_extents) real;
	if (!real) {
		real = (__typeof__(real))dlsym(RTLD_NEXT, "pixman_region32_extents");
	}
	Dl_info from;
	uint64_t *count = counted();
	if (count && dladdr(__builtin_return_address(0), &from) && from.dli_fname &&
			strstr(from.dli_fname, "wlroots")) {
		++*count;
	}
	return real(region);
}
