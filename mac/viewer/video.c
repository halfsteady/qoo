#include "video.h"

#include <libavcodec/avcodec.h>
#include <libavutil/pixdesc.h>
#include <libswscale/swscale.h>
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define PIXELS_MAX 37000000 // what the wire allows, and what a coder pads it with
#define WAITING 8 // the host sends two; more than this is not our host

enum image_state { FREE, FILLING, READY, TAKEN };

struct waiting {
	AVPacket *packet;
	struct video_packet about;
};

struct video {
	pthread_t thread;
	pthread_mutex_t lock;
	pthread_cond_t changed;
	int wake_fd;
	bool stop;
	bool busy, dropping; // it has a picture in hand; and nobody wants that any more
	bool rest; // release the decoder and spare pixels before the next job
	uint32_t keep;
	uint32_t broken; // the last picture that could not be used
	float corner;
	struct waiting waiting[WAITING];
	int nwaiting;
	struct video_image images[VIDEO_IMAGES];
	enum image_state state[VIDEO_IMAGES];

	/* the thread's own */
	AVCodecContext *decoder;
	AVFrame *frame, *latest;
	struct SwsContext *scaler;
	unsigned made; // counts the pieces of memory given out
};

static uint64_t now_usec(void) {
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return (uint64_t)t.tv_sec * 1000000 + (uint64_t)t.tv_nsec / 1000;
}

/* ---- pixels --------------------------------------------------------------- */

static bool image_fit(struct video *video, struct video_image *image, int width,
		int height) {
	int stride = (width * 4 + 63) & ~63; // (what the converter likes)
	size_t size = (size_t)stride * (size_t)height;
	if (image->width == width && image->height == height && image->pixels) {
		return true;
	}
	if (size > image->room || size < image->room / 4) {
		if (image->pixels) {
			munmap(image->pixels, image->room);
			close(image->fd);
			image->pixels = NULL;
		}
		image->fd = memfd_create("qoo-mac", MFD_CLOEXEC | MFD_ALLOW_SEALING);
		void *map = MAP_FAILED;
		if (image->fd >= 0 && ftruncate(image->fd, (off_t)size) == 0) {
			map = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, image->fd, 0);
		}
		if (map == MAP_FAILED) {
			if (image->fd >= 0) {
				close(image->fd);
			}
			image->room = 0;
			image->width = 0;
			return false;
		}
		image->pixels = map;
		image->room = size;
	}
	image->width = width;
	image->height = height;
	image->stride = stride;
	image->made = ++video->made;
	return true;
}

/* A picture has no see-through parts, but a Mac window has round corners.
 * Cut them out again, with soft edges. */
static void cut_corners(struct video_image *image, double radius) {
	int width = (int)ceil(image->seen_width), height = (int)ceil(image->seen_height);
	int r = (int)ceil(radius);
	if (r < 1 || r * 2 > width || r * 2 > height) {
		return;
	}
	for (int y = 0; y < r; y++) {
		for (int x = 0; x < r; x++) {
			double away = hypot(radius - x - 0.5, radius - y - 0.5);
			double cover = radius - away + 0.5;
			if (cover >= 1) {
				break; // (inside, and so is the rest of this row)
			}
			unsigned part = cover <= 0 ? 0 : (unsigned)(cover * 255);
			int xs[2] = { x, width - 1 - x };
			int ys[2] = { y, height - 1 - y };
			for (int i = 0; i < 4; i++) {
				uint8_t *p = image->pixels + ys[i / 2] * image->stride + xs[i % 2] * 4;
				for (int c = 0; c < 3; c++) {
					p[c] = (uint8_t)(p[c] * part / 255);
				}
				p[3] = (uint8_t)part;
			}
		}
	}
}

static bool convert(struct video *video, struct video_image *image) {
	AVFrame *f = video->frame;
	if (!image_fit(video, image, f->width, f->height)) {
		return false;
	}
	video->scaler = sws_getCachedContext(video->scaler, f->width, f->height,
		f->format, f->width, f->height, AV_PIX_FMT_BGRA,
		SWS_BILINEAR, NULL, NULL, NULL); // (exact rounding takes four times as long)
	if (!video->scaler) {
		return false;
	}
	const int *matrix = sws_getCoefficients(
		f->colorspace == AVCOL_SPC_SMPTE170M ? SWS_CS_ITU601 : SWS_CS_ITU709);
	sws_setColorspaceDetails(video->scaler, matrix,
		f->color_range == AVCOL_RANGE_JPEG, matrix, 1, 0, 1 << 16, 1 << 16);
	uint8_t *to[4] = { image->pixels };
	int strides[4] = { image->stride };
	return sws_scale(video->scaler, (const uint8_t *const *)f->data, f->linesize,
		0, f->height, to, strides) == f->height;
}

/* ---- the thread ------------------------------------------------------------ */

static bool decoder_open(struct video *video) {
	const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_H264);
	video->decoder = codec ? avcodec_alloc_context3(codec) : NULL;
	if (!video->decoder) {
		return false;
	}
	video->decoder->flags |= AV_CODEC_FLAG_LOW_DELAY;
	video->decoder->thread_type = FF_THREAD_SLICE; // (by frame would add delay)
	video->decoder->thread_count = 2;
	video->decoder->max_pixels = PIXELS_MAX;
	/* A damaged picture is asked for again, not made up. */
	video->decoder->err_recognition = AV_EF_CRCCHECK | AV_EF_BITSTREAM |
		AV_EF_BUFFER | AV_EF_EXPLODE;
	return avcodec_open2(video->decoder, codec, NULL) == 0;
}

/* A picture to draw into: one nobody has, or one nobody took in time. Waits
 * for the compositor to be done with one. */
static int image_free(struct video *video) {
	while (!video->stop && !video->dropping && !video->rest) {
		int found = -1;
		for (int i = 0; i < VIDEO_IMAGES; i++) {
			if (video->state[i] == FREE) {
				return i;
			}
			if (video->state[i] == READY) {
				found = i;
			}
		}
		if (found >= 0) {
			return found;
		}
		pthread_cond_wait(&video->changed, &video->lock);
	}
	return -1;
}

static void *video_run(void *data) {
	struct video *video = data;
	bool lost = true; // waiting for a key picture
	pthread_mutex_lock(&video->lock);
	while (true) {
		while (!video->stop && !video->nwaiting && !video->rest) {
			pthread_cond_wait(&video->changed, &video->lock);
		}
		if (video->stop) {
			break;
		}
		if (video->rest) {
			video->rest = false;
			video->broken = 0;
			for (int i = 0; i < VIDEO_IMAGES; i++) {
				struct video_image *image = &video->images[i];
				if (video->state[i] == TAKEN) continue;
				video->state[i] = FREE;
				if (image->pixels && image->number != video->keep) {
					// Return the pages, keeping the compositor's mapping valid.
					madvise(image->pixels, image->room, MADV_REMOVE);
					image->number = 0;
				}
			}
			pthread_mutex_unlock(&video->lock);
			av_frame_unref(video->frame);
			avcodec_free_context(&video->decoder);
			lost = true;
			pthread_mutex_lock(&video->lock);
			continue;
		}
		struct waiting job = video->waiting[0];
		video->nwaiting--;
		memmove(video->waiting, video->waiting + 1,
			(size_t)video->nwaiting * sizeof(job));
		video->busy = true;
		pthread_mutex_unlock(&video->lock);

		uint64_t start = now_usec();
		bool got = false;
		if (!video->decoder && job.about.key && !decoder_open(video)) {
			avcodec_free_context(&video->decoder);
		}
		if (video->decoder && (!lost || job.about.key)) {
			lost = avcodec_send_packet(video->decoder, job.packet) < 0;
			while (!lost && avcodec_receive_frame(video->decoder, video->latest) == 0) {
				av_frame_unref(video->frame); // (asking for more empties `latest`)
				av_frame_move_ref(video->frame, video->latest);
				got = true;
			}
			if (got && (video->frame->decode_error_flags ||
					(video->frame->flags & AV_FRAME_FLAG_CORRUPT) ||
					video->frame->width != job.about.width ||
					video->frame->height != job.about.height)) {
				got = false;
			}
			if (!got) {
				lost = true;
				avcodec_flush_buffers(video->decoder);
			}
		}
		av_packet_free(&job.packet);

		pthread_mutex_lock(&video->lock);
		int at = got ? image_free(video) : -1;
		if (at >= 0) {
			struct video_image *image = &video->images[at];
			float corner = video->corner;
			video->state[at] = FILLING;
			image->number = 0; // (what it was is no longer in it)
			pthread_mutex_unlock(&video->lock);
			bool fine = convert(video, image);
			if (fine) {
				image->seen_width = job.about.seen_width;
				image->seen_height = job.about.seen_height;
				cut_corners(image,
					(double)corner * image->seen_width / job.about.points_width);
				image->corner = (double)corner;
				image->number = job.about.number;
				image->geometry = job.about.geometry;
				image->serial = job.about.serial;
				image->points_width = job.about.points_width;
				image->points_height = job.about.points_height;
				image->decode_usec = (uint32_t)(now_usec() - start);
			}
			pthread_mutex_lock(&video->lock);
			for (int i = 0; fine && i < VIDEO_IMAGES; i++) {
				if (video->state[i] == READY) {
					video->state[i] = FREE; // an older one, never shown
				}
			}
			video->state[at] = fine ? READY : FREE;
			got = fine;
		}
		if (!got) {
			video->broken = job.about.number;
		}
		video->busy = false;
		pthread_cond_broadcast(&video->changed);
		uint64_t one = 1;
		if (write(video->wake_fd, &one, sizeof(one)) < 0) {
			// (it is full: whoever reads it has been told)
		}
	}
	pthread_mutex_unlock(&video->lock);
	return NULL;
}

/* ---- for the others ------------------------------------------------------- */

struct video *video_create(int wake_fd) {
	av_log_set_level(AV_LOG_FATAL);
	struct video *video = calloc(1, sizeof(*video));
	if (!video) {
		return NULL;
	}
	video->frame = av_frame_alloc();
	video->latest = av_frame_alloc();
	video->wake_fd = wake_fd;
	pthread_mutex_init(&video->lock, NULL);
	pthread_cond_init(&video->changed, NULL);
	if (!video->frame || !video->latest ||
			pthread_create(&video->thread, NULL, video_run, video) != 0) {
		av_frame_free(&video->frame);
		av_frame_free(&video->latest);
		free(video);
		return NULL;
	}
	return video;
}

void video_destroy(struct video *video) {
	if (!video) {
		return;
	}
	pthread_mutex_lock(&video->lock);
	video->stop = true;
	pthread_cond_broadcast(&video->changed);
	pthread_mutex_unlock(&video->lock);
	pthread_join(video->thread, NULL);
	for (int i = 0; i < video->nwaiting; i++) {
		av_packet_free(&video->waiting[i].packet);
	}
	for (int i = 0; i < VIDEO_IMAGES; i++) {
		if (video->images[i].pixels) {
			munmap(video->images[i].pixels, video->images[i].room);
			close(video->images[i].fd);
		}
	}
	avcodec_free_context(&video->decoder);
	av_frame_free(&video->frame);
	av_frame_free(&video->latest);
	sws_freeContext(video->scaler);
	pthread_cond_destroy(&video->changed);
	pthread_mutex_destroy(&video->lock);
	free(video);
}

bool video_push(struct video *video, const struct video_packet *about) {
	AVPacket *packet = av_packet_alloc();
	if (!packet || about->size > INT32_MAX ||
			av_new_packet(packet, (int)about->size) != 0) {
		av_packet_free(&packet);
		return false;
	}
	memcpy(packet->data, about->data, about->size);
	pthread_mutex_lock(&video->lock);
	bool room = video->nwaiting < WAITING;
	if (room) {
		struct waiting *w = &video->waiting[video->nwaiting++];
		w->packet = packet;
		w->about = *about;
		w->about.data = NULL;
		pthread_cond_broadcast(&video->changed);
	}
	pthread_mutex_unlock(&video->lock);
	if (!room) {
		av_packet_free(&packet);
	}
	return room;
}

void video_set_corner(struct video *video, float corner) {
	pthread_mutex_lock(&video->lock);
	video->corner = corner;
	pthread_mutex_unlock(&video->lock);
}

void video_rest(struct video *video, uint32_t showing) {
	pthread_mutex_lock(&video->lock);
	for (int i = 0; i < video->nwaiting; i++) {
		av_packet_free(&video->waiting[i].packet);
	}
	video->nwaiting = 0;
	video->keep = showing;
	video->rest = true;
	pthread_cond_broadcast(&video->changed);
	pthread_mutex_unlock(&video->lock);
}

struct video_image *video_take(struct video *video) {
	struct video_image *image = NULL;
	pthread_mutex_lock(&video->lock);
	for (int i = 0; i < VIDEO_IMAGES; i++) {
		if (!video->rest && video->state[i] == READY) {
			video->state[i] = TAKEN;
			image = &video->images[i];
		}
	}
	pthread_mutex_unlock(&video->lock);
	return image;
}

void video_give_back(struct video *video, struct video_image *image) {
	pthread_mutex_lock(&video->lock);
	video->state[image - video->images] = FREE;
	pthread_cond_broadcast(&video->changed);
	pthread_mutex_unlock(&video->lock);
}

/* Grey, and with little between light and dark. (The colours of a see-through
 * pixel are as faint as it is, so the grey has to be too.) */
static void fade(const struct video_image *from, struct video_image *to) {
	size_t size = (size_t)from->stride * (size_t)from->height;
	const uint8_t *in = from->pixels;
	uint8_t *out = to->pixels;
	for (size_t i = 0; i < size; i += 4) {
		unsigned light = (29u * in[i] + 150u * in[i + 1] + 77u * in[i + 2]) >> 8;
		uint8_t grey = (uint8_t)(light / 2 + in[i + 3] / 4u);
		out[i + 3] = in[i + 3];
		out[i] = out[i + 1] = out[i + 2] = grey;
	}
}

struct video_image *video_fade(struct video *video, uint32_t showing) {
	pthread_mutex_lock(&video->lock);
	for (int i = 0; i < video->nwaiting; i++) {
		av_packet_free(&video->waiting[i].packet);
	}
	video->nwaiting = 0;
	video->dropping = true;
	pthread_cond_broadcast(&video->changed);
	while (video->busy) {
		pthread_cond_wait(&video->changed, &video->lock);
	}
	video->dropping = false;
	video->broken = 0;
	/* The thread sleeps for as long as we have the lock: all of it is ours. */
	int from = -1, to = -1;
	for (int i = 0; i < VIDEO_IMAGES; i++) {
		if (video->state[i] == READY ||
				(from < 0 && showing && video->images[i].number == showing)) {
			from = i;
		}
	}
	if (from >= 0 && video->state[from] != TAKEN) {
		to = from;
	}
	for (int i = 0; from >= 0 && to < 0 && i < VIDEO_IMAGES; i++) {
		if (video->state[i] == FREE && image_fit(video, &video->images[i],
				video->images[from].width, video->images[from].height)) {
			to = i;
		}
	}
	struct video_image *image = to < 0 ? NULL : &video->images[to];
	if (image) {
		const struct video_image *source = &video->images[from];
		fade(source, image);
		image->seen_width = source->seen_width;
		image->seen_height = source->seen_height;
		image->points_width = source->points_width;
		image->points_height = source->points_height;
		image->corner = source->corner;
		image->serial = source->serial;
		image->number = image->geometry = image->decode_usec = 0;
		video->state[to] = TAKEN;
	}
	pthread_mutex_unlock(&video->lock);
	return image;
}

uint32_t video_broken(struct video *video) {
	pthread_mutex_lock(&video->lock);
	uint32_t broken = video->broken;
	video->broken = 0;
	pthread_mutex_unlock(&video->lock);
	return broken;
}
