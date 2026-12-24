/*
 * What people should know: on stderr, and for one who started us where nobody
 * reads that (from a launcher) also as a notification in qoo.
 */
#ifndef QOO_MAC_SAY_H
#define QOO_MAC_SAY_H

/* From now on with notifications, about this Mac. */
void say_with_notifications(const char *mac);
/* One thing, without a line end. */
__attribute__((format(printf, 1, 2))) void say(const char *format, ...);
/* Lines that are complete, such as an answer from another qoo-mac. */
void say_lines(const char *text);
/* Only as a notification: a terminal has said it better already. */
__attribute__((format(printf, 1, 2))) void say_apart(const char *format, ...);

#endif
