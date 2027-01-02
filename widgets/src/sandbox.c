/*
 * A widget is somebody's program, or a model's. Before it is read, this process gives up
 * all it does not need: it can open typefaces and icons to read, and nothing else; it can
 * make no connection and start no program. What it has left are the two it came with: the
 * one to qoo, and the one to the hub, which decides what a widget may ask for.
 */
#include <errno.h>
#include <fcntl.h>
#include <fontconfig/fontconfig.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "rt.h"

#if defined(__x86_64__)
#define ARCH AUDIT_ARCH_X86_64
#elif defined(__aarch64__)
#define ARCH AUDIT_ARCH_AARCH64
#else
#error "widgets: no sandbox for this kind of processor yet"
#endif

static void readable(int rules, const char *path) {
	struct landlock_path_beneath_attr rule = {
		.allowed_access = LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_READ_DIR,
		.parent_fd = open(path, O_PATH | O_CLOEXEC),
	};
	if (rule.parent_fd < 0) return;
	syscall(SYS_landlock_add_rule, rules, LANDLOCK_RULE_PATH_BENEATH, &rule, 0);
	close(rule.parent_fd);
}

static bool files(const char *assets) {
	int abi = syscall(SYS_landlock_create_ruleset, NULL, 0, LANDLOCK_CREATE_RULESET_VERSION);
	if (abi < 1) return false;
	/* (As the kernel has it, whatever these headers know: files, connections, and from 6 on
	 * signals and sockets of others.) */
	struct { uint64_t files, net, scoped; } all = {
		.files = (1ull << (abi >= 5 ? 16 : abi >= 3 ? 15 : abi >= 2 ? 14 : 13)) - 1,
		.net = abi >= 4 ? 3 : 0, .scoped = abi >= 6 ? 3 : 0};
	int rules = syscall(SYS_landlock_create_ruleset, &all, abi >= 6 ? 24 : abi >= 4 ? 16 : 8, 0);
	if (rules < 0) return false;
	readable(rules, assets);
	readable(rules, "/usr/share/zoneinfo"); // (what time it is elsewhere, and here)
	readable(rules, "/etc/localtime");
	for (int cache = 0; cache < 2; cache++) {
		FcStrList *dirs = cache ? FcConfigGetCacheDirs(NULL) : FcConfigGetFontDirs(NULL);
		for (const FcChar8 *dir; dirs && (dir = FcStrListNext(dirs));) readable(rules, (const char *)dir);
		if (dirs) FcStrListDone(dirs);
	}
	bool ok = !syscall(SYS_landlock_restrict_self, rules, 0);
	close(rules);
	return ok;
}

#define LOAD(what) BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, what))
#define ALLOW(name) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_##name, 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)
#define NO(error) BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | (error))
/* Allowed, unless a number it is given has one of these bits. */
#define UNLESS(name, arg, bits) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_##name, 0, 4), LOAD(args[arg]), \
	BPF_JUMP(BPF_JMP | BPF_JSET | BPF_K, bits, 0, 1), NO(EPERM), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)
#define ONLY_WITH(name, arg, bits) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_##name, 0, 4), LOAD(args[arg]), \
	BPF_JUMP(BPF_JMP | BPF_JSET | BPF_K, bits, 1, 0), NO(EPERM), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)

/* Of fcntl what is about files of its own, and not that which sends signals to anybody. */
#define IF_IS(number, further) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, number, further, 0)
#define FCNTL BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_fcntl, 0, 11), LOAD(args[1]), \
	IF_IS(F_DUPFD, 8), IF_IS(F_GETFD, 7), IF_IS(F_SETFD, 6), IF_IS(F_GETFL, 5), IF_IS(F_SETFL, 4), \
	IF_IS(F_DUPFD_CLOEXEC, 3), IF_IS(1033 /* F_ADD_SEALS */, 2), IF_IS(1034 /* F_GET_SEALS */, 1), \
	NO(EPERM), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)

static bool calls(void) {
	struct sock_filter filter[] = {
		LOAD(arch), BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ARCH, 1, 0), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
		LOAD(nr),
		ALLOW(futex), ALLOW(ppoll), ALLOW(recvmsg), ALLOW(sendmsg), ALLOW(read), ALLOW(write), ALLOW(close),
		ALLOW(clock_gettime), ALLOW(munmap), ALLOW(madvise), ALLOW(brk), ALLOW(mremap), ALLOW(ftruncate), ALLOW(memfd_create),
		UNLESS(mmap, 2, PROT_EXEC), UNLESS(mprotect, 2, PROT_EXEC), UNLESS(openat, 2, O_WRONLY | O_RDWR | O_CREAT | O_TRUNC),
#ifdef __x86_64__
		ALLOW(poll), ALLOW(access), ALLOW(readlink), ALLOW(time),
#endif
		ALLOW(readv), ALLOW(writev), ALLOW(pread64), ALLOW(lseek), ALLOW(fstat), ALLOW(newfstatat), ALLOW(statx), FCNTL,
		ALLOW(getdents64), ALLOW(faccessat), ALLOW(faccessat2), ALLOW(readlinkat), ALLOW(dup), ALLOW(recvfrom),
		ALLOW(sendto), ALLOW(getrandom), ALLOW(gettimeofday), ALLOW(clock_nanosleep), ALLOW(nanosleep), ALLOW(clock_getres),
		ALLOW(rt_sigaction), ALLOW(rt_sigprocmask), ALLOW(rt_sigreturn), ALLOW(sigaltstack), ALLOW(restart_syscall),
		ALLOW(exit), ALLOW(exit_group), ALLOW(getpid), ALLOW(gettid), ALLOW(sched_yield), ALLOW(sched_getaffinity),
		ALLOW(set_robust_list), ALLOW(rseq), ALLOW(uname), ALLOW(sysinfo), ALLOW(getrusage), ALLOW(membarrier),
		/* (A thread of this very process, which Pango starts one of. In clone3 that cannot be
		 * seen from here, and without it the C library uses the other.) */
		ONLY_WITH(clone, 0, CLONE_THREAD),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_clone3, 0, 1), NO(ENOSYS),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_tgkill, 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
		NO(EPERM),
	};
	struct sock_fprog program = {.len = COUNT(filter), .filter = filter};
	return !syscall(SYS_seccomp, SECCOMP_SET_MODE_FILTER, SECCOMP_FILTER_FLAG_TSYNC, &program);
}

#ifdef __SANITIZE_ADDRESS__
/* (It looks for what was left behind with calls that are shut off here.) */
const char *__asan_default_options(void) { return "detect_leaks=0"; }
#endif

bool sandbox(const char *assets) {
	/* (These are for each by itself, and do not count everything: a file in memory that is not
	 * mapped, say. The lid on all of it is one that the hub puts there, where systemd is.)
	 * As many files as any other program, for all that it needs so few: nobody may send one over
	 * a socket while more than that are on their way for the same user, whoever sent those. With
	 * 64 a browser that was busy was enough, and a widget lost its line to qoo (ETOOMANYREFS). */
	__attribute__((unused)) struct rlimit none = {0, 0}, some = {1024, 1024}, much = {320u << 20, 320u << 20}, all = {1ull << 30, 1ull << 30}, file = {64u << 20, 64u << 20};
	setrlimit(RLIMIT_CORE, &none);
	setrlimit(RLIMIT_NOFILE, &some);
#ifndef __SANITIZE_ADDRESS__ // (that takes much more, for itself)
	setrlimit(RLIMIT_DATA, &much);
	setrlimit(RLIMIT_AS, &all); // (with what is shared, which that does not count)
	signal(SIGXFSZ, SIG_IGN);
	setrlimit(RLIMIT_FSIZE, &file);
#endif
	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) return false;
	prctl(PR_SET_DUMPABLE, 0);
	prctl(PR_SET_PDEATHSIG, SIGKILL); // (with the hub gone nobody would stop one that does not end)
	bool ok = files(assets);
	if (!ok) fprintf(stderr, "qoo-widget: this kernel cannot shut files off (Landlock)\n");
	return calls() && ok;
}
