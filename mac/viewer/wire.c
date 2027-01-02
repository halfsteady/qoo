#include "wire.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

/* ---- reading ------------------------------------------------------------- */

static const uint8_t *take(struct wire_in *in, size_t count) {
	static const uint8_t zeros[8];
	if (in->bad || (size_t)(in->end - in->at) < count) {
		in->bad = true;
		in->at = in->end;
		return count <= sizeof(zeros) ? zeros : NULL;
	}
	const uint8_t *at = in->at;
	in->at += count;
	return at;
}

static uint64_t number(struct wire_in *in, int bytes) {
	const uint8_t *at = take(in, (size_t)bytes);
	uint64_t v = 0;
	for (int i = 0; i < bytes; i++) {
		v = v << 8 | at[i];
	}
	return v;
}

uint8_t wire_u8(struct wire_in *in) {
	return (uint8_t)number(in, 1);
}

uint16_t wire_u16(struct wire_in *in) {
	return (uint16_t)number(in, 2);
}

uint32_t wire_u32(struct wire_in *in) {
	return (uint32_t)number(in, 4);
}

uint64_t wire_u64(struct wire_in *in) {
	return number(in, 8);
}

float wire_f32(struct wire_in *in) {
	uint32_t bits = wire_u32(in);
	float v;
	memcpy(&v, &bits, sizeof(v));
	if (!isfinite(v)) {
		in->bad = true;
		return 0;
	}
	return v;
}

/* How many bytes the letter at `at` has. 0: it is none. */
static size_t letter(const uint8_t *at, size_t left) {
	size_t count = at[0] < 0x80 ? 1 : at[0] >= 0xc2 && at[0] < 0xe0 ? 2 :
		(at[0] & 0xf0) == 0xe0 ? 3 : at[0] >= 0xf0 && at[0] < 0xf5 ? 4 : 0;
	if (count > left) {
		return 0;
	}
	for (size_t i = 1; i < count; i++) {
		if ((at[i] & 0xc0) != 0x80) {
			return 0;
		}
	}
	/* Longer than need be, half of a pair, or past the last there is. */
	if ((at[0] == 0xe0 && at[1] < 0xa0) || (at[0] == 0xed && at[1] > 0x9f) ||
			(at[0] == 0xf0 && at[1] < 0x90) || (at[0] == 0xf4 && at[1] > 0x8f)) {
		return 0;
	}
	return count;
}

bool wire_is_text(const uint8_t *data, size_t size) {
	for (size_t at = 0, count; at < size; at += count) {
		count = letter(data + at, size - at);
		if (!count) {
			return false;
		}
	}
	return true;
}

struct wire_str wire_str(struct wire_in *in) {
	struct wire_str s = { .length = wire_u16(in) };
	s.text = (const char *)take(in, s.length);
	in->bad = in->bad || !wire_is_text((const uint8_t *)s.text, s.length);
	if (in->bad) {
		s = (struct wire_str){ .text = "" };
	}
	return s;
}

size_t wire_str_fit(struct wire_str s, size_t most) {
	if (s.length <= most) {
		return s.length;
	}
	while (most && ((unsigned char)s.text[most] & 0xc0) == 0x80) {
		most--;
	}
	return most;
}

bool wire_read_head(const uint8_t *bytes, struct wire_head *head) {
	struct wire_in in = { bytes, bytes + WIRE_HEAD, false };
	head->size = wire_u32(&in);
	head->kind = wire_u16(&in);
	head->flags = wire_u16(&in);
	head->id = wire_u32(&in);
	return head->size <= WIRE_BODY_MAX;
}

bool wire_get_hello(struct wire_in in, struct wire_hello *out) {
	uint32_t magic = wire_u32(&in);
	out->major = wire_u16(&in);
	out->minor = wire_u16(&in);
	out->program = wire_str(&in);
	out->features = in.at < in.end ? wire_u32(&in) : 0; // (an older host has none)
	return !in.bad && magic == WIRE_MAGIC;
}

bool wire_get_status(struct wire_in in, struct wire_status *out) {
	out->capture = wire_u8(&in);
	out->input = wire_u8(&in);
	out->session = wire_u8(&in);
	out->front = wire_u8(&in);
	out->clipboard = in.at < in.end ? wire_u8(&in) : 0; // (an older host has none)
	return !in.bad && out->input <= WIRE_INPUT_NEVER && out->session <= 2;
}

bool wire_get_app(struct wire_in in, struct wire_app *out) {
	out->bundle = wire_str(&in);
	out->name = wire_str(&in);
	out->running = wire_u8(&in);
	return !in.bad;
}

/* A length on a screen, or none. */
static bool extent(float v) {
	return v >= 0 && v <= WIRE_SIDE_MAX;
}

bool wire_get_window(struct wire_in in, struct wire_window *out) {
	out->app = wire_u32(&in);
	out->instance = wire_u32(&in);
	out->geometry = wire_u32(&in);
	out->parent = wire_u32(&in);
	out->role = wire_u8(&in);
	out->can = wire_u8(&in);
	out->x = wire_f32(&in);
	out->y = wire_f32(&in);
	out->width = wire_f32(&in);
	out->height = wire_f32(&in);
	out->min_width = wire_f32(&in);
	out->min_height = wire_f32(&in);
	out->max_width = wire_f32(&in);
	out->max_height = wire_f32(&in);
	out->corner = wire_f32(&in);
	out->title = wire_str(&in);
	return !in.bad && out->app && out->instance && out->geometry &&
		out->role < WIRE_ROLE_COUNT &&
		fabsf(out->x) <= 65536 && fabsf(out->y) <= 65536 &&
		out->width >= 1 && extent(out->width) &&
		out->height >= 1 && extent(out->height) &&
		extent(out->min_width) && extent(out->min_height) &&
		extent(out->max_width) && extent(out->max_height) &&
		out->corner >= 0 && out->corner * 2 <= fminf(out->width, out->height);
}

bool wire_get_picture(struct wire_in in, struct wire_picture *out) {
	out->number = wire_u32(&in);
	out->geometry = wire_u32(&in);
	out->serial = wire_u32(&in);
	out->codec = wire_u8(&in);
	out->key = wire_u8(&in);
	out->width = wire_u16(&in);
	out->height = wire_u16(&in);
	out->points_width = wire_f32(&in);
	out->points_height = wire_f32(&in);
	out->captured = wire_u64(&in);
	out->data = in.at;
	out->size = (size_t)(in.end - in.at);
	return !in.bad && out->number && out->geometry && out->size > 0 &&
		out->width >= 2 && out->width <= 16384 &&
		out->height >= 2 && out->height <= 16384 &&
		(uint32_t)out->width * out->height <= 36000000 &&
		out->points_width >= 1 && extent(out->points_width) &&
		out->points_height >= 1 && extent(out->points_height);
}

bool wire_get_pointer(struct wire_in in, struct wire_pointer *out) {
	*out = (struct wire_pointer){ .shape = wire_u8(&in), .scale = 1 };
	if (out->shape != WIRE_POINTER_DRAWN) {
		return !in.bad;
	}
	out->width = wire_u16(&in);
	out->height = wire_u16(&in);
	out->hot_x = wire_u16(&in);
	out->hot_y = wire_u16(&in);
	out->scale = wire_f32(&in);
	out->rgba = in.at;
	return !in.bad && out->width >= 1 && out->height >= 1 &&
		out->width <= 512 && out->height <= 512 &&
		out->hot_x < out->width && out->hot_y < out->height &&
		out->scale >= 0.5f && out->scale <= 8 &&
		(size_t)(in.end - in.at) >= (size_t)out->width * out->height * 4;
}

bool wire_get_notice(struct wire_in in, struct wire_notice_text *out) {
	out->what = wire_u8(&in);
	out->text = wire_str(&in);
	return !in.bad;
}

bool wire_get_result(struct wire_in in, struct wire_outcome *out) {
	out->sequence = wire_u32(&in);
	out->result = wire_u8(&in);
	return !in.bad && out->sequence && out->result < WIRE_RESULT_COUNT;
}

bool wire_get_caret(struct wire_in in, struct wire_caret *out) {
	out->x = wire_f32(&in);
	out->y = wire_f32(&in);
	out->height = wire_f32(&in);
	out->geometry = wire_u32(&in);
	return !in.bad && extent(out->height); // (outside of the window is not wrong)
}

/* (These two are as long as they are: what decides whether a Mac is gone over to is not to have
 * a part that one side does not know about. Everything else may get longer.) */
bool wire_get_handoff_state(struct wire_in in, struct wire_handoff_state *out) {
	out->state = wire_u8(&in);
	out->sequence = wire_u32(&in);
	return !in.bad && in.at == in.end && out->state < WIRE_HANDOFF_COUNT;
}

bool wire_get_match(struct wire_in in, struct wire_match *out) {
	*out = (struct wire_match){ .generation = wire_u32(&in) };
	uint8_t show = wire_u8(&in);
	out->show = show;
	bool digits = true;
	for (int i = 0; i < 6 && show; i++) {
		out->digits[i] = (char)wire_u8(&in);
		digits = digits && out->digits[i] >= '0' && out->digits[i] <= '9';
	}
	return !in.bad && in.at == in.end && out->generation && show <= 1 && digits;
}

/* ---- writing ------------------------------------------------------------- */

static uint8_t *grow(struct wire_out *out, size_t count) {
	if (out->size + count > out->room) {
		out->room = (out->size + count) * 2;
		out->data = realloc(out->data, out->room);
		if (!out->data) {
			abort();
		}
	}
	uint8_t *at = out->data + out->size;
	out->size += count;
	return at;
}

static void store(uint8_t *at, uint64_t v, int bytes) {
	for (int i = 0; i < bytes; i++) {
		at[i] = (uint8_t)(v >> 8 * (bytes - 1 - i));
	}
}

static void put(struct wire_out *out, uint64_t v, int bytes) {
	store(grow(out, (size_t)bytes), v, bytes);
}

void wire_put_u8(struct wire_out *out, uint8_t v) {
	put(out, v, 1);
}

void wire_put_u16(struct wire_out *out, uint16_t v) {
	put(out, v, 2);
}

void wire_put_u32(struct wire_out *out, uint32_t v) {
	put(out, v, 4);
}

void wire_put_u64(struct wire_out *out, uint64_t v) {
	put(out, v, 8);
}

void wire_put_f32(struct wire_out *out, float v) {
	uint32_t bits;
	memcpy(&bits, &v, sizeof(bits));
	put(out, bits, 4);
}

void wire_put_bytes(struct wire_out *out, const void *data, size_t size) {
	if (size) {
		memcpy(grow(out, size), data, size);
	}
}

void wire_put_str(struct wire_out *out, const char *text) {
	size_t length = strlen(text);
	if (length > UINT16_MAX) {
		length = UINT16_MAX;
		while (length && ((unsigned char)text[length] & 0xc0) == 0x80) {
			length--; // (not in the middle of a letter)
		}
	}
	wire_put_u16(out, (uint16_t)length);
	wire_put_bytes(out, text, length);
}

static void put_head(uint8_t *at, size_t size, uint16_t kind, uint16_t flags,
		uint32_t id) {
	store(at, size, 4);
	store(at + 4, kind, 2);
	store(at + 6, flags, 2);
	store(at + 8, id, 4);
}

void wire_begin(struct wire_out *out, enum wire_kind kind, uint32_t id) {
	out->start = out->size;
	put_head(grow(out, WIRE_HEAD), 0, (uint16_t)kind, 0, id);
}

void wire_end(struct wire_out *out) {
	struct wire_head head;
	wire_read_head(out->data + out->start, &head);
	size_t body = out->size - out->start - WIRE_HEAD;
	size_t parts = body ? (body + WIRE_PART - 1) / WIRE_PART : 1;
	/* Make room for the heads in between, and move the parts apart from the
	 * last one on, so that none lands on one that has yet to move. */
	grow(out, (parts - 1) * WIRE_HEAD);
	uint8_t *first = out->data + out->start;
	for (size_t i = parts; i-- > 0;) {
		size_t size = i == parts - 1 ? body - i * WIRE_PART : WIRE_PART;
		uint8_t *to = first + i * (WIRE_PART + WIRE_HEAD);
		memmove(to + WIRE_HEAD, first + WIRE_HEAD + i * WIRE_PART, size);
		put_head(to, size, head.kind, i == parts - 1 ? 0 : WIRE_MORE, head.id);
	}
}

void wire_free(struct wire_out *out) {
	free(out->data);
	*out = (struct wire_out){0};
}
