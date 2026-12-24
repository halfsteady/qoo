/*
 * A window's pictures: takes H.264, gives back pixels. The work is done in a
 * thread of its own, one for each window, so a big window does not hold up a
 * small one, or the keys.
 */
#ifndef QOO_MAC_VIDEO_H
#define QOO_MAC_VIDEO_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define VIDEO_IMAGES 3

struct video;

/* Pixels, in memory that a compositor can be given: 4 bytes each, BGRA. */
struct video_image {
	int fd;
	uint8_t *pixels;
	size_t room;
	int width, height, stride;
	unsigned made;           // which memory this is: another number, other memory
	uint32_t number, geometry, serial; // of the picture it is
	double seen_width, seen_height;     // the part to show, in pixels
	double points_width, points_height; // and how large that is
	double corner;           // cut out of it, in points
	uint32_t decode_usec;
};

struct video_packet {
	const uint8_t *data;
	size_t size;
	uint32_t number, geometry, serial;
	bool key;
	int width, height; // that it has to have
	double seen_width, seen_height, points_width, points_height;
};

/* `wake_fd` is an eventfd, written when there is something to take. */
struct video *video_create(int wake_fd);
void video_destroy(struct video *video);
/* Hand in the next picture. False: too many are waiting. */
bool video_push(struct video *video, const struct video_packet *packet);
/* How round the corners are, in points: outside them nothing is drawn. */
void video_set_corner(struct video *video, float corner);
/* Nobody is looking. Keep the picture on screen for a possible fade.
 * When the window comes back the host starts with a key picture. */
void video_rest(struct video *video, uint32_t showing);
/* The newest picture that is ready, or NULL. It is the caller's until given
 * back. An older one that was never taken is gone. */
struct video_image *video_take(struct video *video);
void video_give_back(struct video *video, struct video_image *image);
/* The last picture once more, grey and pale: number `showing`, or a newer one
 * if there is. What was handed in before counts no more, and the next has to be
 * a key picture. NULL: there is none. Like one taken, but without numbers. */
struct video_image *video_fade(struct video *video, uint32_t showing);
/* The number of the last picture that could not be used, once; 0: none. */
uint32_t video_broken(struct video *video);

#endif
