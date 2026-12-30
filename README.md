# Vercroft .github

[![CI](https://github.com/Vercroft/.github/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Vercroft/.github/actions/workflows/ci.yml)

Vercroft's shared repository: the reusable full-history secret scan every repository calls, the check for a
repository's files and credits, and the default [SECURITY.md](SECURITY.md) and [CONTRIBUTING.md](CONTRIBUTING.md) for
repositories that have none of their own.

## How a change ships

```mermaid
flowchart LR
  P["pull request"] --> C["CI: secret scan, files and credits, zizmor, CodeQL, links"]
  C --> R["maintainer review and merge"]
  R --> T["release tag"]
  T --> U["each repository's Dependabot moves its pin"]
```

## Quick start

Every repository copies this file as `.github/workflows/secret-scan.yml` and keeps its own `.gitleaks.toml` at its root.
Nothing else is needed. Dependabot keeps the commit SHA and the version comment up to date.

```yaml
name: Secret scan

on:
  pull_request:

permissions: {}

concurrency:
  group: secret-scan-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  secret-scan:
    name: Secret scan
    uses: Vercroft/.github/.github/workflows/reusable-secret-scan.yml@<commit SHA> # <version tag>
    permissions:
      contents: read
```

GitHub reports the check as `Secret scan / Full history`, and that is the required check. The check name, the file path
and the inputs are this workflow's interface, so changing any of them is a major version.

The one input, `runs-on`, is the job's `runs-on` value as JSON (default `'"ubuntu-latest"'`); to pin a runner group,
add `with:` and `runs-on: '{"group":"my-group","labels":["self-hosted"]}'` to the job.

## Files and credits

One step in a job that exists already, with no secret and no permission of its own: it uses the job's token to ask
GitHub what an account is. It reads names, not file contents.

```yaml
      - uses: actions/checkout@<commit SHA> # <version tag>
        with: { fetch-depth: 0, persist-credentials: false }
      - uses: Vercroft/.github/check-files-and-credits@<commit SHA> # <version tag>
        with: { require-noreply-author: "true" } # "false" where outside work is taken
```

Public: add `types: [opened, synchronize, reopened, edited]` under `pull_request`. Your own files go in
`.github/allowed-files.toml`, each an `[[allow]]` with its exact `path` and a `reason`.

Working on this repository: install the commit hook with `pre-commit install`.

## More

The rules: [Engineering Practices](https://github.com/Vercroft/engineering-practices). Changes:
[CHANGELOG.md](CHANGELOG.md).

## Licence

MIT, see [LICENSE](LICENSE).
