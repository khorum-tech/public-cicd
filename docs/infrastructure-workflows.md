# Infrastructure Workflows

Reusable workflows for change detection, Docker builds, container image and dependency scans, deployments, version management, and notifications.

## check-changes.yml

Detect file changes between branches using include/exclude patterns.

```yaml
jobs:
  check-backend:
    uses: khorum-tech/public-cicd/.github/workflows/check-changes.yml@main
    with:
      mode: exclude
      exclude-patterns: '^(frontend/|docs/)'

  build:
    needs: check-backend
    if: needs.check-backend.outputs.changed == 'true'
    runs-on: ubuntu-latest
    steps:
      - run: echo "Backend changed!"
```

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `include-patterns` | `''` | Regex for paths to INCLUDE |
| `exclude-patterns` | `''` | Regex for paths to EXCLUDE |
| `mode` | `'include'` | Detection mode: `include` or `exclude` |
| `base-ref` | `''` | Base branch (auto-detected for PRs) |
| `runs-on` | `'ubuntu-latest'` | Runner |

### Outputs

| Output | Description |
|--------|-------------|
| `changed` | `'true'` or `'false'` |
| `changed-files` | Comma-separated list of changed files |

### Examples

**Include only Kotlin/Java files:**
```yaml
with:
  mode: include
  include-patterns: '\.(kt|java)$'
```

**Exclude frontend and docs:**
```yaml
with:
  mode: exclude
  exclude-patterns: '^(frontend/|docs/|\.github/)'
```

---

## docker-build-push.yml

Build and push Docker images to a container registry.

```yaml
jobs:
  docker:
    uses: khorum-tech/public-cicd/.github/workflows/docker-build-push.yml@main
    with:
      image-name: 'username/my-app'
      registry: 'docker.io'
      platforms: 'linux/amd64,linux/arm64'
    secrets:
      REGISTRY_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      REGISTRY_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `image-name` | (required) | Full image name (e.g., `user/repo`) |
| `registry` | `'docker.io'` | Container registry |
| `platforms` | `'linux/amd64'` | Target platforms (comma-separated) |
| `context` | `'.'` | Build context path |
| `dockerfile` | `'Dockerfile'` | Path to Dockerfile |
| `version-file` | `'VERSION'` | Path to VERSION file (empty to skip) |
| `build-args` | `''` | Build arguments (newline-separated) |
| `extra-tags` | `''` | Additional tags (newline-separated) |
| `push` | `true` | Push image to registry |
| `cache-enabled` | `true` | Enable GitHub Actions cache |
| `runs-on` | `'ubuntu-latest'` | Runner |

### Secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `REGISTRY_USERNAME` | Yes | Registry username |
| `REGISTRY_TOKEN` | Yes | Registry token/password |

### Outputs

| Output | Description |
|--------|-------------|
| `version` | Version from VERSION file |
| `image-digest` | Image digest |
| `image-tags` | Image tags |

---

## container-scan.yml

Scan a container image in a registry with [Trivy](https://trivy.dev). The job summary splits the
findings into **OS packages** (they come from the base image, so a newer or hardened base fixes
them) and **libraries** (the app's own dependencies, fixed by version bumps). It reports only,
unless `fail-on` is set.

```yaml
jobs:
  scan:
    permissions:
      actions: read
      contents: read
      security-events: write   # only needed with upload-sarif
    uses: khorum-tech/public-cicd/.github/workflows/container-scan.yml@main
    with:
      image-ref: 'docker.io/username/my-app:latest'
      upload-sarif: true
      fail-on: 'CRITICAL,HIGH'
      fail-on-pkg-types: 'os'
```

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `image-ref` | (required) | Image to scan (`user/app:tag` or `user/app@sha256:...`) |
| `registry` | `'docker.io'` | Registry to log in to when the secrets are passed |
| `severity` | all | Severities to report (comma-separated) |
| `ignore-unfixed` | `false` | Leave out findings with no fixed version yet |
| `fail-on` | `''` | Severities that fail the job (e.g. `CRITICAL,HIGH`); empty reports only |
| `fail-on-pkg-types` | `'os,library'` | Which findings can fail the job: `os`, `library`, or both |
| `fail-on-fixable-only` | `true` | Only findings with a fixed version can fail the job |
| `trivyignores` | `''` | Comma-separated paths to `.trivyignore` files in the calling repository |
| `upload-sarif` | `false` | Send the findings to GitHub code scanning (Security tab) |
| `sarif-category` | `'container-image'` | Code scanning category, to keep several images apart |
| `report-name` | `'trivy-image-report'` | Name of the attached Trivy JSON report |
| `trivy-version` | `'v0.77.0'` | Trivy version to install |
| `runs-on` | `'ubuntu-latest'` | Runner |

### Secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `REGISTRY_USERNAME` | No | Registry username, for private images |
| `REGISTRY_TOKEN` | No | Registry token/password, for private images |

### Outputs

| Output | Description |
|--------|-------------|
| `os-total` | Findings in OS packages |
| `library-total` | Findings in application libraries |
| `critical` | CRITICAL findings |
| `high` | HIGH findings |

### Scanning an image built in the same job

A reusable workflow runs in its own job, so it can't see an image that only exists in another
job's Docker daemon (for example one built by Jib's `jibDockerBuild` in a PR). Use the
`trivy-image-scan` action as a step in that job; it takes the same scan and `fail-on` inputs:

```yaml
      - name: Build image
        run: ./gradlew :app:jibDockerBuild -Djib.to.image=my-app:local

      - name: Scan image
        uses: khorum-tech/public-cicd/.github/actions/trivy-image-scan@main
        with:
          image-ref: my-app:local
```

---

## security-scan.yml

Find known vulnerabilities in a repository's dependencies with
[OSV-Scanner](https://google.github.io/osv-scanner/), and optionally in a published image with
Trivy, and report them where they get noticed:

- **Pull requests:** one comment, edited on each run, that marks the findings the pull request
  adds (🆕) apart from those already on the base branch.
- **Schedule, release tags, manual runs:** one open issue titled "Security scan". Later runs
  edit it and add a short comment when the findings change, so watchers get a notification
  without a pile of issues. A clean run closes it.
- **Always:** the job summary, and with `upload-sarif` the repository's Security tab.

OSV-Scanner reads lockfiles and manifests (`package-lock.json`, `bun.lock`,
`gradle/verification-metadata.xml`, `gradle.lockfile`, `pom.xml` and others). For a Gradle build
the workflow also sends the resolved dependency graph to GitHub, so Dependabot alerts cover
transitive dependencies. It reports only, unless `fail-on` is set; on a pull request `fail-on`
counts only the findings the pull request adds.

```yaml
on:
  pull_request:
    branches: [main]
  push:
    tags: ['v*']
  schedule:
    - cron: '23 6 * * 1'
  workflow_dispatch:

jobs:
  security:
    permissions:
      actions: read
      contents: write          # dependency graph submission
      security-events: write   # upload-sarif
      pull-requests: write     # PR comment
      issues: write            # the "Security scan" issue
    uses: khorum-tech/public-cicd/.github/workflows/security-scan.yml@main
    with:
      image-ref: 'docker.io/username/my-app:latest'   # optional
```

GitHub pauses scheduled workflows in a public repository after 60 days without activity, so a
quiet repository's weekly scan needs re-enabling from the Actions tab now and then.

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `scan-path` | `'.'` | Directory to scan, recursively |
| `gradle-dependency-graph` | `true` | Submit the Gradle dependency graph when the repository has a Gradle wrapper |
| `gradle-build-root` | `'.'` | Directory of the Gradle build |
| `java-version` | `'21'` | JDK used to resolve the dependency graph |
| `java-distribution` | `'temurin'` | JDK distribution |
| `image-ref` | `''` | Published image to scan with Trivy too; empty skips it |
| `registry` | `'docker.io'` | Registry to log in to when the secrets are passed |
| `image-ignore-unfixed` | `false` | Leave image findings with no fixed version out |
| `fail-on` | `''` | Severities that fail the job (e.g. `CRITICAL,HIGH`); empty reports only |
| `upload-sarif` | `true` | Send the findings to GitHub code scanning (Security tab) |
| `pr-comment` | `true` | Keep the report comment on pull requests |
| `report-issue` | `true` | Outside pull requests, keep one open findings issue and close it when clean |
| `issue-title` | `'Security scan'` | Title of the findings issue |
| `report-marker` | `'khorum-security-scan'` | Hidden marker that identifies the comment and issue |
| `max-findings` | `100` | Most findings to list per table |
| `trivy-version` | `'v0.77.0'` | Trivy version for the image scan |
| `runs-on` | `'ubuntu-latest'` | Runner |

The OSV-Scanner release is pinned in the workflow with its SHA-256 checksum, so it changes only
when this file does.

### Secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `REGISTRY_USERNAME` | No | Registry username, for a private image |
| `REGISTRY_TOKEN` | No | Registry token/password, for a private image |

### Outputs

| Output | Description |
|--------|-------------|
| `total` | Findings in the report (dependencies and image) |
| `new` | Dependency findings a pull request adds |
| `critical` | CRITICAL findings |
| `high` | HIGH findings |

### Dependabot alongside it

The scan reports; Dependabot opens the fixes. `examples/security-scan.yml` ends with a
`.github/dependabot.yml` that puts every ecosystem's updates into one weekly pull request.

---

## deploy-digitalocean-ssh.yml

Deploy to DigitalOcean droplets via SSH using Docker Compose.

```yaml
jobs:
  deploy:
    uses: khorum-tech/public-cicd/.github/workflows/deploy-digitalocean-ssh.yml@main
    with:
      remote-directory: '~/app'
      compose-file: 'docker-compose.prod.yml'
    secrets:
      DO_SSH_KEY: ${{ secrets.DO_SSH_KEY }}
      DO_HOST: ${{ secrets.DO_HOST }}
      DO_USER: ${{ secrets.DO_USER }}
      DO_KNOWN_HOSTS: ${{ secrets.DO_KNOWN_HOSTS }}
      DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `remote-directory` | `'~/app'` | Remote directory for deployment |
| `compose-file` | `'docker-compose.yml'` | Docker compose file to copy |
| `compose-profile` | `''` | Docker compose profile to use |
| `runs-on` | `'ubuntu-latest'` | Runner |

### Secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `DO_SSH_KEY` | Yes | SSH private key |
| `DO_HOST` | Yes | DigitalOcean host IP/domain |
| `DO_USER` | Yes | SSH username |
| `DO_KNOWN_HOSTS` | No | Known hosts entry (auto-scanned if not provided) |
| `DOCKERHUB_USERNAME` | Yes | Docker Hub username |
| `DOCKERHUB_TOKEN` | Yes | Docker Hub token |

---

## version-bump.yml

Bump semantic version and commit the change.

```yaml
jobs:
  bump:
    uses: khorum-tech/public-cicd/.github/workflows/version-bump.yml@main
    with:
      version-file: 'VERSION'
      bump-type: 'patch'
      commit-message: 'chore: bump version to {version} [skip ci]'
    secrets:
      GIT_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `version-file` | `'VERSION'` | Path to VERSION file (`X.Y.Z`; a `-SNAPSHOT` suffix is kept) |
| `bump-type` | `'patch'` | Version component: `major`, `minor`, `patch` |
| `commit-message` | `'chore: bump version to {version} [skip ci]'` | Commit message (`{version}` replaced) |
| `git-user-name` | `'github-actions[bot]'` | Git user name |
| `git-user-email` | `'github-actions[bot]@users.noreply.github.com'` | Git user email |
| `ref` | `''` | Branch to check out and push to, e.g. `main` (needed when called from a tag push) |
| `only-if-version` | `''` | Only bump when the file holds this version, otherwise skip with a warning |
| `runs-on` | `'ubuntu-latest'` | Runner |

### Secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `GIT_TOKEN` | No | Token for pushing (defaults to `GITHUB_TOKEN`) |

### Outputs

| Output | Description |
|--------|-------------|
| `old-version` | Version before bump |
| `new-version` | Version after bump (empty when skipped) |
| `bumped` | `'true'` when bumped and pushed, `'false'` when skipped |

---

## notify-discord.yml

Send rich Discord notifications about workflow results.

```yaml
jobs:
  notify:
    needs: [build, test, deploy]
    if: always()
    uses: khorum-tech/public-cicd/.github/workflows/notify-discord.yml@main
    with:
      workflow_name: ${{ github.workflow }}
      build_result: ${{ needs.build.result }}
      test_result: ${{ needs.test.result }}
      deploy_result: ${{ needs.deploy.result }}
      pr_title: ${{ github.event.pull_request.title }}
      pr_number: ${{ github.event.pull_request.number }}
    secrets:
      DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
```

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `workflow_name` | (required) | Name of the calling workflow |
| `build_result` | `'skipped'` | Result of build job |
| `test_result` | `'skipped'` | Result of test job |
| `context_tests_json` | `'{}'` | JSON object of context test results |
| `frontend_result` | `'skipped'` | Result of frontend test job |
| `e2e_result` | `'skipped'` | Result of E2E test job |
| `detekt_result` | `'skipped'` | Result of Detekt job |
| `deploy_result` | `'skipped'` | Result of deploy job |
| `pr_title` | `''` | Pull request title |
| `pr_number` | `''` | Pull request number |
| `version` | `''` | Current version |
| `next_version` | `''` | Next version |
| `custom_title` | `''` | Custom title override |
| `custom_description` | `''` | Custom description override (used only when the run succeeded) |
| `app_name` | repository name | Name shown in the title |
| `maven_coordinates` | `''` | `groupId:artifactId`; with `version`, adds the full coordinates and a Maven Central link |
| `gradle_plugin_id` | `''` | Gradle plugin id; with `version`, adds the `plugins {}` line and a Gradle Plugin Portal link |
| `failure_description` | `'The run failed. Open it for details.'` | Description when the run failed |
| `runs-on` | `'ubuntu-latest'` | Runner |

The title names the app and version (`Release: spektr-dsl v1.1.0`, or `Deploy: …` when `deploy_result`
is set) and ends in `failed` when any result is `failure`. A successful run on a tag links the GitHub
release, and every card links the commit and the workflow run.

### Secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `DISCORD_WEBHOOK_URL` | Yes | Discord webhook URL |

### Context Tests JSON Example

```yaml
with:
  context_tests_json: |
    {
      "Component Tests": "${{ needs.component-tests.result }}",
      "API Tests": "${{ needs.api-tests.result }}",
      "Flow Tests": "${{ needs.flow-tests.result }}"
    }
```

---

## Complete Deployment Pipeline Example

```yaml
name: Deploy

on:
  push:
    branches: [main]

jobs:
  check-changes:
    uses: khorum-tech/public-cicd/.github/workflows/check-changes.yml@main
    with:
      mode: exclude
      exclude-patterns: '^(docs/|\.github/)'

  build:
    needs: check-changes
    if: needs.check-changes.outputs.changed == 'true'
    uses: khorum-tech/public-cicd/.github/workflows/docker-build-push.yml@main
    with:
      image-name: 'myuser/myapp'
    secrets:
      REGISTRY_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      REGISTRY_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}

  deploy:
    needs: build
    uses: khorum-tech/public-cicd/.github/workflows/deploy-digitalocean-ssh.yml@main
    with:
      remote-directory: '~/myapp'
    secrets:
      DO_SSH_KEY: ${{ secrets.DO_SSH_KEY }}
      DO_HOST: ${{ secrets.DO_HOST }}
      DO_USER: ${{ secrets.DO_USER }}
      DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}

  version-bump:
    needs: deploy
    uses: khorum-tech/public-cicd/.github/workflows/version-bump.yml@main
    with:
      bump-type: 'patch'

  notify:
    needs: [build, deploy, version-bump]
    if: always()
    uses: khorum-tech/public-cicd/.github/workflows/notify-discord.yml@main
    with:
      workflow_name: ${{ github.workflow }}
      build_result: ${{ needs.build.result }}
      deploy_result: ${{ needs.deploy.result }}
      version: ${{ needs.version-bump.outputs.new-version }}
    secrets:
      DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
```
