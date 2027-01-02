/* The wire on its own: long messages in parts, and bodies made of anything. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "wire.h"

#define CHECK(what) do { \
	if (!(what)) { \
		fprintf(stderr, "%s:%d: not so: %s\n", __FILE__, __LINE__, #what); \
		exit(1); \
	} \
} while (0)

static void test_parts(void) {
	static const size_t sizes[] = { 0, 1, WIRE_PART - 1, WIRE_PART, WIRE_PART + 1,
		2 * WIRE_PART, 5 * WIRE_PART + 77 };
	for (size_t i = 0; i < sizeof(sizes) / sizeof(sizes[0]); i++) {
		size_t size = sizes[i], got = 0;
		uint8_t *body = malloc(size + 1);
		for (size_t k = 0; k < size; k++) {
			body[k] = (uint8_t)(k * 7 + k / 251);
		}
		struct wire_out out = {0};
		wire_begin(&out, WIRE_V_LEAVE, 5); // (one before it stays as it is)
		wire_end(&out);
		wire_begin(&out, WIRE_V_CLIP_DATA, 9);
		wire_put_bytes(&out, body, size);
		wire_end(&out);
		size_t at = WIRE_HEAD;
		bool more = true;
		while (more) {
			struct wire_head head;
			CHECK(at + WIRE_HEAD <= out.size && wire_read_head(out.data + at, &head));
			CHECK(head.kind == WIRE_V_CLIP_DATA && head.id == 9);
			CHECK(head.size <= WIRE_PART && at + WIRE_HEAD + head.size <= out.size);
			CHECK(!memcmp(out.data + at + WIRE_HEAD, body + got, head.size));
			got += head.size;
			at += WIRE_HEAD + head.size;
			more = head.flags & WIRE_MORE;
		}
		CHECK(got == size && at == out.size);
		wire_free(&out);
		free(body);
	}
}

static void test_strings(void) {
	/* One too long is cut between two letters. */
	char *text = malloc(70001);
	for (int i = 0; i < 70000; i += 2) {
		memcpy(text + i, "é", 2);
	}
	text[70000] = '\0';
	struct wire_out out = {0};
	wire_begin(&out, WIRE_V_BYE, 0);
	wire_put_str(&out, text);
	struct wire_in in = { out.data + WIRE_HEAD, out.data + out.size, false };
	struct wire_str s = wire_str(&in);
	CHECK(!in.bad && s.length == 65534 && in.at == in.end);
	wire_free(&out);
	free(text);
	/* One that says it is longer than there is. */
	static const uint8_t lies[] = { 0, 9, 'a', 'b' };
	in = (struct wire_in){ lies, lies + sizeof(lies), false };
	s = wire_str(&in);
	CHECK(in.bad && s.length == 0 && s.text);
	CHECK(wire_u64(&in) == 0 && in.bad);
	/* Only letters are taken, and none is cut in two. */
	static const struct {
		const char *text;
		bool good;
	} letters[] = {
		{ "", true }, { "a", true }, { "\xc3\xa9", true }, { "\xe2\x82\xac", true },
		{ "\xf0\x9f\x98\x80", true }, { "\xed\x9f\xbf", true },
		{ "\xff", false }, { "\xa9", false }, { "a\xc3", false },
		{ "\xe2\x82", false }, { "\xc0\x80", false }, { "\xe0\x80\x80", false },
		{ "\xed\xa0\x80", false }, { "\xf0\x80\x80\x80", false },
		{ "\xf4\x90\x80\x80", false }, { "\xf5\x80\x80\x80", false },
	};
	for (size_t i = 0; i < sizeof(letters) / sizeof(letters[0]); i++) {
		struct wire_out one = {0};
		wire_put_str(&one, letters[i].text);
		in = (struct wire_in){ one.data, one.data + one.size, false };
		s = wire_str(&in);
		CHECK(in.bad == !letters[i].good);
		CHECK(s.length == (letters[i].good ? strlen(letters[i].text) : 0));
		wire_free(&one);
	}
	s = (struct wire_str){ "a\xe2\x82\xac", 4 };
	CHECK(wire_str_fit(s, 4) == 4 && wire_str_fit(s, 9) == 4);
	CHECK(wire_str_fit(s, 3) == 1 && wire_str_fit(s, 1) == 1 && wire_str_fit(s, 0) == 0);
}

/* Reads everything a body gave, so that a checker sees a wrong pointer. */
static unsigned touch(const void *data, size_t size) {
	unsigned sum = 0;
	for (size_t i = 0; i < size; i++) {
		sum += ((const uint8_t *)data)[i];
	}
	return sum;
}

static unsigned read_all(struct wire_in in) {
	unsigned sum = 0;
	struct wire_hello hello;
	struct wire_status status;
	struct wire_app app;
	struct wire_window window;
	struct wire_picture picture;
	struct wire_pointer pointer;
	struct wire_notice_text notice;
	struct wire_outcome outcome;
	struct wire_caret caret;
	struct wire_handoff_state handoff;
	struct wire_match match;
	if (wire_get_hello(in, &hello)) {
		sum += touch(hello.program.text, hello.program.length);
	}
	if (wire_get_status(in, &status)) {
		CHECK(status.input <= WIRE_INPUT_NEVER && status.session <= 2);
		sum += status.clipboard;
	}
	if (wire_get_app(in, &app)) {
		sum += touch(app.bundle.text, app.bundle.length);
		sum += touch(app.name.text, app.name.length);
	}
	if (wire_get_window(in, &window)) {
		sum += touch(window.title.text, window.title.length);
		CHECK(window.role < WIRE_ROLE_COUNT && window.width >= 1 &&
			window.width <= 32768 && window.corner * 2 <= window.width &&
			window.instance && window.geometry);
	}
	if (wire_get_picture(in, &picture)) {
		sum += touch(picture.data, picture.size);
		CHECK(picture.size && picture.points_width >= 1 && picture.number &&
			picture.width * picture.height <= 36000000);
	}
	if (wire_get_pointer(in, &pointer) && pointer.shape == 255) {
		sum += touch(pointer.rgba, (size_t)pointer.width * pointer.height * 4);
	}
	if (wire_get_notice(in, &notice)) {
		sum += touch(notice.text.text, notice.text.length);
	}
	if (wire_get_result(in, &outcome)) {
		CHECK(outcome.sequence && outcome.result < WIRE_RESULT_COUNT);
	}
	if (wire_get_caret(in, &caret)) {
		CHECK(caret.height >= 0 && caret.height <= 32768 && !isnan(caret.x + caret.y));
	}
	if (wire_get_handoff_state(in, &handoff)) {
		CHECK(handoff.state < WIRE_HANDOFF_COUNT);
	}
	if (wire_get_match(in, &match)) {
		CHECK(match.generation && strlen(match.digits) == (match.show ? 6 : 0) &&
			strspn(match.digits, "0123456789") == strlen(match.digits));
	}
	return sum;
}

/* What an older host leaves out, and the numbers that are compared. */
static void test_handoff(void) {
	struct wire_out out = {0};
	wire_put_u32(&out, WIRE_MAGIC);
	wire_put_u32(&out, 0x10000);
	wire_put_str(&out, "host 1");
	size_t old = out.size;
	wire_put_u32(&out, WIRE_FEATURE_HANDOFF | 0x80);
	struct wire_hello hello;
	CHECK(wire_get_hello((struct wire_in){ out.data, out.data + old, false }, &hello) &&
		hello.features == 0);
	CHECK(wire_get_hello((struct wire_in){ out.data, out.data + out.size, false }, &hello) &&
		hello.features == 0x81);
	CHECK(!wire_get_hello((struct wire_in){ out.data, out.data + old + 2, false }, &hello));
	wire_put_u16(&out, 7); // (and what a newer one adds)
	CHECK(wire_get_hello((struct wire_in){ out.data, out.data + out.size, false }, &hello) &&
		hello.features == 0x81);
	wire_free(&out);
	static const uint8_t state[6] = { WIRE_HANDOFF_AWAY, 0, 0, 0, 45 };
	for (size_t size = 0; size <= sizeof(state); size++) { // (exactly five)
		struct wire_handoff_state is;
		CHECK(wire_get_handoff_state((struct wire_in){ state, state + size, false }, &is) ==
			(size == 5));
		CHECK(size != 5 || (is.state == WIRE_HANDOFF_AWAY && is.sequence == 45));
	}
	static const uint8_t result[6] = { 0, 0, 0, 45, WIRE_RESULT_DROPPED };
	for (size_t size = 0; size <= sizeof(result); size++) { // (that one may get longer)
		struct wire_outcome is;
		CHECK(wire_get_result((struct wire_in){ result, result + size, false }, &is) ==
			(size >= 5));
	}
	static const struct {
		const char *bytes;
		size_t size;
		bool good, show;
	} said[] = {
		{ "\0\0\0\1\1" "004217", 11, true, true }, { "\0\0\0\1\0", 5, true, false },
		{ "\0\0\0\1\1" "00421", 10, false, false }, { "\0\0\0\1", 4, false, false },
		{ "\0\0\0\0\1" "004217", 11, false, false }, { "\0\0\0\1\2" "004217", 11, false, false },
		{ "\0\0\0\1\1" " 04217", 11, false, false }, { "\0\0\0\1\1" "0042\0007", 11, false, false },
		{ "\0\0\0\1\1" "0042170", 12, false, false }, { "\0\0\0\1\1" "004217", 12, false, false },
		{ "\0\0\0\1\0\0", 6, false, false }, { "\0\0\0\1\0" "004217", 11, false, false },
	};
	for (size_t i = 0; i < sizeof(said) / sizeof(said[0]); i++) {
		const uint8_t *at = (const uint8_t *)said[i].bytes;
		struct wire_match match;
		bool good = wire_get_match((struct wire_in){ at, at + said[i].size, false }, &match);
		CHECK(good == said[i].good);
		CHECK(!good || (match.show == said[i].show && match.generation == 1 &&
			!strcmp(match.digits, match.show ? "004217" : "")));
	}
}

/* Good bodies with a few bytes changed or missing get further into the
 * readers than noise does; both are tried. */
static void test_anything(void) {
	struct wire_out good[4] = {0};
	wire_put_u32(&good[0], WIRE_MAGIC);
	wire_put_u32(&good[0], 0x10000);
	wire_put_str(&good[0], "host 1");
	for (int i = 0; i < 4; i++) {
		wire_put_u32(&good[1], i < 3); // app, instance, geometry; no parent
	}
	wire_put_u16(&good[1], 0x0007);
	for (int i = 0; i < 9; i++) {
		wire_put_f32(&good[1], (float)(i < 8 ? i * 10 + 1 : 5));
	}
	wire_put_str(&good[1], "a title");
	for (int i = 0; i < 3; i++) {
		wire_put_u32(&good[2], 1);
	}
	wire_put_u16(&good[2], 0x0101);
	wire_put_u32(&good[2], 0x00100010);
	wire_put_f32(&good[2], 16);
	wire_put_f32(&good[2], 16);
	wire_put_u64(&good[2], 99);
	wire_put_bytes(&good[2], "picture", 7);
	wire_put_u8(&good[3], 255);
	for (int i = 0; i < 4; i++) {
		wire_put_u16(&good[3], i < 2 ? 4 : 1);
	}
	wire_put_f32(&good[3], 2);
	for (int i = 0; i < 64; i++) {
		wire_put_u8(&good[3], (uint8_t)i);
	}
	struct wire_window window;
	struct wire_picture picture;
	CHECK(wire_get_window((struct wire_in){ good[1].data, good[1].data + good[1].size,
		false }, &window) && window.title.length == 7);
	CHECK(wire_get_picture((struct wire_in){ good[2].data, good[2].data + good[2].size,
		false }, &picture) && picture.size == 7);

	srand(7);
	unsigned sum = 0;
	for (int round = 0; round < 400000; round++) {
		const struct wire_out *from = &good[rand() % 4];
		bool noise = rand() % 8 == 0;
		size_t size = noise ? (size_t)rand() % 80 : (size_t)rand() % (from->size + 1);
		if (rand() % 2 && !noise) {
			size = from->size;
		}
		uint8_t *body = malloc(size ? size : 1); // (exactly: a checker sees one too far)
		for (size_t i = 0; i < size; i++) {
			body[i] = noise ? (uint8_t)rand() : from->data[i];
		}
		for (int i = rand() % 4; i > 0 && size; i--) {
			body[(size_t)rand() % size] = (uint8_t)rand();
		}
		sum += read_all((struct wire_in){ body, body + size, false });
		free(body);
	}
	CHECK(sum != 0);
	for (int i = 0; i < 4; i++) {
		wire_free(&good[i]);
	}
}

int main(void) {
	test_parts();
	test_strings();
	test_handoff();
	test_anything();
	puts("wire: all fine");
	return 0;
}
