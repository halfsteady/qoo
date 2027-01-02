/*
 * The bytes between qoo-mac and the host on the Mac: ../README.md, version 1.
 * Nothing in here knows about sockets or windows. What comes in is not
 * trusted: a reader never goes past the end, and says so when it had to.
 */
#ifndef QOO_MAC_WIRE_H
#define QOO_MAC_WIRE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define WIRE_MAGIC 0x514d4143u // "QMAC"
#define WIRE_MAJOR 1
#define WIRE_MINOR 0
#define WIRE_HEAD 12
#define WIRE_MORE 1u
#define WIRE_BODY_MAX (1u << 20)
#define WIRE_PART (64u << 10)
#define WIRE_WHOLE_MAX (32u << 20)
#define WIRE_NO_KEY 0xffffu
#define WIRE_SIDE_MAX 32768 // points

enum wire_kind {
	/* from the host */
	WIRE_HELLO = 0x001,
	WIRE_BYE = 0x002,
	WIRE_STATUS = 0x003,
	WIRE_APP = 0x010,
	WIRE_APP_ICON = 0x011,
	WIRE_APP_GONE = 0x012,
	WIRE_WINDOW = 0x020,
	WIRE_WINDOW_GONE = 0x021,
	WIRE_PICTURE = 0x022,
	WIRE_ASK = 0x023,
	WIRE_POINTER = 0x024,
	WIRE_NOTICE = 0x025,
	WIRE_RESULT = 0x026,
	WIRE_CLIP = 0x030,
	WIRE_CLIP_GET = 0x031,
	WIRE_CLIP_DATA = 0x032,
	WIRE_PONG = 0x050,
	WIRE_CARET = 0x8020, // (with WIRE_MAY_SKIP: it is only nice to have)
	WIRE_HANDOFF_STATE = 0x8021, // (these only if both sides say WIRE_FEATURE_HANDOFF)
	WIRE_MATCH = 0x8022,
	/* from the viewer */
	WIRE_V_HELLO = 0x101,
	WIRE_V_BYE = 0x102,
	WIRE_V_SHOW = 0x110,
	WIRE_V_OPEN = 0x111,
	WIRE_V_ICON = 0x112,
	WIRE_V_SIZE = 0x120,
	WIRE_V_CLOSE = 0x121,
	WIRE_V_SHOWN = 0x122,
	WIRE_V_DISMISS = 0x123,
	WIRE_V_REDRAW = 0x124,
	WIRE_V_LIVE = 0x125,
	WIRE_V_FOCUS = 0x130,
	WIRE_V_MOTION = 0x131,
	WIRE_V_BUTTON = 0x132,
	WIRE_V_SCROLL = 0x133,
	WIRE_V_KEY = 0x134,
	WIRE_V_LEAVE = 0x135,
	WIRE_V_CLIP = 0x140,
	WIRE_V_CLIP_GET = 0x141,
	WIRE_V_CLIP_DATA = 0x142,
	WIRE_V_PING = 0x150,
	WIRE_V_PLACE = 0x8126,
	WIRE_V_HANDOFF = 0x8136,
};
/* What there is to paste, and what became of asking for it. */
enum wire_clip { WIRE_CLIP_NOTHING, WIRE_CLIP_TEXT, WIRE_CLIP_THERE, WIRE_CLIP_COUNT };
enum wire_clip_result { WIRE_CLIP_HERE, WIRE_CLIP_GONE, WIRE_CLIP_TOO_LARGE };
enum wire_clipboard { WIRE_CLIPBOARD_PASTE = 1, WIRE_CLIPBOARD_COPY = 2 };
#define WIRE_FEATURE_HANDOFF 1u // "handoff-v1", in HELLO
#define WIRE_MAY_SKIP 0x8000u // a kind with this bit is news to us, and optional

enum wire_bye {
	WIRE_BYE_DONE,
	WIRE_BYE_VERSION,
	WIRE_BYE_BAD,
	WIRE_BYE_NOT_ALLOWED,
	WIRE_BYE_REPLACED,
};

enum wire_role {
	WIRE_ROLE_WINDOW,
	WIRE_ROLE_DIALOG,
	WIRE_ROLE_MENU,
	WIRE_ROLE_POPOVER,
	WIRE_ROLE_TOOLTIP,
	WIRE_ROLE_PANEL,
	WIRE_ROLE_COUNT,
};

enum wire_can {
	WIRE_CAN_RESIZE = 1,
	WIRE_CAN_CLOSE = 2,
	WIRE_CAN_MINIMIZE = 4,
	WIRE_ONLY_SHOWN = 8, // takes no input from here, whatever is switched on
};

enum wire_ask {
	WIRE_ASK_MOVE = 1,
	WIRE_ASK_MINIMIZE,
	WIRE_ASK_FULLSCREEN,
	WIRE_ASK_LEAVE_FULLSCREEN,
	WIRE_ASK_ZOOM,
	WIRE_ASK_FRONT,
	WIRE_ASK_ATTENTION,
};

enum wire_notice {
	WIRE_NOTICE_AT_THE_MAC = 1, // something opened that is not shown here
	WIRE_NOTICE_TOO_MUCH,       // more is shown than the Mac can keep up with
};

/* What became of a press, a key or a scroll. */
enum wire_result {
	WIRE_RESULT_PASSED_ON,
	WIRE_RESULT_NO_TURN,
	WIRE_RESULT_OLD_PICTURE,
	WIRE_RESULT_UNSUPPORTED,
	WIRE_RESULT_DROPPED,
	WIRE_RESULT_COUNT,
};

enum wire_codec { WIRE_H264 = 1 };

enum wire_held {
	WIRE_SHIFT = 1,
	WIRE_CONTROL = 2,
	WIRE_OPTION = 4,
	WIRE_COMMAND = 8,
	WIRE_CAPS = 16,
};

/* ---- reading ------------------------------------------------------------- */

struct wire_head {
	uint32_t size;
	uint16_t kind, flags;
	uint32_t id;
};

/* The head of a message, from WIRE_HEAD bytes. False: not one we can take. */
bool wire_read_head(const uint8_t *bytes, struct wire_head *head);

/* What is left of a body. Reading past its end gives zeros and sets `bad`. */
struct wire_in {
	const uint8_t *at, *end;
	bool bad;
};

struct wire_str {
	const char *text; // not ended by a zero
	uint16_t length;
};

uint8_t wire_u8(struct wire_in *in);
uint16_t wire_u16(struct wire_in *in);
uint32_t wire_u32(struct wire_in *in);
uint64_t wire_u64(struct wire_in *in);
float wire_f32(struct wire_in *in); // (never infinite or not a number)
struct wire_str wire_str(struct wire_in *in); // (always good UTF-8)
bool wire_is_text(const uint8_t *data, size_t size); // (good UTF-8)
/* How much of it fits in `most` bytes without cutting a letter in two. */
size_t wire_str_fit(struct wire_str s, size_t most);

struct wire_hello {
	uint16_t major, minor;
	struct wire_str program;
	uint32_t features; // 0: also from an older host
};
enum wire_input { WIRE_INPUT_FORBIDDEN, WIRE_INPUT_ALLOWED, WIRE_INPUT_NEVER };
struct wire_status {
	bool capture;
	uint8_t input;   // enum wire_input
	uint8_t session; // 0 in use, 1 locked, 2 asleep
	bool front;      // apps may be brought to the front
	uint8_t clipboard; // enum wire_clipboard: what is switched on
};
struct wire_app {
	struct wire_str bundle, name;
	bool running;
};
struct wire_window {
	uint32_t app, instance;
	uint32_t geometry; // goes up whenever the content lies differently
	uint32_t parent;
	uint8_t role, can;
	float x, y, width, height;
	float min_width, min_height, max_width, max_height;
	float corner; // how round it is
	struct wire_str title;
};
struct wire_picture {
	uint32_t number, geometry, serial;
	uint8_t codec;
	bool key;
	uint16_t width, height; // pixels
	float points_width, points_height;
	uint64_t captured;
	const uint8_t *data;
	size_t size;
};
#define WIRE_POINTER_DRAWN 255
struct wire_pointer {
	uint8_t shape; // cursor-shape-v1's number, 0 none, or the picture below
	uint16_t width, height, hot_x, hot_y;
	float scale;
	const uint8_t *rgba;
};

struct wire_notice_text {
	uint8_t what;
	struct wire_str text;
};
struct wire_outcome {
	uint32_t sequence;
	uint8_t result;
};
struct wire_caret {
	float x, y, height; // in the window; height 0: there is none to be seen
	uint32_t geometry;
};
/* How it is with using that window on the Mac itself. */
enum wire_handoff {
	WIRE_HANDOFF_NONE,
	WIRE_HANDOFF_OFFERED,
	WIRE_HANDOFF_PENDING,
	WIRE_HANDOFF_AWAY,
	WIRE_HANDOFF_COUNT,
};
struct wire_handoff_state {
	uint8_t state;     // enum wire_handoff
	uint32_t sequence; // of the request it answers, or 0
};
struct wire_match {
	uint32_t generation;
	bool show;
	char digits[7]; // (ended by a zero; empty if it is not shown)
};

/* Each: false if the body is short or says something impossible. */
bool wire_get_hello(struct wire_in in, struct wire_hello *out);
bool wire_get_status(struct wire_in in, struct wire_status *out);
bool wire_get_app(struct wire_in in, struct wire_app *out);
bool wire_get_window(struct wire_in in, struct wire_window *out);
bool wire_get_picture(struct wire_in in, struct wire_picture *out);
bool wire_get_pointer(struct wire_in in, struct wire_pointer *out);
bool wire_get_notice(struct wire_in in, struct wire_notice_text *out);
bool wire_get_result(struct wire_in in, struct wire_outcome *out);
bool wire_get_caret(struct wire_in in, struct wire_caret *out);
bool wire_get_handoff_state(struct wire_in in, struct wire_handoff_state *out);
bool wire_get_match(struct wire_in in, struct wire_match *out);

/* ---- writing ------------------------------------------------------------- */

/* Bytes that grow. */
struct wire_out {
	uint8_t *data;
	size_t size, room;
	size_t start; // of the message being written
};

void wire_begin(struct wire_out *out, enum wire_kind kind, uint32_t id);
void wire_put_u8(struct wire_out *out, uint8_t v);
void wire_put_u16(struct wire_out *out, uint16_t v);
void wire_put_u32(struct wire_out *out, uint32_t v);
void wire_put_u64(struct wire_out *out, uint64_t v);
void wire_put_f32(struct wire_out *out, float v);
void wire_put_str(struct wire_out *out, const char *text);
void wire_put_bytes(struct wire_out *out, const void *data, size_t size);
/* Ends the message; one with a long body becomes several. */
void wire_end(struct wire_out *out);
void wire_free(struct wire_out *out);

#endif
