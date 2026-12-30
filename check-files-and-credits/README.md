# Check files and credits

A GitHub Action that keeps a repository to its project files. On a pull request it also checks that the commits, the
title and the description credit people and hold no em or en dash, and that the branch name begins with a kind, such
as `fix/`.

## Use it

Copy this as `.github/workflows/files-and-credits.yml` and fill in the two pins:

```yaml
name: Files and credits

on:
  pull_request:
    types: [opened, synchronize, reopened, edited]

permissions: {}

jobs:
  files-and-credits:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@<commit SHA> # <version tag>
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: Vercroft/.github/check-files-and-credits@<commit SHA> # <version tag>
```

A private repository may leave out the `types` line. A changed title or description is then read at the next push.

## Inputs

`require-noreply` (default `"true"`): every author, committer and credited person uses a GitHub noreply address. Set
`"false"` where outside work is taken.

It needs no secret and no extra permission. It asks GitHub what an account is with the job's own token.

## Allow a file of your own

Hidden files, what lies directly under `.github` and capital-named documents must be on a list. Add yours in
`.github/allowed-files.toml`. Each entry must match a file.

```toml
[[allow]]
path = "docs/DESIGN.md"
reason = "how the parts fit together"
[[allow]]
path = ".devcontainer/"
reason = "the shared development container"
```

## When it is red

The log names the place, the rule and how to mend it. Exit 1: something is refused. Exit 2: could not check; the log
says why; mend that and run it again. The full lists of names, branch kinds and commit-message keys are in
[check.py](check.py).

## What it does not see

- It judges files by their names, not by what is in them.
- An ordinary user account that a script uses passes as a person.
- A pull request can change the workflow and the lists, which are read from its own head. Review those changes.
- Outside a pull request, only the files are checked.

Licence: MIT, see [LICENSE](../LICENSE).
