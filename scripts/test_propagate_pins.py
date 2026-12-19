"""Tests for propagate_pins.py. Run with: python3 -m unittest discover -s scripts"""

import datetime as dt
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import propagate_pins as pp

A = "a" * 40
B = "b" * 40

AUTHOR = {"name": "Test Author", "email": "test@example.com"}


def sh(*args, cwd):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e",
    }
    return subprocess.run(args, cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


class ConfigTest(unittest.TestCase):
    def test_defaults_apply_and_repos_override(self):
        cfg = pp.parse_config({
            "author": AUTHOR,
            "defaults": {"skip-unchanged": False},
            "repos": {"o/a": {}, "o/b": {"track": "release", "workflows": ["security-scan.yml"]}},
        })
        self.assertEqual(cfg.mode, "dry-run")
        a, b = cfg.repos
        self.assertEqual((a.track, a.workflows, a.skip_unchanged), ("main", "all", False))
        self.assertEqual((b.track, b.workflows), ("release", ["security-scan.yml"]))

    def test_bad_values_are_refused(self):
        for raw in (
            {"author": AUTHOR, "mode": "yes"},
            {"author": {}},
            {"author": AUTHOR, "repos": {"o/a": {"track": "nightly"}}},
            {"author": AUTHOR, "repos": {"o/a": {"workflows": []}}},
            {"author": AUTHOR, "repos": {"justname": {}}},
        ):
            with self.assertRaises(ValueError):
                pp.parse_config(raw)

    def test_the_shipped_config_parses(self):
        root = Path(__file__).resolve().parent.parent
        raw = None
        # mikefarah yq takes -o=json; the Python yq wrapper prints JSON by default.
        for cmd in (["yq", "-o=json", ".github/propagation.yml"], ["yq", ".", ".github/propagation.yml"]):
            try:
                out = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False)
            except FileNotFoundError:
                self.skipTest("yq is not installed")
            if out.returncode == 0:
                raw = json.loads(out.stdout)
                break
        self.assertIsNotNone(raw, "yq could not read .github/propagation.yml")
        cfg = pp.parse_config(raw)
        self.assertIn(cfg.mode, ("dry-run", "live"))
        self.assertTrue(cfg.repos)


class QuietHoursTest(unittest.TestCase):
    quiet = {"timezone": "America/Chicago", "days": ["mon", "tue", "wed", "thu", "fri"], "from": "08:00", "to": "17:00"}

    def at(self, iso):
        return dt.datetime.fromisoformat(iso)

    def test_weekday_work_hours_are_quiet(self):
        self.assertTrue(pp.in_quiet_hours(self.quiet, self.at("2026-12-21T15:00:00+00:00")))  # Mon 9 AM CST

    def test_evening_and_weekend_are_not(self):
        self.assertFalse(pp.in_quiet_hours(self.quiet, self.at("2026-12-21T23:15:00+00:00")))  # Mon 5:15 PM
        self.assertFalse(pp.in_quiet_hours(self.quiet, self.at("2026-12-19T15:00:00+00:00")))  # Sat
        self.assertFalse(pp.in_quiet_hours(None, self.at("2026-12-21T15:00:00+00:00")))

    def test_live_turns_into_dry_run_inside_quiet_hours(self):
        cfg = pp.parse_config({"author": AUTHOR, "mode": "live", "quiet-hours": self.quiet})
        monday = self.at("2026-12-21T15:00:00+00:00")
        self.assertFalse(pp.choose_mode(cfg, None, False, monday)[0])
        self.assertTrue(pp.choose_mode(cfg, None, True, monday)[0])
        self.assertFalse(pp.choose_mode(cfg, "dry-run", True, monday)[0])


class RewriteTest(unittest.TestCase):
    text = (
        "jobs:\n"
        f"  build:\n    uses: khorum-tech/public-cicd/.github/workflows/gradle-build.yml@{A} # public-cicd main (PR 10 merge)\n"
        f"  scan:\n    uses: \"khorum-tech/public-cicd/.github/workflows/security-scan.yml@{A}\"\n"
        "  site:\n    uses: khorum-tech/public-cicd/.github/workflows/website-version-update.yml@main\n"
        f"      - uses: khorum-tech/public-cicd/.github/actions/setup-java-gradle@{A}\r\n"
        "  other:\n    uses: someone/else/.github/workflows/x.yml@" + A + "\n"
    )

    def test_moves_followed_pins_and_keeps_the_rest(self):
        new, count = pp.rewrite_text(self.text, B, "main (PR 11 merge)", "all", {A})
        self.assertEqual(count, 3)
        self.assertIn(f"gradle-build.yml@{B} # public-cicd main (PR 11 merge)\n", new)
        self.assertIn(f"\"khorum-tech/public-cicd/.github/workflows/security-scan.yml@{B}\" # public-cicd", new)
        self.assertIn("website-version-update.yml@main\n", new)
        self.assertIn(f"setup-java-gradle@{B} # public-cicd main (PR 11 merge)\r\n", new)
        self.assertIn(f"someone/else/.github/workflows/x.yml@{A}", new)

    def test_only_listed_workflows_move(self):
        new, count = pp.rewrite_text(self.text, B, "v1.0.0", ["security-scan.yml", ".github/actions/*"], {A})
        self.assertEqual(count, 2)
        self.assertIn(f"gradle-build.yml@{A}", new)

    def test_pins_outside_olds_stay(self):
        _, count = pp.rewrite_text(self.text, B, "x", "all", {"c" * 40})
        self.assertEqual(count, 0)

    def test_follows(self):
        self.assertTrue(pp.follows(".github/workflows/gradle-build.yml", ["gradle-*.yml"]))
        self.assertTrue(pp.follows(".github/actions/setup-java-gradle", [".github/actions/setup-java-gradle/"]))
        self.assertFalse(pp.follows(".github/workflows/gradle-build.yml", ["security-scan.yml"]))

    def test_touches(self):
        used = {".github/workflows/a.yml", ".github/actions/setup"}
        self.assertTrue(pp.touches([".github/actions/setup/action.yml"], used))
        self.assertFalse(pp.touches(["README.md", ".github/actions/setup-bun/action.yml"], used))


class SourceRepo:
    """A small public-cicd history: c1 (two workflows), c2 (only docs), c3 (b.yml changes), tag v1 on c2."""

    def __init__(self, base: Path):
        self.path = base / "public-cicd"
        self.path.mkdir()
        wf = self.path / ".github" / "workflows"
        wf.mkdir(parents=True)
        sh("git", "init", "-q", "-b", "main", cwd=self.path)
        (wf / "a.yml").write_text("jobs:\n  x:\n    uses: ./.github/workflows/nested.yml\n")
        (wf / "nested.yml").write_text("on: workflow_call\n")
        (wf / "b.yml").write_text("on: workflow_call\n")
        self.c1 = self.commit("first")
        (self.path / "README.md").write_text("docs\n")
        self.c2 = self.commit("Merge pull request #12 from x/docs")
        sh("git", "tag", "v1.0.0", cwd=self.path)
        (wf / "b.yml").write_text("on: workflow_call\n# changed\n")
        self.c3 = self.commit("Merge pull request #13 from x/b")

    def commit(self, message):
        sh("git", "add", "-A", cwd=self.path)
        sh("git", "commit", "-q", "-m", message, cwd=self.path)
        return sh("git", "rev-parse", "HEAD", cwd=self.path)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = SourceRepo(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_targets(self):
        self.assertEqual(pp.target_for(self.src.path, "main", "HEAD"), (self.src.c3, "main (PR 13 merge)"))
        self.assertEqual(pp.target_for(self.src.path, "release", "HEAD"), (self.src.c2, "v1.0.0"))

    def test_used_paths_follow_local_calls(self):
        used = pp.used_paths(self.src.path, self.src.c3, {".github/workflows/a.yml"})
        self.assertEqual(used, {".github/workflows/a.yml", ".github/workflows/nested.yml"})


class FakeGitHub(pp.GitHub):
    """Serves pull requests from a dict and repositories from local bare clones."""

    def __init__(self, remotes: dict, pulls: dict):
        super().__init__("token")
        self.git_env = dict(os.environ)
        self.remotes = remotes
        self.pulls = pulls
        self.created = []

    def api(self, path, method="GET", body=None):
        repo = "/".join(path.split("/")[1:3])
        if method == "POST":
            self.created.append((repo, body))
            return {"number": 99, "html_url": f"https://example.test/{repo}/pull/99"}
        if path.endswith("/pulls?state=open&per_page=100"):
            return self.pulls.get(repo, [])
        return {"default_branch": "main"}

    def clone(self, repo, branch, into):
        pp.git("clone", "-q", "--branch", branch, self.remotes[repo], str(into), cwd=into.parent)

    def branch_exists(self, repo, branch):
        return bool(pp.git("ls-remote", "--heads", self.remotes[repo], f"refs/heads/{branch}", cwd=tempfile.gettempdir()))


class ProcessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.src = SourceRepo(base)
        self.base = base

    def tearDown(self):
        self.tmp.cleanup()

    def remote(self, name, workflow_text, branches=("main",)):
        work = self.base / f"{name}-work"
        (work / ".github" / "workflows").mkdir(parents=True)
        sh("git", "init", "-q", "-b", "main", cwd=work)
        (work / ".github" / "workflows" / "ci.yml").write_text(workflow_text)
        sh("git", "add", "-A", cwd=work)
        sh("git", "commit", "-q", "-m", "init", cwd=work)
        for b in branches[1:]:
            sh("git", "branch", b, cwd=work)
        bare = self.base / f"{name}.git"
        sh("git", "clone", "-q", "--bare", str(work), str(bare), cwd=self.base)
        return str(bare)

    def make_run(self, remotes, pulls, live, tracks=("main", "release")):
        cfg = pp.parse_config({"author": AUTHOR, "repos": {r: {} for r in remotes}})
        targets = {t: pp.target_for(self.src.path, t, "HEAD") for t in tracks}
        work = self.base / f"work-{len(list(self.base.iterdir()))}"
        work.mkdir()
        gh = FakeGitHub(remotes, pulls)
        return pp.Run(self.src.path, gh, cfg, targets, list(tracks), live, work), gh

    def ci(self, path, sha):
        return f"jobs:\n  x:\n    uses: khorum-tech/public-cicd/{path}@{sha} # old\n"

    def test_dry_run_reports_and_pushes_nothing(self):
        bare = self.remote("r1", self.ci(".github/workflows/b.yml", self.src.c1))
        run, gh = self.make_run({"o/r1": bare}, {}, live=False)
        result = pp.process(run, run.config.repos[0])
        self.assertEqual(result.outcome, "would-open")
        self.assertIn(self.src.c3, result.diff)
        self.assertEqual(gh.created, [])
        self.assertEqual(pp.git("branch", "--list", cwd=bare), "* main")

    def test_live_without_pull_request_opens_one(self):
        bare = self.remote("r2", self.ci(".github/workflows/b.yml", self.src.c1))
        run, gh = self.make_run({"o/r2": bare}, {}, live=True)
        result = pp.process(run, run.config.repos[0])
        self.assertEqual(result.outcome, "opened")
        branch = f"chore/public-cicd-{self.src.c3[:7]}"
        content = pp.git("show", f"{branch}:.github/workflows/ci.yml", cwd=bare)
        self.assertIn(f"b.yml@{self.src.c3} # public-cicd main (PR 13 merge)", content)
        author = pp.git("log", "-1", "--format=%an <%ae>|%cn|%B", branch, cwd=bare)
        self.assertTrue(author.startswith("Test Author <test@example.com>|Test Author|Pin public-cicd to"))
        self.assertNotIn("Co-authored-by", author)
        self.assertEqual(gh.created[0][1]["head"], branch)

    def test_live_with_one_pull_request_adds_a_commit_there(self):
        bare = self.remote("r3", self.ci(".github/workflows/b.yml", self.src.c1), branches=("main", "feature"))
        pulls = {"o/r3": [{"number": 7, "head": {"ref": "feature", "repo": {"full_name": "o/r3"}}}]}
        run, gh = self.make_run({"o/r3": bare}, pulls, live=True)
        result = pp.process(run, run.config.repos[0])
        self.assertEqual(result.outcome, "pushed")
        self.assertIn(self.src.c3, pp.git("show", "feature:.github/workflows/ci.yml", cwd=bare))
        self.assertNotIn(self.src.c3, pp.git("show", "main:.github/workflows/ci.yml", cwd=bare))
        self.assertEqual(gh.created, [])

    def test_two_pull_requests_push_nothing(self):
        bare = self.remote("r4", self.ci(".github/workflows/b.yml", self.src.c1))
        pr = lambda n: {"number": n, "head": {"ref": f"f{n}", "repo": {"full_name": "o/r4"}}}
        run, _ = self.make_run({"o/r4": bare}, {"o/r4": [pr(1), pr(2)]}, live=True)
        result = pp.process(run, run.config.repos[0])
        self.assertEqual(result.outcome, "skipped")
        self.assertIn("#1, #2", result.detail)

    def test_fork_pull_requests_are_ignored(self):
        bare = self.remote("r5", self.ci(".github/workflows/b.yml", self.src.c1))
        fork = {"number": 3, "head": {"ref": "x", "repo": {"full_name": "someone/r5"}}}
        run, _ = self.make_run({"o/r5": bare}, {"o/r5": [fork]}, live=False)
        self.assertEqual(pp.process(run, run.config.repos[0]).outcome, "would-open")

    def test_unchanged_files_skip_the_repository(self):
        # a.yml and nested.yml did not change between c2 and c3; only b.yml did.
        bare = self.remote("r6", self.ci(".github/workflows/a.yml", self.src.c2))
        run, _ = self.make_run({"o/r6": bare}, {}, live=False)
        result = pp.process(run, run.config.repos[0])
        self.assertEqual(result.outcome, "skipped")
        self.assertIn("none of the files", result.detail)

    def test_skip_unchanged_off_moves_the_pins_anyway(self):
        bare = self.remote("r9", self.ci(".github/workflows/a.yml", self.src.c2))
        run, _ = self.make_run({"o/r9": bare}, {}, live=False)
        run.config.repos[0].skip_unchanged = False
        self.assertEqual(pp.process(run, run.config.repos[0]).outcome, "would-open")

    def test_up_to_date_and_newer_pins(self):
        bare = self.remote("r7", self.ci(".github/workflows/b.yml", self.src.c3))
        run, _ = self.make_run({"o/r7": bare}, {}, live=False, tracks=("release",))
        run.config.repos[0].track = "release"
        result = pp.process(run, run.config.repos[0])
        self.assertEqual(result.outcome, "up-to-date")
        self.assertIn("newer than", result.detail)

    def test_release_track_waits_for_its_run(self):
        bare = self.remote("r8", self.ci(".github/workflows/b.yml", self.src.c1))
        run, _ = self.make_run({"o/r8": bare}, {}, live=False, tracks=("main",))
        run.config.repos[0].track = "release"
        self.assertEqual(pp.process(run, run.config.repos[0]).outcome, "skipped")


if __name__ == "__main__":
    unittest.main()
