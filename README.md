# Public CI/CD Workflows

A collection of reusable GitHub Actions workflows and composite actions for CI/CD pipelines.

## Quick Start

Reference these workflows from your repository:

```yaml
jobs:
  build:
    uses: khorum-tech/public-cicd/.github/workflows/gradle-build.yml@main
    with:
      java-version: '21'
```

## Available Workflows

### Gradle Workflows

| Workflow | Description |
|----------|-------------|
| [`gradle-build.yml`](.github/workflows/gradle-build.yml) | Fast-fail compilation check |
| [`gradle-unit-tests.yml`](.github/workflows/gradle-unit-tests.yml) | Unit tests with Kover coverage |
| [`gradle-context-tests.yml`](.github/workflows/gradle-context-tests.yml) | Integration/context tests |
| [`gradle-matrix-tests.yml`](.github/workflows/gradle-matrix-tests.yml) | Parallel tests across modules |
| [`gradle-detect-modules.yml`](.github/workflows/gradle-detect-modules.yml) | Detect changed modules for matrix builds |
| [`gradle-detekt.yml`](.github/workflows/gradle-detekt.yml) | Detekt static analysis |
| [`gradle-task-commit.yml`](.github/workflows/gradle-task-commit.yml) | Run task and commit changes to PR |
| [`gradle-codeql.yml`](.github/workflows/gradle-codeql.yml) | CodeQL security analysis (Java/Kotlin) |
| [`gradle-coverage-upload.yml`](.github/workflows/gradle-coverage-upload.yml) | Kover report to Codecov, optional SonarCloud scan |
| [`sonar-issues-report.yml`](.github/workflows/sonar-issues-report.yml) | Sonar issues for a PR in the job summary and one updated PR comment |
| [`readme-quickstart.yml`](.github/workflows/readme-quickstart.yml) | Check a README quick start against real versions and run its example |

### Release and Publishing Workflows

| Workflow | Description |
|----------|-------------|
| [`release-create.yml`](.github/workflows/release-create.yml) | Run by hand: tag and release the version file (minus `-SNAPSHOT`), then start the publish workflow |
| [`release-verify-tag.yml`](.github/workflows/release-verify-tag.yml) | Check a `vX.Y.Z` tag against the version file and `main` |
| [`gradle-maven-central-publish.yml`](.github/workflows/gradle-maven-central-publish.yml) | Maven Central via vanniktech: dry-run, snapshot, upload, release |
| [`gradle-plugin-portal-publish.yml`](.github/workflows/gradle-plugin-portal-publish.yml) | Gradle Plugin Portal: dry-run, validate, release |
| [`github-release.yml`](.github/workflows/github-release.yml) | GitHub release with notes since the previous tag |
| [`website-version-update.yml`](.github/workflows/website-version-update.yml) | Set a released version on khorum.org (the publish workflows call it after a release) |

### Frontend Workflows

| Workflow | Description |
|----------|-------------|
| [`frontend-unit-tests-npm.yml`](.github/workflows/frontend-unit-tests-npm.yml) | Node.js/npm unit tests |
| [`frontend-unit-tests-bun.yml`](.github/workflows/frontend-unit-tests-bun.yml) | Bun unit tests |
| [`frontend-e2e-tests-npm.yml`](.github/workflows/frontend-e2e-tests-npm.yml) | Playwright E2E tests (npm) |
| [`frontend-e2e-tests-bun.yml`](.github/workflows/frontend-e2e-tests-bun.yml) | Playwright E2E tests (Bun) |

### Infrastructure Workflows

| Workflow | Description |
|----------|-------------|
| [`check-changes.yml`](.github/workflows/check-changes.yml) | Detect file changes with patterns |
| [`docker-build-push.yml`](.github/workflows/docker-build-push.yml) | Build and push Docker images |
| [`container-scan.yml`](.github/workflows/container-scan.yml) | Trivy scan of a container image, split into OS packages and libraries |
| [`security-scan.yml`](.github/workflows/security-scan.yml) | OSV-Scanner on dependencies (plus an optional image), reported in a PR comment or one open issue |
| [`deploy-digitalocean-ssh.yml`](.github/workflows/deploy-digitalocean-ssh.yml) | SSH deployment to DigitalOcean |
| [`version-bump.yml`](.github/workflows/version-bump.yml) | Bump version and commit (to a set branch, optionally only if it matches a released version) |
| [`notify-discord.yml`](.github/workflows/notify-discord.yml) | Discord notifications |
| [`propagate-pins.yml`](.github/workflows/propagate-pins.yml) | Runs here, not in callers: moves the khorum repositories' public-cicd pins to the new commit, in each one's open PR or one new PR ([guide](docs/propagation.md)) |

### Composite Actions

| Action | Description |
|--------|-------------|
| [`setup-java-gradle`](.github/actions/setup-java-gradle/action.yml) | Setup Java, Gradle, and caching |
| [`setup-node`](.github/actions/setup-node/action.yml) | Setup Node.js with npm caching |
| [`setup-bun`](.github/actions/setup-bun/action.yml) | Setup Bun with caching |
| [`check-path-changes`](.github/actions/check-path-changes/action.yml) | Check if specific paths changed |
| [`trivy-image-scan`](.github/actions/trivy-image-scan/action.yml) | Trivy scan of an image in a registry or the job's Docker daemon |

## Documentation

- **[Gradle Workflows](docs/gradle-workflows.md)** - Build, test, and code quality workflows
- **[Frontend Workflows](docs/frontend-workflows.md)** - Node.js, Bun, and Playwright testing
- **[Propagating public-cicd](docs/propagation.md)** - How pin updates reach the khorum repositories
- **[Infrastructure Workflows](docs/infrastructure-workflows.md)** - Docker, deployment, and utilities
- **[Release Workflows](docs/release-workflows.md)** - Tag releases, Maven Central, Plugin Portal, CodeQL, coverage, Sonar issues

## Examples

See the [`examples/`](examples/) directory for complete workflow examples:

| Example | Description |
|---------|-------------|
| [`simple-gradle-ci.yml`](examples/simple-gradle-ci.yml) | Minimal Gradle CI setup |
| [`pr-tests-complete.yml`](examples/pr-tests-complete.yml) | Full PR testing pipeline |
| [`gradle-task-commit.yml`](examples/gradle-task-commit.yml) | Auto-format and commit changes |
| [`monorepo-selective.yml`](examples/monorepo-selective.yml) | Selective testing for monorepos |
| [`deploy-complete.yml`](examples/deploy-complete.yml) | Full deployment pipeline |
| [`create-release.yml`](examples/create-release.yml) | Button that tags and releases VERSION, then starts the release workflow |
| [`release-maven-central.yml`](examples/release-maven-central.yml) | Publish a release to Maven Central, then bump the version |
| [`release-maven-central-tag-after-publish.yml`](examples/release-maven-central-tag-after-publish.yml) | Publish to Maven Central first, and tag and create the GitHub release only once Central has it |
| [`publish-manual.yml`](examples/publish-manual.yml) | By-hand publish trigger (dry-run, snapshot, upload) |
| [`release-gradle-plugin.yml`](examples/release-gradle-plugin.yml) | Publish a Gradle plugin release to the Plugin Portal, then bump the version |
| [`publish-gradle-plugin-manual.yml`](examples/publish-gradle-plugin-manual.yml) | By-hand Gradle plugin publish trigger (dry-run, validate) |
| [`frontend-only.yml`](examples/frontend-only.yml) | Frontend-only project |
| [`container-scan.yml`](examples/container-scan.yml) | Weekly scan of a published container image |
| [`security-scan.yml`](examples/security-scan.yml) | Dependency scan on PRs, release tags and a weekly schedule, with grouped Dependabot updates |

## Using Composite Actions

Composite actions can be used directly in your workflow steps:

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1

      - uses: khorum-tech/public-cicd/.github/actions/setup-java-gradle@main
        with:
          java-version: '21'

      - run: ./gradlew build
```

## License

MIT License - see [LICENSE](LICENSE) for details.
