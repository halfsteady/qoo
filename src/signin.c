/* Who somebody is, when that is more than a name they typed.
 *
 * The page people come in by (scripts/qoo-door) can be told whose machine is at the
 * other end (scripts/qoo-gate). That is an account, such as "ts:123", and a login,
 * such as "alex@example.com". A person here is tied to the account: what they may do
 * is so wherever they come from and whatever they are called, and nobody else gets
 * it by using their name. The login is there to be read. It decides nothing: two
 * accounts can have the same one.
 *
 * Somebody new is asked about first, unless Settings say that they may come in.
 *
 * And the owner can have as many accounts besides their own as they like, each with a name
 * and rights of its own: one for work, one to watch films. Nobody signs in to those. Whoever
 * has signed in as the owner can come in as one of them, and nobody else can. */
#include <ctype.h>
#include <sys/random.h>

#include "qoo.h"

#define NAMED "qoo:" // how the accounts begin that are only named here

#define ASK_MS 120000    // how long the question stays up
#define ASK_AGAIN 60000  // and how soon after it was put they can put it again

static const char *const entry_names[] = {"in", "asked", "out"};

struct qoo_person *qoo_person_by_account(struct qoo_server *server,
		const char *account) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (account[0] && !strcmp(who->account, account)) {
			return who;
		}
	}
	return NULL;
}

/* One word, of signs that the settings can keep. */
static bool word_ok(const char *word, size_t size) {
	size_t n = strlen(word);
	for (const char *p = word; *p; p++) {
		if (*p <= ' ' || *p > '~' || strchr("|,=\"\\", *p)) {
			return false;
		}
	}
	return n > 0 && n < size;
}

/* Is that one of the owner's accounts, with no more than a name? */
bool qoo_person_named(const struct qoo_person *who) {
	return !strncmp(who->account, NAMED, strlen(NAMED));
}

/* May somebody new come in at once, or is that asked first? */
bool qoo_signin_open(struct qoo_server *server) {
	const char *how = qoo_setting_get(server, "people.new");
	return how && !strcmp(how, "in");
}

/* What is kept of it with the person: "|account=ts:123|login=alex@example.com|admin|
 * out". (An
 * admin only if it is certain who that is.) */
void qoo_signin_save(struct qoo_person *who, char *text, size_t size) {
	text[0] = '\0';
	if (who->account[0]) {
		snprintf(text, size, "|account=%s%s%s%s%s%s%s", who->account, who->login[0] ? "|login=" : "",
			who->login, who->admin ? "|admin" : "", who->owner ? "|owner" : "",
			who->entry != QOO_ENTRY_IN ? "|" : "",
			who->entry != QOO_ENTRY_IN ? entry_names[who->entry] : "");
	}
}

/* One of those words. (Read in any order: what goes with an account counts once
 * that is known, see qoo_signin_loaded.) */
void qoo_signin_load(struct qoo_person *who, const char *word) {
	if (!strncmp(word, "account=", 8)) {
		if (word_ok(word + 8, sizeof(who->account)) &&
				!qoo_person_by_account(who->server, word + 8)) {
			snprintf(who->account, sizeof(who->account), "%s", word + 8);
		}
	} else if (!strncmp(word, "login=", 6)) {
		if (word_ok(word + 6, sizeof(who->login))) {
			snprintf(who->login, sizeof(who->login), "%s", word + 6);
		}
	} else if (!strcmp(word, "admin")) {
		who->admin = true;
	} else if (!strcmp(word, "owner")) {
		who->owner = !qoo_people_owned(who->server);
	} else if (!strcmp(word, "asked")) {
		who->entry = QOO_ENTRY_ASKED;
	} else if (!strcmp(word, "out")) {
		who->entry = QOO_ENTRY_OUT;
	}
}

void qoo_signin_loaded(struct qoo_person *who) {
	who->entry = qoo_person_named(who) ? QOO_ENTRY_IN : who->entry;
	who->admin = who->admin && who->account[0] && who->entry == QOO_ENTRY_IN;
	who->owner = who->owner && who->admin;
	if (!who->account[0]) {
		who->login[0] = '\0';
	}
}

void qoo_signin_write(struct qoo_person *who, FILE *out) {
	const char *words[] = {"account", who->account, "login", who->login};
	for (int i = 0; i < 4; i += 2) {
		fprintf(out, ",\"%s\":", words[i]);
		if (words[i + 1][0]) {
			qoo_json_string(out, words[i + 1]);
		} else {
			fputs("null", out);
		}
	}
	fprintf(out, ",\"entry\":\"%s\"", entry_names[who->entry]);
}

/* A name that nobody has: theirs, or with a number after it. */
static void name_for(struct qoo_server *server, const char *login, const char *name,
		char *to, size_t size) {
	char clean[sizeof(((struct qoo_person *)0)->name)], local[64];
	qoo_person_clean(clean, sizeof(clean), name);
	if (!clean[0]) {
		snprintf(local, sizeof(local), "%.*s", (int)strcspn(login, "@"), login);
		qoo_person_clean(clean, sizeof(clean), local[0] ? local : "Somebody");
	}
	snprintf(to, size, "%s", clean);
	for (int n = 2; n < 100 && qoo_person_by_name(server, to); n++) {
		char most[sizeof(clean) - 4], with[sizeof(most) + 12];
		qoo_text_copy(most, sizeof(most), clean); // (which cuts no letter in two)
		snprintf(with, sizeof(with), "%s %d", most, n);
		qoo_person_clean(to, size, with); // (as it will be: is that one free?)
	}
}

/* What is offered at the door, both in People and on the main screen.
 * A new person's default is taken when they ask, not when somebody answers. */
void qoo_signin_rights(enum qoo_level level, char *text, size_t size) {
	char can[96];
	if (level == QOO_USUAL) {
		snprintf(can, sizeof(can), "use every window");
	} else if (level == QOO_OPEN) {
		snprintf(text, size, "Can only open apps with your files.");
		return;
	} else {
		qoo_level_words(level, "every window", "them", can, sizeof(can));
	}
	snprintf(text, size, "Can %s%s.", can, qoo_has(level, QOO_OPEN) ? " and open apps with your files" : "");
}

/* Put the question to whoever is at the main screen. */
static void ask(struct qoo_person *who) {
	struct qoo_server *server = who->server;
	uint32_t now = qoo_now_msec();
	if (server->locked || (who->asked_at && now - who->asked_at < ASK_AGAIN)) {
		return; // (it is in Settings all the while)
	}
	/* (Somebody else can have the same login, from another provider.) */
	struct qoo_person *other;
	const char *same = "";
	size_t name = strlen(who->name);
	while (name > 0 && (isdigit((unsigned char)who->name[name - 1]) || who->name[name - 1] == ' ')) {
		name--; // (the number that was put after a name somebody had already)
	}
	wl_list_for_each(other, &server->people, link) {
		if (other != who && other->account[0] && !strcmp(other->login, who->login)) {
			same = "This is NOT the one who is known here by that: it is another account.\n";
			break;
		} else if (other != who && !other->account[0] && other->stays && name > 0 &&
				!strncmp(other->name, who->name, name) && !other->name[name]) {
			same = "Somebody was here before who only said that this is their name. What "
				"they may do is not what this one may do.\n";
		}
	}
	char summary[96], body[560], rights[160];
	qoo_signin_rights(who->level, rights, sizeof(rights));
	snprintf(summary, sizeof(summary), "Let %s in?", who->name);
	snprintf(body, sizeof(body), "%s\n%s%s", who->login, same, rights);
	/* (What is on the button says whom it is for: there may be two of these.) */
	char yes[24];
	snprintf(yes, sizeof(yes), strlen(who->name) > 14 ? "Let them in" : "Let %s in", who->name);
	if (who->asked) {
		qoo_notify_dismiss(server, who->asked);
	}
	who->asked = qoo_notify_ask(server, who->name, "Keep out", yes, summary, body, ASK_MS);
	who->asked_at = now;
	qoo_banner_signin(server, who->asked);
}

/* They may come in, or are asked about, or may not: then they are shown out.
 * (Not the last admin here: false.) */
bool qoo_person_enter(struct qoo_person *who, enum qoo_entry entry) {
	struct qoo_server *server = who->server;
	uint32_t asked = who->asked;
	if (entry != QOO_ENTRY_IN && (who->admin || qoo_person_head(who)) &&
			!qoo_person_admin(who, false)) {
		return false;
	}
	who->entry = entry;
	who->asked = 0;
	if (asked) {
		qoo_notify_dismiss(server, asked);
	}
	if (entry != QOO_ENTRY_IN) {
		qoo_audience_close(server, qoo_audience_of(who));
	}
	qoo_people_save(server);
	qoo_panel_update(server);
	return true;
}

/* Somebody at the main screen has answered. */
void qoo_signin_answer(struct qoo_server *server, uint32_t toast, bool allow) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (toast && who->asked == toast) {
			who->asked = 0; // (it puts itself away)
			qoo_person_enter(who, allow ? QOO_ENTRY_IN : QOO_ENTRY_OUT);
			return;
		}
	}
}

/* That question is not there any more. */
void qoo_signin_closed(struct qoo_server *server, uint32_t toast) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		who->asked = who->asked == toast ? 0 : who->asked;
	}
}

/* "named NAME": the owner's account of that name, or a new one. NULL, and why. */
struct qoo_person *qoo_person_make(struct qoo_server *server, const char *name,
		const char **why) {
	char clean[sizeof(((struct qoo_person *)0)->name)];
	uint8_t random[8];
	qoo_person_clean(clean, sizeof(clean), name);
	struct qoo_person *who = qoo_person_by_name(server, clean);
	if (!qoo_people_owned(server)) {
		*why = "Named accounts are for whoever this machine belongs to, once they have signed in.";
		return NULL;
	} else if (!clean[0] || strcmp(clean, name)) {
		*why = QOO_NO_NAME;
		return NULL;
	} else if (who) {
		*why = "Somebody is called that already. Choose another name.";
		return qoo_person_named(who) ? who : NULL;
	} else if (getrandom(random, sizeof(random), 0) != (ssize_t)sizeof(random)) {
		*why = "It could not be made.";
		return NULL;
	}
	who = qoo_person_known(server, clean, false);
	if (!who) {
		*why = "Too many people are known here. In Qooers, one who is not here can be forgotten.";
		return NULL;
	}
	size_t n = (size_t)snprintf(who->account, sizeof(who->account), NAMED);
	for (size_t i = 0; i < sizeof(random); i++) {
		n += (size_t)snprintf(who->account + n, sizeof(who->account) - n, "%02x", random[i]);
	}
	qoo_people_save(server);
	qoo_panel_update(server);
	return who;
}

/* Whoever is in as one of those is not any more. */
static void close_named(struct qoo_server *server) {
	struct qoo_person *who, *next; // (one who has gone is the last in the list then)
	wl_list_for_each_safe(who, next, &server->people, link) {
		if (qoo_person_named(who)) {
			qoo_audience_close(server, qoo_audience_of(who));
		}
	}
}

/* "signed [owner] ACCOUNT LOGIN NAME": somebody who has proved to be that is at the door.
 * NULL, and why. The owner of this machine is an admin for good, and is not asked about. */
struct qoo_person *qoo_person_signed(struct qoo_server *server, char *rest,
		const char **why) {
	char *account = qoo_next_word(&rest);
	bool owner = !strcmp(account, "owner");
	account = owner ? qoo_next_word(&rest) : account;
	char *login = qoo_next_word(&rest);
	if (!word_ok(account, sizeof(((struct qoo_person *)0)->account)) || !login[0] ||
			!strncmp(account, NAMED, strlen(NAMED))) { // (nobody signs in to those)
		*why = "usage: person signed [owner] ACCOUNT LOGIN NAME";
		return NULL;
	} else if (!word_ok(login, sizeof(((struct qoo_person *)0)->login))) {
		*why = "This login cannot be used here: it is too long, or has unusual letters in it.";
		return NULL;
	}
	struct qoo_person *who = qoo_person_by_account(server, account);
	if (!who) {
		char name[sizeof(who->name)];
		name_for(server, login, rest, name, sizeof(name));
		who = qoo_person_by_name(server, name) ? NULL : qoo_person_known(server, name, owner);
		if (!who || who->account[0]) { // (nobody becomes somebody who is known)
			*why = "Too many people are known here. At the main screen, in Settings, under "
				"Qooers, one who is not here can be forgotten.";
			return NULL;
		}
		snprintf(who->account, sizeof(who->account), "%s", account);
		snprintf(who->login, sizeof(who->login), "%s", login);
		who->entry = owner || qoo_signin_open(server) ? QOO_ENTRY_IN : QOO_ENTRY_ASKED;
		qoo_people_save(server);
		qoo_panel_update(server);
	} else if (strcmp(who->login, login)) { // (they have another address now)
		snprintf(who->login, sizeof(who->login), "%s", login);
		qoo_people_save(server);
		who->asked_at = who->asked ? 0 : who->asked_at; // (the question says the old one)
	}
	if (owner && (who->entry != QOO_ENTRY_IN || !who->admin || !who->owner)) {
		struct qoo_person *other;
		bool another = false;
		wl_list_for_each(other, &server->people, link) {
			another = another || (other->owner && other != who);
			other->owner = other == who; // (it is one person's; it may have been another's)
		}
		wl_list_for_each(other, &server->people, link) {
			if (!other->admin && qoo_person_head(other)) { // (the main screen is theirs now)
				qoo_person_admin(other, true);
			}
		}
		qoo_person_enter(who, QOO_ENTRY_IN);
		qoo_person_admin(who, true);
		if (another) {
			close_named(server);
		}
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			if (cursor->who->seat) { // (that screen has a name now: qoo_person_called)
				qoo_cursor_redraw(cursor);
			}
		}
		qoo_panel_update(server);
	} else if (who->entry == QOO_ENTRY_ASKED) {
		ask(who);
	}
	return who;
}
