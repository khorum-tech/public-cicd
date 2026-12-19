# Release and Publishing Workflows

Reusable workflows for releasing Gradle projects: create the release from the version file,
verify the tag, publish to Maven Central or the Gradle Plugin Portal, then bump the version on
`main`. Also CodeQL and coverage uploads, which these projects usually run alongside.

The release flow they are built for:

1. `VERSION` (or another version file) on `main` holds the next version, e.g. `1.0.0`
   (a trailing `-SNAPSHOT` is allowed and dropped for the release).
2. Run the **Create Release** workflow by hand. It creates the `v1.0.0` tag and GitHub release
   at the head of `main`, then starts the release workflow on that tag.
3. The release workflow checks the tag, runs the checks, publishes and bumps `VERSION` on
   `main` to the next patch (or minor). It also runs when a release is published in the GitHub UI.

A release created with `GITHUB_TOKEN` does not fire `release` events in other workflows, so
Create Release starts the release workflow itself through `workflow_dispatch`, which
`GITHUB_TOKEN` is allowed to do. No extra token or GitHub App is needed.

### Tag after publish

In the flow above the tag and GitHub release exist before anything is published, so a release
that is cancelled or fails leaves a tag for a version that never reached Maven Central, and the
version file has to move past it. With `tag-after-publish: true` on Create Release the order is
reversed:

1. Create Release reads the version, checks that the tag is new and starts the release workflow
   on `main` with `version` and `sha` inputs. It creates nothing.
2. The release workflow checks that commit (`release-verify-tag.yml` with `sha`), runs the checks
   on it (`ref` on the build, detekt and unit test workflows) and publishes it.
3. `gradle-maven-central-publish.yml` with `wait-for-central` waits until Maven Central serves
   every published POM, and fails if one never shows up.
4. Only then does `github-release.yml` with `target` create the tag and GitHub release at that
   commit, and `version-bump.yml` bump the version on `main`.

Anything that stops before step 4 (a cancel, a failed check, a refused deployment, Central never
syncing) leaves no tag, so the same version can be released again. A deployment that Central took
but that took longer than `wait-for-central` to show up is the one case to finish by hand: check it
on central.sonatype.com, then create the tag and release (or rerun only the `github-release` and
`bump-version` jobs). The release workflow no longer listens for `release: published`, because a
release made in the GitHub UI would create the tag first.

See [`examples/release-maven-central-tag-after-publish.yml`](../examples/release-maven-central-tag-after-publish.yml)
and the commented `tag-after-publish` line in [`examples/create-release.yml`](../examples/create-release.yml).

### Skip releases with no changes

The release workflow bumps the version file after each release, so pressing Create Release again
releases the next version even when nothing changed. With `require-changes: true`, Create Release
first compares the commit with the previous release tag (the newest tag matching `tag-pattern`
that the commit contains) and stops with an error when every changed file is the version file or
matches `ignore-paths`. The run summary lists what changed, or what was ignored. With no earlier
tag it releases as usual.

```yaml
    with:
      publish-workflow: release.yml
      require-changes: true
      ignore-paths: |
        .github/**
        docs/**
        examples/**
        **/*.md
```

Each entry is a git glob: `**` matches across folders, so `**/*.md` covers Markdown files at any
depth, the root included. Leave out anything that ends up in the published artifacts or changes
how they are built, such as `src/**`, the build scripts and the version catalog.

Publishing works before any accounts exist: the `dry-run` modes need no secrets, and a `release`
without the publishing secrets skips that step with a warning so the rest still runs.

See [`examples/create-release.yml`](../examples/create-release.yml) for the button,
[`examples/release-maven-central.yml`](../examples/release-maven-central.yml) for a full
release workflow and [`examples/publish-manual.yml`](../examples/publish-manual.yml) for a
by-hand publish trigger. For a Gradle plugin, the same pair is
[`examples/release-gradle-plugin.yml`](../examples/release-gradle-plugin.yml) and
[`examples/publish-gradle-plugin-manual.yml`](../examples/publish-gradle-plugin-manual.yml);
the Create Release button is the same.

---

## release-create.yml

Run from a `workflow_dispatch` caller. Reads the version file on the release branch, drops a
trailing `-SNAPSHOT`, fails if the tag already exists, then creates the tag and GitHub release at
the branch head with the commits since the previous release as notes. With `publish-workflow`
set, it then starts that workflow on the new tag. The calling job must grant `contents: write`,
plus `actions: write` when `publish-workflow` is set.

```yaml
on:
  workflow_dispatch:

jobs:
  create-release:
    permissions:
      contents: write
      actions: write
    uses: khorum-tech/public-cicd/.github/workflows/release-create.yml@main
    with:
      publish-workflow: release.yml
```

The publish workflow should listen for both events:

```yaml
on:
  release:
    types: [published]
  workflow_dispatch:
```

| Input | Default | Description |
|-------|---------|-------------|
| `version-file` | `'VERSION'` | File holding `X.Y.Z` or `X.Y.Z-SNAPSHOT` |
| `release-branch` | `'main'` | Branch to release from |
| `tag-pattern` | `'v*'` | Glob used to find the previous release |
| `extra-notes` | `''` | Text added after the commit list |
| `publish-workflow` | `''` | Workflow file to start on the new tag, e.g. `release.yml` |
| `require-changes` | `false` | Stop without releasing when nothing outside `ignore-paths` and the version file changed since the previous release tag (see [Skip releases with no changes](#skip-releases-with-no-changes)) |
| `ignore-paths` | `''` | Paths that don't count as a change for `require-changes`, one per line or space-separated git globs, e.g. `.github/**` |
| `tag-after-publish` | `false` | Create no tag or release; start `publish-workflow` on the release branch with `version` and `sha` inputs (see [Tag after publish](#tag-after-publish)) |

| Output | Description |
|--------|-------------|
| `version` | Released version, e.g. `1.2.3` |
| `tag` | Created tag, e.g. `v1.2.3` (with `tag-after-publish`, the tag the release workflow will create) |
| `sha` | Commit being released |

---

## release-verify-tag.yml

Fails unless the tag looks like `v1.2.3`, matches the version file at the tagged commit (ignoring
a trailing `-SNAPSHOT`), and sits on the release branch.

```yaml
jobs:
  verify-tag:
    uses: khorum-tech/public-cicd/.github/workflows/release-verify-tag.yml@main
    with:
      version-file: VERSION
```

| Input | Default | Description |
|-------|---------|-------------|
| `version-file` | `'VERSION'` | File holding `X.Y.Z` or `X.Y.Z-SNAPSHOT` |
| `release-branch` | `'main'` | Branch the tagged commit must be on (empty skips) |
| `tag` | `''` | Tag to check (defaults to the triggering tag) |
| `sha` | `''` | Commit to check before it is tagged (tag after publish); needs `tag`, which must not exist yet |

| Output | Description |
|--------|-------------|
| `version` | Version without the `v`, e.g. `1.2.3` |
| `tag` | The tag, e.g. `v1.2.3` |
| `sha` | The checked commit |

---

## gradle-maven-central-publish.yml

Publishes through the Central Portal with the `com.vanniktech.maven.publish` plugin.

| Mode | What it does | Needs |
|------|--------------|-------|
| `dry-run` | Builds jars, sources, javadoc and POM into a local repo and attaches them to the run | Nothing (signs if `GPG_SIGNING_KEY` is set) |
| `snapshot` | `publishToMavenCentral` with `snapshot-gradle-args` (default `-Psnapshot=true`) | Central token; SNAPSHOTs enabled for the namespace |
| `upload` | `publishToMavenCentral`: uploads a deployment without releasing it | Central token, signing key |
| `release` | `publishAndReleaseToMavenCentral` | Central token, signing key (skips with a warning without the token) |

```yaml
jobs:
  publish:
    uses: khorum-tech/public-cicd/.github/workflows/gradle-maven-central-publish.yml@main
    with:
      mode: release
      module: ':app'        # optional, for a multi-project build
    secrets: inherit
```

| Input | Default | Description |
|-------|---------|-------------|
| `mode` | (required) | `dry-run`, `snapshot`, `upload` or `release` |
| `module` | `''` | Gradle project to publish, e.g. `:app` |
| `version-file` | `'VERSION'` | Shown in the run summary |
| `snapshot-gradle-args` | `'-Psnapshot=true'` | Arguments that make the build add `-SNAPSHOT` |
| `gradle-args` | `''` | Extra Gradle arguments |
| `require-secrets` | `false` | Fail a `release` without the Central token instead of skipping |
| `environment` | `''` | GitHub environment for the publish job; its protection rules must pass first |
| `ref` | `''` | Ref to check out |
| `wait-for-central` | `0` | After a `release`, minutes to wait for every published POM on repo1.maven.org; the job fails if one never shows up (0 does not wait) |
| `java-version` | `'21'` | Java version |
| `website-update` | `true` | After a `release`, show the new version on khorum.org (see below) |
| `website-package` | `''` | Names to update there; empty uses the `group:artifact` of each POM the release built |

Secrets: `MAVEN_CENTRAL_USERNAME`, `MAVEN_CENTRAL_PASSWORD`, `GPG_SIGNING_KEY`,
`GPG_SIGNING_PASSWORD`, `VERSION_BOT_PRIVATE_KEY` (all optional; each mode checks what it needs). Secrets stored in the
`environment` only reach the job with `secrets: inherit`; secrets mapped by name come from the
caller's repository or organization.

| Output | Description |
|--------|-------------|
| `maven-central` | `published`, `uploaded`, `snapshot`, `skipped` or `dry-run` |
| `version` | Version from the version file |
| `website-updated` | Packages whose version changed on khorum.org |

---

## gradle-plugin-portal-publish.yml

Publishes a Gradle plugin with `com.gradle.plugin-publish`.

| Mode | What it does | Needs |
|------|--------------|-------|
| `dry-run` | Builds the plugin jar, POM and plugin marker into a local repo and attaches them | Nothing |
| `validate` | `publishPlugins --validate-only` | Portal keys |
| `release` | `publishPlugins` | Portal keys (skips with a warning without them) |

```yaml
jobs:
  publish:
    uses: khorum-tech/public-cicd/.github/workflows/gradle-plugin-portal-publish.yml@main
    with:
      mode: release
    secrets: inherit
```

Inputs match `gradle-maven-central-publish.yml` except there is no `snapshot-gradle-args`, and an
empty `website-package` uses the plugin id of each plugin marker the release built.
Secrets: `GRADLE_PUBLISH_KEY`, `GRADLE_PUBLISH_SECRET`, `GPG_SIGNING_KEY`, `GPG_SIGNING_PASSWORD`,
`VERSION_BOT_PRIVATE_KEY`.
Output: `plugin-portal` (`published`, `validated`, `skipped` or `dry-run`), `version` and
`website-updated`.

The Portal has no snapshots and never lets a version be published twice, so use `dry-run` or
`validate` to test, and let Create Release cut the real version. The first publish of a new plugin
id waits for the Portal's manual review. Pass `gradle_plugin_id` to `notify-discord.yml` to put the
plugin id and a Plugin Portal link on the release card.

---

## website-version-update.yml

Keeps khorum.org's version numbers current. After a successful `release`, both publish workflows
call it for the packages they published: it sets `version` on the matching package entries in
`apps.yaml` of `khorum-tech/khorum-website` and commits that straight to its `main`. The site deploys
on that push and skips its test job for a one-commit, `apps.yaml`-only change (its build still checks
the file). A package that `apps.yaml` doesn't list is skipped, so adding a library to the site is
still a hand edit there; after that, releases keep its version current.

It commits as the khorum version GitHub App. Each run makes a token with
`actions/create-github-app-token` that lasts an hour and reaches only `khorum-website`, with Contents
write. The app ID comes from the `APP_ID` organization variable, and the key from the
`VERSION_BOT_PRIVATE_KEY` organization secret, passed with `secrets: inherit`. The app has to be
installed on `khorum-website` with Contents read and write.

It never fails a release: missing app credentials, an app without access, a SNAPSHOT version or an
unlisted package leaves a notice instead. Set `website-update: false` on a publish call to opt out.

It commits directly rather than through a PR because `khorum-website` has auto-merge off and `main`
unprotected: a PR would wait for a person, while a direct commit deploys at once and keeps the
change to one line per package.

To call it on its own (for example from an npm release):

```yaml
  website:
    needs: publish
    uses: khorum-tech/public-cicd/.github/workflows/website-version-update.yml@main
    with:
      registry: npm
      packages: '@khorum/daidal-core'
      version: ${{ needs.publish.outputs.version }}
    secrets: inherit
```

| Input | Default | Description |
|-------|---------|-------------|
| `registry` | (required) | `maven-central`, `gradle-plugin-portal`, `npm` or `github`, as `apps.yaml` names it |
| `packages` | (required) | Names as `apps.yaml` lists them, separated by spaces or new lines |
| `version` | (required) | Released version, e.g. `1.4.0` |
| `website-repo` | `'khorum-tech/khorum-website'` | Repository of the site |
| `website-file` | `'apps.yaml'` | File that lists the packages |
| `website-branch` | `'main'` | Branch to commit to |

Output: `updated`, the packages whose version changed.

---

## github-release.yml

Creates a GitHub release for the tag, with the commits since the previous `v*` tag as notes.
Leaves an existing release alone. The calling job must grant `contents: write`.

```yaml
jobs:
  github-release:
    needs: [verify-tag, publish]
    permissions:
      contents: write
    uses: khorum-tech/public-cicd/.github/workflows/github-release.yml@main
    with:
      extra-notes: ${{ needs.publish.outputs.maven-central == 'skipped' && 'Not published to Maven Central.' || '' }}
```

| Input | Default | Description |
|-------|---------|-------------|
| `tag` | `''` | Tag to release (defaults to the triggering tag) |
| `target` | `''` | Commit to create the tag at when it doesn't exist yet (tag after publish); needs `tag` |
| `tag-pattern` | `'v*'` | Glob used to find the previous release |
| `extra-notes` | `''` | Text added after the commit list |

---

## version-bump.yml (release use)

See [infrastructure-workflows.md](infrastructure-workflows.md#version-bumpyml) for all inputs.
After a release, set `ref` (a release runs on the tag, which has no branch to push to) and
`only-if-version` (so nothing is bumped if `main` already moved on). A `-SNAPSHOT` suffix in the
file is kept: `1.2.3-SNAPSHOT` becomes `1.2.4-SNAPSHOT`. The calling job must grant `contents: write`.

```yaml
jobs:
  bump-version:
    needs: [verify-tag, publish]
    permissions:
      contents: write
    uses: khorum-tech/public-cicd/.github/workflows/version-bump.yml@main
    with:
      ref: main
      only-if-version: ${{ needs.verify-tag.outputs.version }}
      bump-type: patch
```

---

## gradle-codeql.yml

CodeQL for Java/Kotlin. The calling job must grant `security-events: write`, `contents: read`
and `actions: read`.

```yaml
jobs:
  codeql:
    permissions:
      actions: read
      contents: read
      security-events: write
    uses: khorum-tech/public-cicd/.github/workflows/gradle-codeql.yml@main
```

Inputs: `languages` (`'java-kotlin'`), `build-tasks` (`'classes testClasses'`), `gradle-args`,
`java-version`.

---

## gradle-coverage-upload.yml

Generates the Kover XML report, uploads it to Codecov and optionally runs a SonarCloud scan.
A missing `CODECOV_TOKEN` or `SONAR_TOKEN` skips that upload with a warning.

```yaml
jobs:
  coverage:
    uses: khorum-tech/public-cicd/.github/workflows/gradle-coverage-upload.yml@main
    with:
      sonar-enabled: true
    secrets: inherit
```

| Input | Default | Description |
|-------|---------|-------------|
| `coverage-report-task` | `'koverXmlReport'` | Kover task |
| `report-path` | `'build/reports/kover/report.xml'` | Report to upload |
| `codecov-enabled` | `true` | Upload to Codecov |
| `sonar-enabled` | `false` | Run `./gradlew sonar` (needs the `org.sonarqube` plugin) |
| `sonar-task` | `'sonar'` | Sonar task |
| `ref` | `''` | Ref to check out (e.g. `main` for a baseline) |
| `sonar-report-task-file` | `'build/sonar/report-task.txt'` | Scanner file read for the outputs below |

Outputs: `sonar-project-key` and `sonar-ce-task-id`, read from the scanner's `report-task.txt`
after a scan (empty when no scan ran). Pass them to `sonar-issues-report.yml` to list the
findings on the PR.

---

## sonar-issues-report.yml

Reads a pull request's open Sonar issues, the quality gate conditions it fails and the security
hotspots still to review, writes them to the job summary and keeps one PR comment up to date with
the same tables. The comment starts with a hidden `<!-- khorum-sonar-issues -->` marker and is
edited on every run instead of posted again. On a push (no pull request) it reports the branch in
the summary only.

It waits for the analysis first: for the task in `ce-task-id` when given, otherwise until the
project has nothing queued. `SONAR_TOKEN` is optional for public projects.

After the coverage job:

```yaml
jobs:
  coverage:
    uses: khorum-tech/public-cicd/.github/workflows/gradle-coverage-upload.yml@main
    with:
      sonar-enabled: true
    secrets: inherit

  sonar-issues:
    needs: coverage
    if: needs.coverage.outputs.sonar-project-key != ''
    permissions:
      pull-requests: write
    uses: khorum-tech/public-cicd/.github/workflows/sonar-issues-report.yml@main
    with:
      project-key: ${{ needs.coverage.outputs.sonar-project-key }}
      ce-task-id: ${{ needs.coverage.outputs.sonar-ce-task-id }}
    secrets: inherit
```

For a project that SonarCloud analyses on its own (automatic analysis), give the key and leave
`ce-task-id` out: `project-key: my-org_my-repo`.

| Input | Default | Description |
|-------|---------|-------------|
| `project-key` | required | Sonar project key |
| `ce-task-id` | `''` | Analysis task to wait for |
| `host-url` | `'https://sonarcloud.io'` | Sonar server |
| `pull-request` | `''` | PR number; empty uses the triggering PR |
| `branch` | `''` | Branch reported when there is no PR; empty uses the triggering ref |
| `max-issues` | `100` | Most issues listed |
| `wait-timeout` | `300` | Seconds to wait for the analysis |
| `pr-comment` | `true` | Create or update the PR comment |
| `comment-marker` | `'khorum-sonar-issues'` | Marker that identifies the comment |

Outputs: `issue-count`, `hotspot-count`, `quality-gate` (`OK`, `ERROR`, `WARN`, `NONE` or `UNKNOWN`).

The comment looks like this:

```markdown
## Sonar: 2 open issues, quality gate failed

[Open in Sonar](https://sonarcloud.io/summary/new_code?id=my-org_my-repo&pullRequest=12) for pull request #12, project `my-org_my-repo`, commit `abc1234`.

### Quality gate conditions not met

| Metric | Actual | Needed | Status |
|---|---|---|---|
| new_coverage | 52.3 | >= 80 | ERROR |

### Open issues

| Severity | Type | Location | Issue | Rule |
|---|---|---|---|---|
| CRITICAL | code smell | `src/main/kotlin/Foo.kt:14` | [Define a constant instead of duplicating "x" 4 times.](https://sonarcloud.io/project/issues?...) | kotlin:S1192 |
| MAJOR | bug | `src/main/kotlin/Bar.kt:7` | [Remove this useless assignment.](https://sonarcloud.io/project/issues?...) | kotlin:S1854 |
```
