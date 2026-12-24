/* What a canvas's function did, in the order it did it: a byte that says what, and then
 * numbers (as floats) or a text (its length, and it). */
#ifndef QOO_WIDGET_OPS_H
#define QOO_WIDGET_OPS_H
enum op { OP_BEGIN = 1, OP_MOVE, OP_LINE, OP_ARC, OP_ELLIPSE, OP_ARCTO, OP_RECT, OP_ROUND, OP_CURVE,
	OP_QUAD, OP_CLOSE, OP_FILL, OP_FILL_ODD, OP_STROKE, OP_FILLRECT, OP_STROKERECT, OP_CLEARRECT, OP_TEXT,
	OP_STROKETEXT, OP_SAVE, OP_RESTORE, OP_TRANSLATE, OP_ROTATE, OP_SCALE, OP_MATRIX, OP_SETMATRIX, OP_CLIP,
	OP_FILLCOLOR, OP_STROKECOLOR, OP_FILLGRAD, OP_STROKEGRAD, OP_WIDTH, OP_CAP, OP_JOIN, OP_ALPHA, OP_DASH,
	OP_FONT, OP_ALIGN, OP_BASELINE, OP_PATH, OPS };
/* How many numbers come with each (-1: a text; -2: see there). */
static const signed char op_args[OPS] = {[OP_BEGIN] = 0, [OP_MOVE] = 2, [OP_LINE] = 2, [OP_ARC] = 6,
	[OP_ELLIPSE] = 8, [OP_ARCTO] = 5, [OP_RECT] = 4, [OP_ROUND] = 8, [OP_CURVE] = 6, [OP_QUAD] = 4,
	[OP_CLOSE] = 0, [OP_FILL] = 0, [OP_FILL_ODD] = 0, [OP_STROKE] = 0, [OP_FILLRECT] = 4,
	[OP_STROKERECT] = 4, [OP_CLEARRECT] = 4, [OP_TEXT] = -2, [OP_STROKETEXT] = -2, [OP_SAVE] = 0,
	[OP_RESTORE] = 0, [OP_TRANSLATE] = 2, [OP_ROTATE] = 1, [OP_SCALE] = 2, [OP_MATRIX] = 6,
	[OP_SETMATRIX] = 6, [OP_CLIP] = 0, [OP_FILLCOLOR] = 4, [OP_STROKECOLOR] = 4, [OP_FILLGRAD] = -2,
	[OP_STROKEGRAD] = -2, [OP_WIDTH] = 1, [OP_CAP] = 1, [OP_JOIN] = 1, [OP_ALPHA] = 1, [OP_DASH] = -2,
	[OP_FONT] = 4, [OP_ALIGN] = 1, [OP_BASELINE] = 1, [OP_PATH] = -1};
#endif
