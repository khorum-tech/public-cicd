#!/usr/bin/env python3
"""Move khorum repositories' public-cicd pins to a newer public-cicd commit.

Run by .github/workflows/propagate-pins.yml in public-cicd itself. For each repository listed in
.github/propagation.yml it finds the `uses: khorum-tech/public-cicd/...@<sha>` lines the repository
follows and moves them to the new commit:

- If the repository has one open pull request, the change is a commit on that pull request's branch.
- If it has none, the change goes on a new branch with one new pull request.
- If it has more than one, nothing is pushed (one open pull request per repository).

Nothing is merged. In dry-run mode nothing is pushed either; the run only reports what it would do.

Only the standard library is used. The config arrives as JSON on standard input (the workflow
converts .github/propagation.yml with yq). The report goes to standard output; the workflow copies it
into the job summary.
GitHub calls go through the `gh` CLI with GH_TOKEN, git pushes through an HTTP header built from the
same token, so the token never appears in a URL or on the command line.

Usage:
  yq -o=json .github/propagation.yml | propagate_pins.py --source PATH [--tracks main,release]
      [--mode dry-run|live] [--repos "owner/a owner/b"] [--ignore-quiet-hours]
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

SOURCE_REPO = "khorum-tech/public-cicd"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
USES_RE = re.compile(
    r"""^(?P<head>\s*(?:-\s*)?uses:\s*["']?)"""
    + re.escape(SOURCE_REPO)
    + r"""/(?P<path>[^@\s"']+)@(?P<ref>[^\s"'#]+)(?P<quote>["']?)(?P<tail>\s*(?:#.*)?)$"""
)
LOCAL_USES_RE = re.compile(r"""^\s*(?:-\s*)?uses:\s*["']?\./(?P<path>\.github/[^\s"'@#]+)""")
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DEFAULTS = {"track": "main", "workflows": "all", "skip-unchanged": True}
TRACKS = ("main", "release")


# ---------------------------------------------------------------------------------------------
# Config


@dataclass
class RepoConfig:
    name: str
    track: str = "main"
    workflows: object = "all"  # "all" or a list of paths, file names or globs
    skip_unchanged: bool = True


@dataclass
class Config:
    mode: str
    author_name: str
    author_email: str
    quiet_hours: dict | None
    repos: list[RepoConfig] = field(default_factory=list)


def parse_repo(name: str, settings: dict | None, defaults: dict) -> RepoConfig:
    merged = {**defaults, **(settings or {})}
    if name.count("/") != 1:
        raise ValueError(f"{name}: repositories are written owner/name")
    if merged["track"] not in TRACKS:
        raise ValueError(f"{name}: track must be main or release, not {merged['track']!r}")
    workflows = merged["workflows"]
    if workflows != "all" and not (isinstance(workflows, list) and workflows):
        raise ValueError(f"{name}: workflows must be 'all' or a non-empty list")
    return RepoConfig(name, merged["track"], workflows, bool(merged["skip-unchanged"]))


def parse_config(raw: dict) -> Config:
    """Turn the propagation.yml data into a Config, applying `defaults` to every repository."""
    mode = raw.get("mode", "dry-run")
    if mode not in ("dry-run", "live"):
        raise ValueError(f"mode must be dry-run or live, not {mode!r}")
    author = raw.get("author") or {}
    if not author.get("name") or not author.get("email"):
        raise ValueError("author.name and author.email are required")
    defaults = {**DEFAULTS, **(raw.get("defaults") or {})}
    repos = [parse_repo(name, settings, defaults) for name, settings in (raw.get("repos") or {}).items()]
    return Config(mode, author["name"], author["email"], raw.get("quiet-hours"), repos)


def in_quiet_hours(quiet: dict | None, now: dt.datetime) -> bool:
    """True when `now` (timezone-aware) falls inside the configured quiet hours."""
    if not quiet:
        return False
    local = now.astimezone(ZoneInfo(quiet.get("timezone", "UTC")))
    days = [d.lower()[:3] for d in quiet.get("days", DAYS)]
    if DAYS[local.weekday()] not in days:
        return False
    start = dt.time.fromisoformat(quiet.get("from", "00:00"))
    end = dt.time.fromisoformat(quiet.get("to", "23:59"))
    return start <= local.time().replace(tzinfo=None) < end


# ---------------------------------------------------------------------------------------------
# Finding and rewriting pins


@dataclass
class Pin:
    file: str  # path inside the repository
    line: int  # 1-based
    path: str  # path inside public-cicd, e.g. .github/workflows/gradle-build.yml
    ref: str


def follows(path: str, workflows) -> bool:
    """Whether a public-cicd path is one this repository opted into."""
    if workflows == "all":
        return True
    base = path.rstrip("/").rsplit("/", 1)[-1]
    for pattern in workflows:
        pattern = pattern.rstrip("/")
        if fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(base, pattern):
            return True
    return False


def workflow_files(root: Path) -> list[Path]:
    github = root / ".github"
    if not github.is_dir():
        return []
    return sorted(p for p in github.rglob("*") if p.is_file() and p.suffix in (".yml", ".yaml"))


def find_pins(root: Path) -> list[Pin]:
    pins = []
    for file in workflow_files(root):
        rel = file.relative_to(root).as_posix()
        for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
            match = USES_RE.match(line)
            if match:
                pins.append(Pin(rel, number, match.group("path"), match.group("ref")))
    return pins


def rewrite_text(text: str, target: str, label: str, workflows, olds: set[str]) -> tuple[str, int]:
    """Point the followed public-cicd lines pinned at one of `olds` to `target`.

    Returns (text, lines changed). Branch and tag refs (such as @main), pins already at `target` and
    pins left out of `olds` (such as ones newer than `target`) stay as they are. The trailing comment
    of a moved line becomes `# public-cicd <label>` so the pin says what it is.
    """
    changed = 0
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        match = USES_RE.match(body)
        if (
            match
            and match.group("ref") in olds
            and follows(match.group("path"), workflows)
        ):
            new = (
                f"{match.group('head')}{SOURCE_REPO}/{match.group('path')}@{target}"
                f"{match.group('quote')} # public-cicd {label}"
            )
            if new != body:
                changed += 1
            body = new
        out.append(body + ending)
    return "".join(out), changed


# ---------------------------------------------------------------------------------------------
# public-cicd history


def git(*args: str, cwd: Path | str, env: dict | None = None, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=False, capture_output=True, text=True
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip() if result.returncode == 0 else ""


def target_for(source: Path, track: str, main_ref: str) -> tuple[str, str] | None:
    """(sha, label) for a track, or None when the track has nothing to point at yet."""
    main_sha = git("rev-parse", f"{main_ref}^{{commit}}", cwd=source)
    if track == "main":
        subject = git("log", "-1", "--format=%s", main_sha, cwd=source)
        merged = re.match(r"Merge pull request #(\d+)", subject)
        return main_sha, f"main (PR {merged.group(1)} merge)" if merged else "main"
    tag = git("describe", "--tags", "--abbrev=0", "--match", "v*", main_sha, cwd=source, check=False)
    if not tag:
        return None
    return git("rev-parse", f"{tag}^{{commit}}", cwd=source), tag


def is_ancestor(source: Path, older: str, newer: str) -> bool:
    return (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", older, newer], cwd=source, capture_output=True
        ).returncode
        == 0
    )


def known(source: Path, sha: str) -> bool:
    return bool(git("cat-file", "-t", sha, cwd=source, check=False))


def used_paths(source: Path, sha: str, paths: set[str]) -> set[str]:
    """The given public-cicd paths plus the local workflows they call (`uses: ./...`), at `sha`."""
    seen: set[str] = set()
    todo = list(paths)
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        if not path.endswith((".yml", ".yaml")):
            continue
        content = git("show", f"{sha}:{path}", cwd=source, check=False)
        for line in content.splitlines():
            match = LOCAL_USES_RE.match(line)
            if match:
                todo.append(match.group("path").rstrip("/"))
    return seen


def touches(changed: list[str], used: set[str]) -> bool:
    for file in changed:
        for path in used:
            if file == path or file.startswith(path.rstrip("/") + "/"):
                return True
    return False


# ---------------------------------------------------------------------------------------------
# GitHub


class GitHub:
    def __init__(self, token: str):
        self.token = token
        self.env = {**os.environ, "GH_TOKEN": token, "GH_PROMPT_DISABLED": "1"}
        header = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        self.git_env = {
            **os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {header}",
        }

    def api(self, path: str, method: str = "GET", body: dict | None = None):
        cmd = ["gh", "api", "-X", method, path]
        if body is not None:
            cmd += ["--input", "-"]
        result = subprocess.run(
            cmd,
            env=self.env,
            input=json.dumps(body) if body is not None else None,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"GitHub {method} {path}: {result.stderr.strip() or result.stdout.strip()}")
        return json.loads(result.stdout) if result.stdout.strip() else None

    def clone(self, repo: str, branch: str, into: Path) -> None:
        git(
            "clone", "--quiet", "--depth", "1", "--branch", branch,
            f"https://github.com/{repo}.git", str(into),
            cwd=into.parent, env=self.git_env,
        )

    def branch_exists(self, repo: str, branch: str) -> bool:
        out = git(
            "ls-remote", "--heads", f"https://github.com/{repo}.git", f"refs/heads/{branch}",
            cwd=tempfile.gettempdir(), env=self.git_env,
        )
        return bool(out)


# ---------------------------------------------------------------------------------------------
# One repository


@dataclass
class Result:
    repo: str
    outcome: str  # up-to-date, skipped, would-push, would-open, pushed, opened, error
    detail: str
    diff: str = ""


@dataclass
class Run:
    source: Path
    gh: GitHub
    config: Config
    targets: dict
    tracks: list[str]
    live: bool
    workdir: Path


def open_pull(gh: GitHub, repo: str):
    """The repository's one open pull request from its own branches, None, or a list when several."""
    pulls = gh.api(f"repos/{repo}/pulls?state=open&per_page=100") or []
    own = [p for p in pulls if (p.get("head") or {}).get("repo") and p["head"]["repo"]["full_name"] == repo]
    if len(own) > 1:
        return own
    return own[0] if own else None


def stale_pins(run: Run, pins: list[Pin], target: str) -> tuple[list[Pin], list[str]]:
    """Pins that should move to `target`, and notes about the ones left alone."""
    notes = []
    stale = []
    for pin in pins:
        if not SHA_RE.match(pin.ref):
            notes.append(f"`{pin.file}` line {pin.line} uses @{pin.ref}, not a pin, so it is left alone")
        elif pin.ref == target:
            continue
        elif known(run.source, pin.ref) and is_ancestor(run.source, target, pin.ref):
            notes.append(f"`{pin.file}` line {pin.line} is already at {pin.ref[:7]}, newer than {target[:7]}")
        else:
            stale.append(pin)
    return stale, notes


def relevant_change(run: Run, pins: list[Pin], stale: list[Pin], target: str) -> bool:
    """Whether anything this repository uses changed between its current pins and `target`."""
    used = used_paths(run.source, target, {p.path for p in pins})
    for old in sorted({p.ref for p in stale}):
        if not known(run.source, old):
            return True  # a commit public-cicd no longer has, such as an old branch head
        changed = git("diff", "--name-only", old, target, cwd=run.source).splitlines()
        if touches(changed, used):
            return True
    return False


def apply(root: Path, files: set[str], target: str, label: str, workflows, olds: set[str]) -> int:
    total = 0
    for rel in sorted(files):
        file = root / rel
        text, count = rewrite_text(file.read_text(encoding="utf-8"), target, label, workflows, olds)
        if count:
            file.write_text(text, encoding="utf-8")
            total += count
    return total


def commit(run: Run, root: Path, message: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": run.config.author_name,
        "GIT_AUTHOR_EMAIL": run.config.author_email,
        "GIT_COMMITTER_NAME": run.config.author_name,
        "GIT_COMMITTER_EMAIL": run.config.author_email,
    }
    git("add", "-A", ".github", cwd=root)
    git("commit", "--quiet", "-m", message, cwd=root, env=env)


def pr_body(repo: str, olds: list[str], target: str, label: str, files: list[str]) -> str:
    compare = "\n".join(
        f"- https://github.com/{SOURCE_REPO}/compare/{old}...{target}" for old in olds
    )
    listed = "\n".join(f"- `{f}`" for f in files)
    return (
        f"Before: {repo} calls public-cicd at {', '.join(o[:7] for o in olds)}.\n\n"
        f"After: every public-cicd call it follows uses {target[:7]} ({label}).\n\n"
        f"Files:\n{listed}\n\n"
        f"What changed in public-cicd:\n{compare}\n\n"
        "Opened by public-cicd's propagate-pins workflow. Nothing merges until you merge it."
    )


def process(run: Run, repo_cfg: RepoConfig) -> Result:
    repo = repo_cfg.name
    if repo_cfg.track not in run.tracks:
        return Result(repo, "skipped", f"follows {repo_cfg.track}, not part of this run")
    target_info = run.targets.get(repo_cfg.track)
    if not target_info:
        return Result(repo, "skipped", "follows releases, and public-cicd has no v* tag yet")
    target, label = target_info

    pull = open_pull(run.gh, repo)
    if isinstance(pull, list):
        numbers = ", ".join(f"#{p['number']}" for p in pull)
        return Result(repo, "skipped", f"{len(pull)} open pull requests ({numbers}); one per repository, so nothing pushed")
    branch = pull["head"]["ref"] if pull else run.gh.api(f"repos/{repo}")["default_branch"]

    root = run.workdir / repo.replace("/", "__")
    run.gh.clone(repo, branch, root)
    pins = [p for p in find_pins(root) if follows(p.path, repo_cfg.workflows)]
    if not pins:
        return Result(repo, "skipped", "no public-cicd calls it follows")
    stale, notes = stale_pins(run, pins, target)
    note_text = "".join(f"<br>{n}" for n in notes)
    if not stale:
        where = f"#{pull['number']}" if pull else branch
        return Result(repo, "up-to-date", f"already on {target[:7]} ({where}){note_text}")
    if repo_cfg.skip_unchanged and not relevant_change(run, pins, stale, target):
        return Result(repo, "skipped", f"none of the files it uses changed since {', '.join(sorted({p.ref[:7] for p in stale}))}{note_text}")

    files = {p.file for p in stale}
    olds = sorted({p.ref for p in stale})
    moved = apply(root, files, target, label, repo_cfg.workflows, set(olds))
    diff = git("diff", cwd=root)
    message = (
        f"Pin public-cicd to {target[:7]}\n\n"
        f"Moves {moved} public-cicd {'call' if moved == 1 else 'calls'} from {', '.join(o[:7] for o in olds)} to {target} ({label})."
    )
    return deliver(run, repo, root, pull, branch, target, label, olds, sorted(files), message, moved, diff, note_text)


def calls(n: int) -> str:
    return f"{n} call" if n == 1 else f"{n} calls"


def deliver(run, repo, root, pull, branch, target, label, olds, files, message, moved, diff, note_text) -> Result:
    new_branch = f"chore/public-cicd-{target[:7]}"
    if not run.live:
        if pull:
            return Result(repo, "would-push", f"{calls(moved)}, commit on #{pull['number']} ({branch}){note_text}", diff)
        return Result(repo, "would-open", f"{calls(moved)}, new pull request from {new_branch}{note_text}", diff)

    commit(run, root, message)
    if pull:
        git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=root, env=run.gh.git_env)
        return Result(repo, "pushed", f"{calls(moved)}, commit on #{pull['number']} ({branch}){note_text}", diff)

    if run.gh.branch_exists(repo, new_branch):
        return Result(repo, "skipped", f"branch {new_branch} already exists with no open pull request; delete it or open it{note_text}", diff)
    git("push", "--quiet", "origin", f"HEAD:refs/heads/{new_branch}", cwd=root, env=run.gh.git_env)
    created = run.gh.api(
        f"repos/{repo}/pulls",
        method="POST",
        body={
            "title": f"Pin public-cicd to {target[:7]}",
            "head": new_branch,
            "base": branch,
            "body": pr_body(repo, olds, target, label, files),
        },
    )
    return Result(repo, "opened", f"{calls(moved)}, #{created['number']} {created['html_url']}{note_text}", diff)


# ---------------------------------------------------------------------------------------------
# Report and entry point


ICONS = {
    "up-to-date": "✅ up to date",
    "skipped": "⏭️ skipped",
    "would-push": "🔎 would add a commit",
    "would-open": "🔎 would open a PR",
    "pushed": "⬆️ commit added",
    "opened": "🆕 PR opened",
    "error": "❌ error",
}


def report(results: list[Result], header: str) -> str:
    lines = [header, "", "| Repository | Result | Detail |", "|---|---|---|"]
    for r in results:
        detail = r.detail.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {r.repo} | {ICONS[r.outcome]} | {detail} |")
    for r in results:
        if r.diff:
            lines += ["", f"<details><summary>{r.repo} diff</summary>", "", "```diff", r.diff, "```", "", "</details>"]
    return "\n".join(lines) + "\n"


def choose_mode(config: Config, requested: str | None, ignore_quiet: bool, now: dt.datetime) -> tuple[bool, str]:
    """(live, note). A live run inside quiet hours turns into a dry run unless told otherwise."""
    mode = requested or config.mode
    if mode == "live" and not ignore_quiet and in_quiet_hours(config.quiet_hours, now):
        return False, "Inside quiet hours, so this run only reports; the evening run pushes."
    return mode == "live", ""


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True, type=Path, help="public-cicd checkout with full history")
    parser.add_argument("--main-ref", default="HEAD")
    parser.add_argument("--tracks", default="main,release")
    parser.add_argument("--mode", choices=["dry-run", "live"], default=None, help="overrides the config")
    parser.add_argument("--repos", default="", help="only these repositories, space separated")
    parser.add_argument("--ignore-quiet-hours", action="store_true")
    parser.add_argument(
        "--include-unchanged", action="store_true",
        help="move pins even where none of the files a repository uses changed (skip-unchanged off)",
    )
    return parser.parse_args(argv)


def pick_token(live: bool, note: str) -> tuple[str, str]:
    """(token, note). Live runs need the app's token; a dry run can read with the workflow's own."""
    token = os.environ.get("APP_TOKEN") or ""
    if token or live:
        return token, note
    token = os.environ.get("FALLBACK_TOKEN") or ""
    if token:
        note = (note + " " if note else "") + "No app token, so the dry run read the repositories with the workflow's own token."
    return token, note


def run_all(run: Run, repos: list[RepoConfig]) -> list[Result]:
    results = []
    for repo_cfg in repos:
        try:
            results.append(process(run, repo_cfg))
        except Exception as err:  # one repository failing must not stop the others
            results.append(Result(repo_cfg.name, "error", str(err)))
    return results


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = parse_config(json.load(sys.stdin))
    live, note = choose_mode(config, args.mode, args.ignore_quiet_hours, dt.datetime.now(dt.timezone.utc))
    token, note = pick_token(live, note)
    if live and not token:
        print("::error title=No app token::Live mode needs the khorum version app's token (APP_ID variable, "
              "VERSION_BOT_PRIVATE_KEY secret, app installed on every listed repository).")
        return 1

    tracks = [t.strip() for t in args.tracks.split(",") if t.strip()]
    targets = {t: target_for(args.source, t, args.main_ref) for t in tracks}
    only = set(args.repos.split())
    repos = [r for r in config.repos if not only or r.name in only]
    if args.include_unchanged:
        for repo_cfg in repos:
            repo_cfg.skip_unchanged = False
    with tempfile.TemporaryDirectory() as tmp:
        results = run_all(Run(args.source, GitHub(token), config, targets, tracks, live, Path(tmp)), repos)

    shown = ", ".join(f"{t} → {v[0][:7]} ({v[1]})" if v else f"{t} → nothing yet" for t, v in targets.items())
    header = f"### public-cicd pins ({'live' if live else 'dry run'})\n\nTargets: {shown}."
    if note:
        header += f"\n\n{note}"
    print(report(results, header))
    return 1 if any(r.outcome == "error" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
