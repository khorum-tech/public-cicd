# Propagating public-cicd to the khorum repositories

Repositories call public-cicd pinned to a commit, so a change here reaches a repository only when
its pins move. The **Propagate pins** workflow (`.github/workflows/propagate-pins.yml`) moves them:
when public-cicd changes, every repository listed in `.github/propagation.yml` gets its
`uses: khorum-tech/public-cicd/...@<sha>` lines pointed at the new commit.

- **One open pull request:** the change is a commit on that pull request's branch.
- **No open pull request:** the change goes on a new `chore/public-cicd-<sha>` branch with one new pull request.
- **More than one open pull request:** nothing is pushed, and the run says which ones are open.

It never merges. Pull requests from forks are ignored. The pin comment says what the pin is, for
example `# public-cicd main (PR 12 merge)` or `# public-cicd v1.2.0`, and the new pull request links
the public-cicd compare view so the change can be checked against the hash.

## When it runs

| Trigger | Repositories | Pushes? |
|---|---|---|
| Push to `main` | those with `track: main` | if `mode: live` |
| Push of a `v*` tag | those with `track: release` | if `mode: live` |
| Every evening (23:15 UTC) | all | if `mode: live`; catches up on deferred or failed runs |
| By hand | all, or the ones named | dry run unless `live` is picked; `include-unchanged` moves pins even where nothing a repository uses changed |

Runs never overlap. A live run inside the quiet hours (weekdays 8 AM to 5 PM Chicago by default)
only reports, and the evening run pushes. A manual run can override that.

Every run writes a table to its job summary: up to date, skipped (and why), a commit added, a pull
request opened, or what it would have done, with the diff for each repository.

## The repository list

`.github/propagation.yml`:

```yaml
mode: dry-run            # dry-run: only report. live: push.
author:                  # author and committer of the pin commits
  name: khorum_keeper
  email: 139578299+violabs-josh@users.noreply.github.com
quiet-hours:
  timezone: America/Chicago
  days: [mon, tue, wed, thu, fri]
  from: "08:00"
  to: "17:00"
defaults:
  track: main            # main: every merge to main. release: only v* tags.
  workflows: all         # or a list of calls to move
  skip-unchanged: true   # leave a repository alone when nothing it uses changed
repos:
  khorum-tech/spektr-dsl: {}
  khorum-tech/daidal:
    track: release
    workflows: [security-scan.yml]
```

Per repository:

- **`track`:** `main` follows every merge to public-cicd `main`. `release` follows only `v*`
  tags of public-cicd, so a repository can wait for a tagged public-cicd while others move on every
  merge.
- **`workflows`:** `all`, or the calls to move, each a file name (`security-scan.yml`), a path
  (`.github/actions/setup-java-gradle`) or a glob (`gradle-*.yml`). Calls left out keep their old
  pin, so a repository can take new security scanning without taking a new publish flow.
- **`skip-unchanged`:** when `true`, a repository is left alone if none of the public-cicd files it
  calls changed since its current pin (local `./.github/workflows/...` calls inside those files
  count too). That keeps pull requests for documentation-only changes away.

Only commit pins move. A call at a branch or tag such as `@main` is left alone and listed in the
summary. A pin already newer than the target stays as it is.

## Credentials and setup

The workflow uses the khorum version GitHub App, the same one that updates khorum.org: the `APP_ID`
organization variable and the `VERSION_BOT_PRIVATE_KEY` organization secret. For live runs the app
must be installed on every listed repository with these repository permissions:

- **Contents:** read and write (push the commit or branch)
- **Pull requests:** read and write (open the pull request)
- **Workflows:** read and write (GitHub refuses changes under `.github/workflows` without it)

Commits pushed with the app's token start the target repository's pull request checks like any
push, so required checks run on the new commit. Nothing in the target repositories starts this
workflow, so there is no loop. A repository whose stage deploys on pull request pushes deploys
for these commits too.

Without the app a dry run still works: it reads the repositories with the workflow's own token.
A live run without it stops with an error.

## Trying it

1. Leave `mode: dry-run` and run **Propagate pins** by hand. The summary shows what each repository
   would get.
2. Run it by hand with `live` for one repository (`repos: khorum-tech/spektr-dsl`) and check the commit.
3. Set `mode: live` so merges and the evening run push.

The script is `scripts/propagate_pins.py` (standard library only). Its tests run with
`python3 -m unittest discover -s scripts`.
