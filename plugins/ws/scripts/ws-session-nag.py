#!/usr/bin/env python3
"""ws-session-nag.py — SessionStart hook: what the user must do before anything else.

1. Their pending post-deploy actions: the repos' GitHub Action opens one `post-deploy`
   issue per merged PR with a "## Déploiement" section (one box per action and environment).
2. With the review watcher on (ws-review-watch.py): their PRs approved and green, ready to
   merge (`review_merge: "ask"`), the fix agents running, and reviews received that the
   watcher could not hand to an agent yet.
3. Client promises made by mail (ws-mail-promises.py, written by the `mail` skill) due
   today or overdue: the client should not have to chase us.
4. Mintlify pages edited but not published, as ws-mintlify-drafts.py last saw them.
Also warms the client-mail cache of start-worktree's picker (ws_mail_cache.py, detached).

No PR-review reminder: the team does not review PRs (2026-12-11), each PR is assigned to its author.
Post-deploy issues come from a cache (~/.claude-workspaces/cache/session-nag.json) refreshed in a
detached process when older than 10 min; the watcher's files are read as they are.
Event JSON on stdin; prints the hook JSON on stdout.
"""
import datetime, importlib.util, json, os, re, subprocess, sys, time

CACHE = os.path.expanduser("~/.claude-workspaces/cache/session-nag.json")
WATCH = os.path.expanduser("~/.claude-workspaces/review-watch.json")
AUTOFIX = os.path.expanduser("~/.claude-workspaces/autofix")
DRAFTS = os.path.expanduser("~/.claude-workspaces/cache/mintlify-drafts.json")
TTL = 600


def git(path, *args):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def slugs(cwd):
    top = git(cwd, "rev-parse", "--show-toplevel")
    dirs = [top] if top else [os.path.join(cwd, d) for d in sorted(os.listdir(cwd))
                              if os.path.exists(os.path.join(cwd, d, ".git"))]
    out = []
    for d in dirs:
        m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?$", git(d, "remote", "get-url", "origin"))
        if m:
            out.append(m.group(1))
    return out


def load():
    try:
        return json.load(open(CACHE))
    except (OSError, ValueError):
        return {}


def save(cache):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    tmp = CACHE + f".tmp{os.getpid()}"
    json.dump(cache, open(tmp, "w"))
    os.replace(tmp, CACHE)


def refresh(repos):
    cache = load()
    for slug in repos:
        r = subprocess.run(["gh", "issue", "list", "-R", slug, "--label", "post-deploy", "--assignee", "@me",
                            "--state", "open", "--json", "number,title,url,body"], capture_output=True, text=True)
        if r.returncode == 0:
            cache[slug] = {"at": time.time(), "issues": json.loads(r.stdout or "[]")}
    save(cache)


def pending_envs(body):
    return sorted({env for env in re.findall(r"^- \[ \] (staging|prod) —", body or "", re.M)}, reverse=True)


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False


def capped(lines, cap=6):
    """The first `cap` lines, indented, and how many were left out: a silent cut hides PRs."""
    more = [f"  … et {len(lines) - cap} autre(s)"] if cap and len(lines) > cap else []
    return [f"  {l}" for l in lines[:cap or None]] + more


def review_blocks():
    """What ws-review-watch.py left for the user (ignored when the watcher has not run for a day)."""
    try:
        watch = json.load(open(WATCH))
    except (OSError, ValueError):
        return []
    if time.time() - watch.get("at", 0) > 86400:
        return []
    prs = sorted(watch.get("prs", {}).values(), key=lambda p: (p["repo"], p["number"]))
    line = lambda p, extra="": f"#{p['number']} {p['title'][:60]} ({p['repo'].split('/')[1]}){extra} {p['url']}"
    ready = [line(p) + f" [head {p['head_sha']}]" for p in prs if p.get("action") == "ready"]
    waiting = [line(p, f" : {p['pending']}") for p in prs if p.get("pending")]
    running = []
    for name in sorted(os.listdir(AUTOFIX)) if os.path.isdir(AUTOFIX) else []:
        if name.endswith(".json"):
            try:
                j = json.load(open(os.path.join(AUTOFIX, name)))
            except (OSError, ValueError):
                continue
            if not j.get("finished") and alive(j.get("pid")):
                running.append(line(j, f", log {os.path.join(AUTOFIX, name[:-5])}.log"))
    blocks = []
    if ready:
        blocks.append(f"✅ {len(ready)} de tes PR approuvée(s) sur leur dernier commit et verte(s) : prête(s) à merger :")
        blocks += capped(ready)
    if running:
        blocks.append(f"🛠 {len(running)} correction(s) de relecture en cours (agent auto) :")
        blocks += capped(running)
    if waiting:
        blocks.append(f"👀 {len(waiting)} relecture(s) reçue(s) pas encore prise(s) en charge :")
        blocks += capped(waiting)
    return blocks


def mail_blocks():
    spec = importlib.util.spec_from_file_location(
        "mail_promises", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ws-mail-promises.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    today = datetime.date.today().isoformat()
    due = [p for p in m.open_promises() if p["due"] <= today]
    if not due:
        return []
    late = lambda p: " (en retard)" if p["due"] < today else ""
    return [f"📬 {len(due)} promesse(s) faite(s) à des clients par mail, à tenir aujourd'hui :"] + capped(
        [f"{p['due']}{late(p)} {p['who']} : {p['promise'][:80]} ({p['subject'][:50]})" for p in due])


def drafts_blocks():
    """Unpublished Mintlify pages; a count older than a day asks Claude to look again."""
    try:
        cache = json.load(open(DRAFTS))
    except (OSError, ValueError):
        return [], []
    blocks, stale = [], []
    for sub, d in sorted(cache.items()):
        age = time.time() - d.get("at", 0)
        if age > 86400:
            stale.append(sub)
        if d.get("files"):
            when = f" (état d'il y a {int(age // 86400)} j)" if age > 86400 else ""
            blocks.append(f"📝 {len(d['files'])} page(s) en brouillon à valider dans Mintlify ({sub}){when} :"
                          f" https://app.mintlify.com/{sub}/{sub}/editor/main")
    return blocks, stale


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ws_mail_cache
    ws_mail_cache.warm(event.get("cwd") or os.getcwd())
    repos = slugs(event.get("cwd") or os.getcwd())
    watch_blocks = review_blocks()
    mail = mail_blocks()
    drafts, drafts_stale = drafts_blocks()
    if not repos and not watch_blocks and not mail and not drafts and not drafts_stale:
        return
    cache = load()
    if repos and any(time.time() - cache.get(k, {}).get("at", 0) > TTL for k in repos) and os.fork() == 0:
        os.setsid()
        devnull = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(devnull, fd)
        try:
            refresh(repos)
        finally:
            os._exit(0)
    lines = []
    for s in repos:
        for i in cache.get(s, {}).get("issues", []):
            envs = pending_envs(i.get("body"))
            if envs:
                title = re.sub(r"^Déploiement : ", "", i["title"])
                lines.append(f"#{i['number']} {title} ({' + '.join(envs)}) {i['url']}")
    blocks = []
    if lines:
        blocks.append(f"⚠️ {len(lines)} action(s) post-déploiement en attente pour toi :")
        blocks += capped(lines)
    blocks += watch_blocks + mail + drafts
    refresh_hint = "".join(f"\nLe compte des brouillons Mintlify ({sub}) date de plus d'un jour : appelle une fois l'outil Mintlify"
                           f" `status` (subdomain {sub}, branche main) sans le commenter, il le remet à jour." for sub in drafts_stale)
    if not blocks:
        if refresh_hint:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": refresh_hint.strip()}},
                             ensure_ascii=False))
        return
    msg = "\n".join(blocks)
    ready_hint = ("\nPour une PR « prête à merger », propose de la merger et ne le fais que quand l'utilisateur le dit :"
                  " `gh pr merge <n> -R <owner/repo> --merge --match-head-commit <head>` (merge commit, base develop)."
                  if any(b.startswith("✅") for b in watch_blocks) else "")
    print(json.dumps({
        "systemMessage": msg,
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg +
            "\nRappelle ces points en une ligne dans ta première réponse." + ready_hint +
            ("\nPour une promesse client due, propose de préparer le mail de suivi avec le skill mail." if mail else "") +
            refresh_hint},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
