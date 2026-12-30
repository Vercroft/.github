<h1 align="center">Vercroft .github</h1>

<p align="center"><b>One gate for every repository.</b></p>

<p align="center">
  The checks and default pages that every Vercroft repository shares.<br>
  Changed once here, then picked up everywhere.
</p>

<p align="center">
  <a href="#add-the-secret-scan"><b>Add the secret scan</b></a>
  &nbsp;·&nbsp; <a href="#add-files-and-credits"><b>Add files and credits</b></a>
  &nbsp;·&nbsp; <a href="CHANGELOG.md">What changed</a>
</p>

<p align="center">
  <a href="https://github.com/Vercroft/.github/actions/workflows/ci.yml"><img src="https://github.com/Vercroft/.github/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
</p>

## What a repository gets

| | What it does | How it arrives |
|---|---|---|
| **Secret scan** | Looks for keys and passwords in the full history | One small workflow file |
| **Files and credits** | Lets only project files in, and credits people | One step in a job you already have |
| **Default pages** | [SECURITY.md](SECURITY.md) and [CONTRIBUTING.md](CONTRIBUTING.md) | By itself, where a repository has none of its own |

## How a change reaches every repository

```mermaid
flowchart LR
  P(["Pull request<br>here"]) --> C(["The checks<br>run on it"]) --> R(["A maintainer<br>merges"]) --> T(["Release tag"]) --> U(["Dependabot moves<br>each repository's pin"])
  classDef sky fill:#24395f,stroke:#24395f,color:#f6f1e4
  classDef field fill:#3b7358,stroke:#3b7358,color:#ffffff
  classDef lamp fill:#ffd27a,stroke:#ffd27a,color:#3a2a10
  class P,C sky
  class R,T field
  class U lamp
```

The default pages need no tag: they apply from `main`.

## Quick start

### Add the secret scan

Copy this file as `.github/workflows/secret-scan.yml` and keep a `.gitleaks.toml` at the repository's root. Nothing
else is needed.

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

> [!IMPORTANT]
> The required check is called `Secret scan / Full history`. Its name, the file's path and its inputs stay the same
> within a major version.

<details>
<summary>Run it on your own runners</summary>

The one input, `runs-on`, is the job's `runs-on` value as JSON (default `'"ubuntu-latest"'`). To pin a runner group, add
`with:` and `runs-on: '{"group":"my-group","labels":["self-hosted"]}'` to the job.

</details>

### Add files and credits

Add this step to a job you already have. It needs no secret and no permission of its own: it uses the job's token to ask
GitHub what an account is. It judges files by their names, not by what is in them.

```yaml
      - uses: actions/checkout@<commit SHA> # <version tag>
        with: { fetch-depth: 0, persist-credentials: false }
      - uses: Vercroft/.github/check-files-and-credits@<commit SHA> # <version tag>
        with: { require-noreply: "true" } # "false" where outside work is taken
```

<details>
<summary>Public repositories, and files of your own</summary>

- In a public repository, add `types: [opened, synchronize, reopened, edited]` under `pull_request`, so that a changed
  title or description is checked again.
- A hidden file, a file directly under `.github` or a capital-named document that is not on the shared list goes in
  `.github/allowed-files.toml`: an `[[allow]]` with its exact `path` and a `reason`.

</details>

## More

- The rules behind this: [Engineering Practices](https://github.com/Vercroft/engineering-practices)
- Working on this repository: [CONTRIBUTING.md](CONTRIBUTING.md), then install the commit hook with `pre-commit install`

## Licence

MIT, see [LICENSE](LICENSE).
