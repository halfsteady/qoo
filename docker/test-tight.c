/* Feed NeatVNC the union of changes since the last picture sent. Read the
 * Tight rectangles as a viewer would, keeping its picture and zlib streams
 * even when several intervening pictures never made it to the encoder. */
#undef NDEBUG
#include <aml.h>
#include <arpa/inet.h>
#include <assert.h>
#include <drm_fourcc.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <turbojpeg.h>
#include <zlib.h>

#include "damage-refinery.h"
#include "enc/encoder.h"
#include "neatvnc.h"
#include "pixels.h"

enum { stride = 224, rows = 145, lossless = 10 };
static unsigned char source[rows][stride][4], viewer[rows][stride][3], fresh[rows][stride][3];
static struct encoder *encoder;
static struct nvnc_fb *fb;
static struct encoded_frame *frame;
static struct damage_refinery refinery;
static pixman_region16_t damage;
static z_stream streams[4];
static tjhandle compressor, decoder;
static int width, height, quality;

static void ready(struct encoder *enc, struct encoded_frame *result) {
	encoded_frame_ref(result);
	frame = result;
}

/* Use nearest-neighbour chroma upsampling on both sides so interpolation
 * across a crop edge cannot affect the comparison. The 16-pixel grid keeps
 * even 4:2:0 on the same JPEG blocks as a single, freshly encoded picture. */
static void compare(void) {
	if (quality == lossless) {
		for (int y = 0; y < height; ++y)
			for (int x = 0; x < width; ++x)
				memcpy(fresh[y][x], source[y][x], 3);
	} else {
		unsigned char *jpeg = NULL;
		unsigned long size = 0;
		assert(!tjCompress2(compressor, source[0][0], width, 4 * stride, height,
			TJPF_RGBX, &jpeg, &size, quality == 9 ? TJSAMP_444 : TJSAMP_420,
			11 * quality + 1, TJFLAG_FASTDCT));
		assert(!tjDecompress2(decoder, jpeg, size, fresh[0][0], width, 3 * stride,
			height, TJPF_RGB, TJFLAG_FASTUPSAMPLE));
		tjFree(jpeg);
	}
	for (int y = 0; y < height; ++y)
		assert(!memcmp(viewer[y], fresh[y], 3 * width));
}

static void send_picture(int count, int area) {
	frame = NULL;
	assert(!encoder_encode(encoder, fb, &damage));
	while (!frame) {
		aml_poll(aml_get_default(), 1000000);
		aml_dispatch(aml_get_default());
	}
	assert(count < 0 || frame->n_rects == count);
	count = frame->n_rects;
	unsigned char *p = frame->buf.payload, *end = p + frame->buf.size;
	int sent = 0;
	for (int i = 0; i < count; ++i) {
		struct rfb_server_fb_rect rect;
		assert(end - p >= (int)sizeof(rect) + 4);
		memcpy(&rect, p, sizeof(rect));
		p += sizeof(rect);
		assert(ntohl(rect.encoding) == RFB_ENCODING_TIGHT);
		int x = ntohs(rect.x), y = ntohs(rect.y);
		int w = ntohs(rect.width), h = ntohs(rect.height);
		assert(w && h && x + w <= width && y + h <= height);
		assert((x % 64) + w <= 64 && (y % 64) + h <= 64);
		int grid = quality == lossless ? 64 : 16;
		assert(x % grid == 0 && y % grid == 0);
		assert((w % grid == 0 || x + w == width) && (h % grid == 0 || y + h == height));
		sent += w * h;
		pixman_region16_t covered;
		pixman_region_init_rect(&covered, x, y, w, h);
		pixman_region_subtract(&damage, &damage, &covered);
		pixman_region_fini(&covered);

		int type = *p++;
		unsigned size = *p++ & 127;
		if (p[-1] & 128) {
			size |= (*p++ & 127) << 7;
			if (p[-1] & 128)
				size |= *p++ << 14;
		}
		assert(end - p >= size);
		if (quality == lossless) {
			assert(type == (x / 64 % 4) << 4);
			z_stream *zs = &streams[type >> 4];
			unsigned char rgb[64 * 64 * 3 + 1];
			zs->next_in = p;
			zs->avail_in = size;
			zs->next_out = rgb;
			zs->avail_out = sizeof(rgb);
			assert(inflate(zs, Z_SYNC_FLUSH) == Z_OK);
			assert(!zs->avail_in && zs->next_out == rgb + 3 * w * h);
			for (int row = 0; row < h; ++row)
				memcpy(viewer[y + row][x], rgb + row * w * 3, w * 3);
		} else {
			int jw, jh, sampling, space;
			assert(type == 0x90);
			assert(!tjDecompressHeader3(decoder, p, size, &jw, &jh, &sampling, &space));
			assert(jw == w && jh == h);
			assert(!tjDecompress2(decoder, p, size, viewer[y][x], w, 3 * stride,
				h, TJPF_RGB, TJFLAG_FASTUPSAMPLE));
		}
		p += size;
	}
	assert(p == end);
	encoded_frame_unref(frame);
	compare();
	assert(!pixman_region_not_empty(&damage));
	assert(area < 0 || sent == area);
}

/* The compositor may flag the whole picture on every change. Accumulate
 * the actual differences for a viewer that has yet to request a frame. */
static void refine(void) {
	pixman_region16_t hint, changed;
	pixman_region_init_rect(&hint, 0, 0, width, height);
	pixman_region_init(&changed);
	damage_refine(&refinery, &changed, &hint, fb);
	pixman_region_union(&damage, &damage, &changed);
	pixman_region_fini(&changed);
	pixman_region_fini(&hint);
}

static void change(int x, int y) {
	for (int c = 0; c < 3; ++c)
		source[y][x][c] ^= 255;
}

static void picture(int x, int y) {
	change(x, y);
	refine();
}

static void exercise(int w, int h) {
	width = w;
	height = h;
	fb = nvnc_fb_from_buffer(source, w, h, DRM_FORMAT_XBGR8888, stride);
	assert(fb);
	memset(viewer, 0, sizeof(viewer));
	for (int y = 0; y < h; ++y)
		for (int x = 0; x < w; ++x)
			for (int c = 0; c < 3; ++c)
				source[y][x][c] = (x * (3 + c) + y * (7 - c)) % 96;
	assert(!damage_refinery_resize(&refinery, w, h));
	refine();
	send_picture(((w + 63) / 64) * ((h + 63) / 64), w * h);

	int grid = quality == lossless ? 64 : 16;
	picture(35, 21);
	send_picture(1, grid * grid);

	/* Skip two pictures. Both extremes of this one cell must survive. */
	picture(15, 15);
	picture(16, 16);
	picture(47, 31);
	send_picture(1, quality == lossless ? 64 * 64 : 48 * 32);

	picture(w - 1, h - 1);
	send_picture(1, (w % grid) * (h % grid));

	/* Different delays, scattered changes and several changes to the same
	 * tile before the old picture has been acknowledged. */
	uint32_t seed = 391;
	for (int i = 0; i < 20; i++) {
		for (int j = 0; j <= i % 5; j++) {
			seed = seed * 1664525u + 1013904223u;
			picture((seed >> 16) % w, (seed & 65535) % h);
		}
		send_picture(-1, -1);
	}

	/* Also exercise the encoder with damage that hasn't been rounded. */
	for (int y = 63; y <= 64; ++y)
		for (int x = 63; x <= 64; ++x) {
			change(x, y);
			pixman_region_union_rect(&damage, &damage, x, y, 1, 1);
		}
	send_picture(4, quality == lossless ? (w < 128 ? w : 128) * (h < 128 ? h : 128)
	                                   : 4 * 16 * 16);

	nvnc_fb_unref(fb);
}

int main(void) {
	alarm(30);
	struct aml *loop = aml_new();
	aml_set_default(loop);
	compressor = tjInitCompress();
	decoder = tjInitDecompress();
	pixman_region_init(&damage);
	assert(!damage_refinery_init(&refinery, 211, 145));
	for (int i = 0; i < 4; ++i)
		assert(inflateInit(&streams[i]) == Z_OK);
	struct rfb_pixel_format format = {0};
	assert(!rfb_pixfmt_from_fourcc(&format, DRM_FORMAT_XBGR8888));
	encoder = encoder_new(RFB_ENCODING_TIGHT, 211, 145);
	assert(encoder);
	encoder->on_done = ready;
	encoder_set_output_format(encoder, &format);
	for (quality = 8; quality <= lossless; ++quality) {
		encoder_set_quality(encoder, quality);
		exercise(211, 145);
		exercise(111, 85);
	}
	encoder_unref(encoder);
	for (int i = 0; i < 4; ++i)
		inflateEnd(&streams[i]);
	damage_refinery_destroy(&refinery);
	pixman_region_fini(&damage);
	tjDestroy(compressor);
	tjDestroy(decoder);
	aml_unref(loop);
	puts("Tight JPEG and lossless updates match a fresh picture");
}
