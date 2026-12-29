"""The fleet guard's reading of sed (#808) against the GNU sed installed, on
generated scripts and argument lists.

Scripts: GNU sed compiles every script before it reads a line, and with no
input it runs nothing, so `sed -n -e SCRIPT </dev/null` says whether sed
accepts a script, `--sandbox` (which refuses e, r and w as it compiles) says
whether it holds an e (the generator writes no r or w), and the files a script
creates in an empty folder are the ones its w commands name (the second
generator writes no e or r). Each script sed accepts must read here (no false
refusal), with the same e and the same files; a script sed refuses runs
nothing and may read either way. Each runs in the C locale and in C.UTF-8.

Options: for each generated argument list, if sed compiles an e (with
POSIXLY_CORRECT set or not), the guard's reading must show an e or refuse;
if sed compiles no e and runs clean either way, the guard must not refuse.
Run: python3 -I fleet/guard/test_sed.py [N] [SEED]
"""

import importlib.util
import os
import pwd
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SED = shutil.which("sed", path="/usr/bin:/bin")


def load():
    folder = Path(os.environ.get("GUARD_MODULE_DIR", HERE))
    spec = importlib.util.spec_from_file_location("fleet_guard_sed", folder / "fleet_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Pieces of sed's grammar and the bytes it reads specially: delimiters,
# escapes, newlines, blocks, labels, addresses, comments, text commands, a
# byte past ASCII.
TOKENS_E = [
    "s", "/", "|", ",", "e", "e", ";", ";", "\\", "\\", "\n", " ", "\t", "a", "i", "c", "{", "}", "!", "1", "2",
    "0", "$", "~", "+", "#", "b", "t", "T", ":", "y", "p", "g", "I", "M", "m", "q", "Q", "l", "L", "x", "=", "d",
    "D", "n", "N", "z", "F", "v", "&", "\r", "G", "h", "H", "P", "%", "é", "\\n", "s/a/b/", "s|x|y|g", "1e",
    "e x", ";e", "a\\", "\\%a%", "y/ab/cd/", "/xe/", "s/a/b/e", "x;", "1,$", "0,/a/", "1~2", "$!", "{p", "s/a\\/",
    "s/\\n/", "a x", "b x", ":x", "#n\n", "\\\n", "e;", "s e e ", "I,", "M ", " e\n", "\v", "\f", "}e", "#e",
    "[", "]", "[^", "[/]", "[]", "[:", ":]", "[.", ".]", "[=", "=]", "[:alpha:]", "s/x[", "]/e", "[|]", "s|[|",
]  # fmt: skip
TOKENS_W = [
    "w", "W", " ", "f", "g", "s/a/b/", "s/a/b/w", "s|a|b|w ", "p", ";", "\n", "\\", "}", "{", "#", "1", "$", "!",
    "a", "i", "x", "t", "b", ":", "y/a/b/", "\t", "q", "/dev/stdout", "s/a\\/b/c/w", "w f", "w g;h", "a w x\n",
    "[", "]", "[/]", "[^", "s/x[/]/", "[:", ":]",
]  # fmt: skip
OPTS = [
    "-n", "-e", "SE", "SP", "--expression=SE", "--e=SE", "--expr", "-i", "-iefoo", "-ie", "-l", "5", "--line-len",
    "--line-length=5", "-f", "sfp", "--file=sfp", "--fi=sfp", "--", "-s", "-E", "-r", "-z", "-u", "-b", "--posix",
    "--debug", "--in-place", "--in-place=.b", "-ne", "-nl5", "f", "-", "--quiet", "--silent", "--s", "--null",
    "--zero", "-nesSE", "--help", "--version", "-V", "-Q", "--nope",
]  # fmt: skip
SE = "v\n1e true"  # v turns GNU extensions back on under POSIXLY_CORRECT


def env(locale, posix=False):
    e = {"PATH": "/usr/bin:/bin", "LC_ALL": locale}
    if posix:
        e["POSIXLY_CORRECT"] = "1"
    return e


def gnu(args, cwd, locale="C", posix=False):
    out = subprocess.run([SED, *args], stdin=subprocess.DEVNULL, capture_output=True, cwd=cwd, env=env(locale, posix), timeout=10)
    return out.returncode, out.stderr.decode("utf-8", "replace")


# Corners random scripts rarely build: a delimiter in a regex's [...], the
# bracket's own corners, and an e or w behind one.
CURATED_E = [
    "s/x[/]/p;s;e x;/e;", "s/[^/]*$//", "/[/]/p", "/[/]/e", "s/[]/]/X/g", "s/[^]/]/X/g",
    "s/[[.].]/]/X/g", "s/[[:punct:]/]/X/g", "s/[[=a=]/]/X/", "s/[[:alpha]/X/", "s|[|]|X|e", "\\%[%]%e", "y/[/X/",
    "s/x/[/]/", "s/[\\]/X/e", "s/a[/X/", "s/[/]/\\n/;e", "s/.*[:/]\\([^/]*\\/[^/]*\\)\\.git.*/\\1/",
]
CURATED_W = ["s/x[/]/p;shah/w out", "/[/]/w out", "s/[^/]/x/w out", "s|[|]|x|w out", "s/a[/x/w out"]


def scripts(rng, tokens, n, curated=()):
    yield from curated
    for _ in range(n):
        yield "".join(rng.choice(tokens) for _ in range(rng.randint(1, 10)))


def check_scripts(g, rng, n, fails):
    """Generated e scripts: sed's verdict and e against the guard's."""
    seen = accepted = 0
    work = tempfile.mkdtemp(prefix="guard-sed-")
    try:
        for text in scripts(rng, TOKENS_E, n, CURATED_E):
            for locale in ("C", "C.UTF-8"):
                rc, _ = gnu(["-n", "-e", text], work, locale)
                if rc:
                    continue
                accepted += 1
                _, err = gnu(["--sandbox", "-n", "-e", text], work, locale)
                e = "disabled in sandbox mode" in err
                p = g.sed_program(text)
                if not p.ok:
                    fails.append(f"sed accepts {text!r} ({locale}); the guard cannot read it")
                elif p.e != e:
                    fails.append(f"sed reads {text!r} ({locale}) {'with' if e else 'without'} an e; the guard {'does not' if e else 'does'}")
            seen += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return seen, accepted


def check_writes(g, rng, n, fails):
    """Generated w scripts: the files sed creates against the guard's w."""
    accepted = 0
    for text in scripts(rng, TOKENS_W, n, CURATED_W):
        work = tempfile.mkdtemp(prefix="guard-sedw-")
        try:
            rc, _ = gnu(["-n", "-e", text], work)
            made = sorted(os.listdir(work))
            p = g.sed_program(text)
            named = sorted({f for f in p.w if f not in ("/dev/stdout", "/dev/stderr")})
            if rc:
                # A script sed refuses still makes the w files it compiled
                # before the error: each must be one the guard names.
                if set(made) - set(named):
                    fails.append(f"sed refuses {text!r} but makes {made}; the guard names {named}")
                continue
            accepted += 1
            if not p.ok:
                fails.append(f"sed accepts {text!r}; the guard cannot read it")
                continue
            if named != made:
                fails.append(f"sed {text!r} writes {made}; the guard reads {named}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return accepted


def check_options(g, rng, n, fails):
    """Generated argument lists: an e sed compiles must show in the guard's reading."""
    work = tempfile.mkdtemp(prefix="guard-sedo-")
    caught = 0
    try:
        for _ in range(n):
            args = [rng.choice(OPTS) for _ in range(rng.randint(1, 6))]
            args = [a.replace("SE", SE).replace("SP", "p") for a in args]
            if any(a in ("--help", "--version", "--h", "--ve") for a in args):
                continue  # sed prints and stops: an e it compiled first never runs
            for f, text in (("f", "a\n"), ("sfp", "p\n")):
                Path(work, f).write_text(text)
            verdicts = [gnu(["--sandbox", *args], work, posix=posix) for posix in (False, True)]
            e = any("disabled in sandbox mode" in err for _, err in verdicts)
            clean = all(rc == 0 for rc, _ in verdicts)
            r = g.SedRead(["sed", *args], 0)
            if e and not (r.e or r.bad):
                fails.append(f"sed {args!r} compiles an e; the guard reads none")
            elif clean and (r.e or r.bad):
                fails.append(f"sed {args!r} runs clean with no e; the guard refuses it")
            caught += e
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return caught


# Pieces of a sed command line bash turns into words its own way: quotes,
# here-strings, process substitutions inside and between words, escapes.
WORDS = [
    " ", " ", " ", "-n", "-e", "p", "'1e x'", '"a b"', "<<<p", "<<< q", "<(:)", "x<(true)y", "'a\\'", "$'\\n'", "\\ ",
    "--", "-f", "f", "'s/a/b/'", '""', "''", "a''b", '"x"y', "\\'", "--expression=p", '"$[0]"', '"a$[0]b"', "$[0]", "a=~", "a+=~", "a+=:~", "a=b:~/x", "'a'=~", "-a=~", "a\\=~",
]  # fmt: skip


def check_words(g, rng, n, fails):
    """Generated sed command lines: the words the guard gives sed (the
    lexer's, here-strings left out, a process substitution as /dev/fd/63)
    against the words bash passes it, where no expansion makes them differ."""
    sp = g.shellpath
    compared = 0
    for _ in range(n):
        cmd = "sed " + "".join(rng.choice(WORDS) for _ in range(rng.randint(1, 8)))
        lx = sp.Lexer(cmd)
        segs = [x for x in lx.run() if x.words]
        if not lx.ok or len(segs) != 1 or segs[0].words[0] != "sed" or any(sp.PROCSUB not in segs[0].words[i] and i not in segs[0].arith_words for i in segs[0].var_words):
            continue
        seg = segs[0]
        mine = [w for i, w in enumerate(seg.words[1:], 1) if i not in seg.herestrings]
        script = f"sed() {{ for a in \"$@\"; do printf '%s\\0' \"$a\"; done; }}\n{cmd}\n"
        out = subprocess.run(["bash", "--norc", "--noprofile", "-c", script], capture_output=True, env=env("C"), timeout=10)
        if out.returncode:
            continue
        theirs = [re.sub(r"/dev/fd/\d+", sp.PROCSUB, w.decode("utf-8", "replace")) for w in out.stdout.split(b"\0")[:-1]]
        compared += 1
        # A ~ bash expands (in NAME=..) must be in a word the guard marks:
        # bash's word is then the guard's with the home for some of its ~s.
        home = pwd.getpwuid(os.getuid()).pw_dir
        if len(mine) == len(theirs):
            at = [i for i in range(1, len(seg.words)) if i not in seg.herestrings]
            # (a ~ word with an expansion is built: bash's own quirks there,
            # a $[0] it leaves after a failed ~user, change no verdict)
            mine = [b if a != b and k in seg.tilde_words and (b.replace(home, "~") == a or k in seg.var_words) else a for k, a, b in zip(at, mine, theirs)]
        if mine != theirs:
            fails.append(f"bash gives sed {theirs!r} for {cmd!r}; the guard reads {mine!r}")
    return compared


def main(argv):
    if SED is None or b"GNU sed" not in subprocess.run([SED, "--version"], capture_output=True).stdout:
        print("no GNU sed on PATH: skipped")
        return 0
    n = int(argv[1]) if len(argv) > 1 else 1500
    seed = int(argv[2]) if len(argv) > 2 else 808
    g = load()
    rng = random.Random(seed)
    fails = []
    seen, accepted = check_scripts(g, rng, n, fails)
    written = check_writes(g, rng, n // 2, fails)
    caught = check_options(g, rng, n // 2, fails)
    words = check_words(g, rng, n // 2, fails)
    for f in fails[:25]:
        print("  FAIL", f)
    print(
        f"sed {subprocess.run([SED, '--version'], capture_output=True, text=True).stdout.split(chr(10))[0]}, seed {seed}: "
        f"{seen} scripts ({accepted} accepted across two locales), {written} w scripts accepted, "
        f"{n // 2} option lists ({caught} compile an e), {words} word lists against bash: {len(fails)} failed"
    )
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
