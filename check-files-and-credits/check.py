"""Check that a repository holds its project files and that a pull request credits people.

Everything is judged by what is allowed. On a pull request: the tracked files of its head, its
commits, title, description and branch name. On any other event: the tracked files of the
checked-out commit. On a pull request, a GitHub noreply address is looked up at GitHub with the
job's own token, to see what kind of account it is.

The output names a commit, "title", "description", "branch" or a path, and the rule. It never
repeats their text.
Exit codes: 0 everything passes, 1 something is refused, 2 the check could not be made.

The composite action beside this file runs it; README.md of this repository says how to add it.
"""

import http.client
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import IO, Final, override

# ------------------------------------------------------------------------------------------- files

CALLER_LIST: Final = ".github/allowed-files.toml"
# Names that pass in any folder: a name ending in "/" is a folder.
SHARED_NAMES: Final = frozenset(
    {
        ".gitattributes",
        ".github/",
        ".githooks/",
        ".gitignore",
        ".gitkeep",
        ".gitleaks.toml",
        ".gitleaksignore",
        ".husky/",
        ".node-version",
        ".npmrc",
        ".nvmrc",
        ".pre-commit-config.yaml",
        ".python-version",
        ".suppressions",
        "ARCHITECTURE.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "LICENSE.md",
        "LICENSE.txt",
        "PRIVACY.md",
        "README.md",
        "SECURITY.md",
    }
)
# What may lie directly under .github.
SHARED_UNDER_GITHUB: Final = frozenset(
    {
        "CODEOWNERS",
        "ISSUE_TEMPLATE/",
        "allowed-files.toml",
        "dependabot.yml",
        "requirements/",
        "scripts/",
        "workflows/",
    }
)
DOCUMENT_SUFFIXES: Final = frozenset({".md", ".markdown", ".mdx", ".txt"})

# ------------------------------------------------------------------------------ people and credits

DEPENDABOT_LOGIN: Final = "dependabot[bot]"
DEPENDABOT_EMAIL: Final = "49699333+dependabot[bot]@users.noreply.github.com"
DEPENDABOT_SIGN_OFF: Final = "dependabot[bot] <support@github.com>"
GITHUB_MERGE_EMAIL: Final = "noreply@github.com"
NOREPLY_DOMAIN: Final = "@users.noreply.github.com"
ROLE_NAMES: Final = frozenset({"noreply", "no-reply", "bot"})

# The keys git may read at the end of a commit message. The first set names a person.
PERSON_KEYS: Final = frozenset(
    {
        "acked-by",
        "cc",
        "co-authored-by",
        "reported-by",
        "reviewed-by",
        "signed-off-by",
        "suggested-by",
        "tested-by",
    }
)
OTHER_KEYS: Final = frozenset(
    {
        "build",
        "chore",
        "ci",
        "closes",
        "deps",
        "docs",
        "feat",
        "fix",
        "fixes",
        "refs",
        "rules",
        "standard",
        "test",
        "tests",
    }
)

# Asking GitHub what an account is.
GITHUB_API: Final = "https://api.github.com"
NUMBER: Final = re.compile(r"[0-9]+")
LOGIN: Final = re.compile(r"[a-z0-9-]+")
TIMEOUT: Final = 10.0  # seconds
RETRY_WAITS: Final = (1.0, 2.0)  # seconds, before the second and the third try
LONGEST_WAIT: Final = 10  # seconds; a longer Retry-After is not waited for

ADDRESS: Final = re.compile(r"[^<>\s@]+@[^<>\s@]+")
ANGLE_ADDRESS: Final = re.compile(r"<([^<>]*)>")
# A "...-by:" or "...-with:" line, also behind a quote, a comment sign or a list mark.
CREDIT_LINE: Final = re.compile(
    r"[\s>*#/;\"'`-]*[a-z][a-z0-9-]*-(?:by|with)[*_`]*\s*:(.*)", re.IGNORECASE
)
MADE_BY_LINE: Final = re.compile(
    r"[\W_]*(?:generated|made|created|written|built|assisted|powered)"
    r"(?:\s+[\w'-]+){0,2}?\s+(?:with|by|using)\s+\S",
    re.IGNORECASE,
)
PARAGRAPH_BREAK: Final = re.compile(r"\n[ \t]*\n")

# ------------------------------------------------------------------------ text, links and branches

DASHES: Final = re.compile("[" + chr(0x2013) + chr(0x2014) + "]")  # en dash, em dash
LINK_RULE_ID: Final = "url-host"
BRANCH_KINDS: Final = frozenset(
    {
        "batch",
        "bugfix",
        "build",
        "chore",
        "ci",
        "config",
        "content",
        "data",
        "dependabot",
        "deploy",
        "deps",
        "design",
        "docs",
        "enhancement",
        "feat",
        "feature",
        "fix",
        "harden",
        "licence",
        "migrations",
        "profile",
        "qa",
        "refactor",
        "release",
        "revert",
        "rules",
        "security",
        "site",
        "standard",
        "test",
        "tests",
    }
)

# ------------------------------------------------------------------------------ rules and messages

RULE_FILE: Final = "is not on the list of files"
RULE_STALE: Final = f"is listed in {CALLER_LIST} but matches no file"
RULE_AUTHOR: Final = "the author is not a person"
RULE_AUTHOR_ADDRESS: Final = "the author's address is not a GitHub noreply address"
RULE_COMMITTER: Final = "the committer is not a person"
RULE_COMMITTER_ADDRESS: Final = "the committer's address is not a GitHub noreply address"
RULE_KEY: Final = "ends with a key that is not on the list"
RULE_CREDIT: Final = "has a credit that names no person"
RULE_CREDIT_ADDRESS: Final = "credits an address that is not a GitHub noreply address"
RULE_DASH: Final = "contains an em dash or an en dash"
RULE_LINK: Final = "links to a host that .gitleaks.toml does not allow"
RULE_BRANCH: Final = "the name does not begin with an allowed kind and a slash"

MEND: Final[Mapping[str, str]] = {
    RULE_FILE: f"rename or remove the file, or add it to {CALLER_LIST}: an [[allow]] "
    'table with the exact "path" named above and a "reason"',
    RULE_STALE: f"remove that entry from {CALLER_LIST}",
    RULE_AUTHOR: "commit again under a person's own name and address",
    RULE_AUTHOR_ADDRESS: "commit again with your GitHub noreply address",
    RULE_COMMITTER: "commit again under a person's own name and address",
    RULE_KEY: "write the line as a sentence, or take it out",
    RULE_COMMITTER_ADDRESS: "commit again with your GitHub noreply address",
    RULE_CREDIT: 'name a person as "Name <address>", or take the line out',
    RULE_CREDIT_ADDRESS: "write the person's GitHub noreply address",
    RULE_DASH: "use a hyphen, a colon or a new sentence",
    RULE_LINK: "take the link out, or add its host to the url-host rule of .gitleaks.toml",
    RULE_BRANCH: "rename the branch to <kind>/<name>; kinds: " + ", ".join(sorted(BRANCH_KINDS)),
}
MEND_TEXT: Final = (
    "A changed title or description is read at the pull request's next event, not by a re-run: "
    "without the `edited` type in the workflow, close the pull request and reopen it."
)


class CannotCheckError(Exception):
    """Something the check needs is missing or unreadable."""


class NoAnswerError(CannotCheckError):
    """GitHub did not say what an account is. `after` is set when asking again may help."""

    def __init__(self, why: str, after: int | None = None) -> None:
        """Keep the reason, which holds no address, and the wait that GitHub asked for."""
        super().__init__(f"GitHub did not say what an account is: {why}")
        self.after = after


@dataclass(frozen=True, slots=True)
class Policy:
    """What the rules about people are told from outside."""

    noreply: bool
    is_bot: Callable[[str], bool]


@dataclass(frozen=True, slots=True)
class Commit:
    """One commit as the check sees it."""

    sha: str
    author: str
    committer: str
    trailers: str
    message: str


@dataclass(frozen=True, slots=True)
class LinkRule:
    """How links are found, and which hosts they may point to."""

    link: re.Pattern[str]
    allowed_hosts: tuple[re.Pattern[str], ...]

    def refuses(self, text: str) -> bool:
        """Whether a link in the text points to a host that is not allowed."""
        hosts = (match.group(1).lower().rstrip(".") for match in self.link.finditer(text))
        return any(not any(known.search(host) for known in self.allowed_hosts) for host in hosts)


@dataclass(frozen=True, slots=True)
class PullRequest:
    """What the event says about a pull request."""

    base: str
    head: str
    branch: str
    author: str
    title: str
    description: str


@dataclass(frozen=True, slots=True)
class Refusal:
    """One thing that is refused: where, and by which rule."""

    where: str
    rule: str


# ------------------------------------------------------------------------------------------- files


def is_capital_document(name: str) -> bool:
    """Whether a Markdown or text file has a name without a lower-case letter."""
    stem, dot, suffix = name.rpartition(".")
    if not stem or f"{dot}{suffix}".lower() not in DOCUMENT_SUFFIXES:
        return False
    return stem == stem.upper() and stem != stem.lower()


def unlisted_parts(path: str) -> Iterator[str]:
    """Each leading part of a path that needs to be on a list and is not on the shared one."""
    parts = path.split("/")
    for number, part in enumerate(parts):
        is_folder = number < len(parts) - 1
        name = f"{part}/" if is_folder else part
        if number == 1 and parts[0] == ".github":
            listed = name in SHARED_UNDER_GITHUB
        elif part.startswith(".") or (not is_folder and is_capital_document(part)):
            listed = name in SHARED_NAMES
        else:
            continue
        if not listed:
            yield "/".join(parts[: number + 1]) + ("/" if is_folder else "")


def caller_entries(text: str) -> frozenset[str]:
    """Read the paths of a repository's own list. Each needs a reason."""
    data = tomllib.loads(text)
    entries = data.get("allow", [])
    if set(data) - {"allow"} or not isinstance(entries, list):
        raise CannotCheckError(f"{CALLER_LIST} holds [[allow]] tables and nothing else")
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"path", "reason"}
            or not all(isinstance(value, str) and value.strip() for value in entry.values())
        ):
            raise CannotCheckError(f'each [[allow]] of {CALLER_LIST} has a "path" and a "reason"')
    return frozenset(entry["path"] for entry in entries)


def file_refusals(paths: list[str], own: frozenset[str]) -> list[Refusal]:
    """Refuse what is on neither list, and an own entry that matches no file."""
    unlisted = dict.fromkeys(part for path in paths for part in unlisted_parts(path))
    refused = [
        Refusal(f"path {printable(part)}", RULE_FILE) for part in unlisted if part not in own
    ]
    refused += [
        Refusal(f"path {printable(entry)}", RULE_STALE)
        for entry in sorted(own)
        if not any(
            path == entry or (entry.endswith("/") and path.startswith(entry)) for path in paths
        )
    ]
    return refused


def printable(path: str) -> str:
    """Put a path on one line, whatever characters it holds."""
    return path.encode("unicode_escape").decode("ascii")


# ------------------------------------------------------------------------------ people and credits


def is_person(value: str) -> bool:
    """Whether "Name <address>" or a bare address belongs to a person, told by the address."""
    if "[bot]" in value.lower():
        return False
    address = address_of(value)
    return bool(ADDRESS.fullmatch(address)) and address.split("@")[0].lower() not in ROLE_NAMES


def address_of(value: str) -> str:
    """Take the address out of "Name <address>", or take a bare value as it is."""
    angled = ANGLE_ADDRESS.search(value)
    return (angled.group(1) if angled else value).strip()


def credit_rules(value: str, author: str, policy: Policy) -> Iterator[str]:
    """Yield what is wrong with whom a credit names."""
    value = value.strip()
    address = address_of(value)
    if address.lower() == DEPENDABOT_EMAIL:
        return
    if author.lower() == DEPENDABOT_EMAIL and value == DEPENDABOT_SIGN_OFF:
        return
    if not is_person(value) or policy.is_bot(address):
        yield RULE_CREDIT
    elif policy.noreply and not address.lower().endswith(NOREPLY_DOMAIN):
        yield RULE_CREDIT_ADDRESS


def identity_rules(commit: Commit, policy: Policy) -> Iterator[str]:
    """Yield the rules that a commit's author and committer break."""
    author, committer = commit.author.lower(), commit.committer.lower()
    if author != DEPENDABOT_EMAIL:
        if not is_person(author) or policy.is_bot(author):
            yield RULE_AUTHOR
        elif policy.noreply and not author.endswith(NOREPLY_DOMAIN):
            yield RULE_AUTHOR_ADDRESS
    if committer not in (DEPENDABOT_EMAIL, GITHUB_MERGE_EMAIL):
        if not is_person(committer) or policy.is_bot(committer):
            yield RULE_COMMITTER
        elif policy.noreply and not committer.endswith(NOREPLY_DOMAIN):
            yield RULE_COMMITTER_ADDRESS


def trailer_rules(commit: Commit, policy: Policy) -> Iterator[str]:
    """Yield the rules broken by what git reads as trailers at the end of the message."""
    for line in commit.trailers.splitlines():
        key, colon, value = line.partition(":")
        if not colon:
            continue
        key = key.strip().lower()
        if key in PERSON_KEYS:
            yield from credit_rules(value, commit.author, policy)
        elif key not in OTHER_KEYS:
            yield RULE_KEY


def credit_line_rules(text: str, policy: Policy, author: str = "") -> Iterator[str]:
    """Yield the rules broken by credit lines anywhere in a text."""
    for paragraph in PARAGRAPH_BREAK.split(text.replace("\r\n", "\n")):
        others = []
        for line in paragraph.split("\n"):
            if credit := CREDIT_LINE.match(line):
                yield from credit_rules(credit.group(1), author, policy)
            elif line.strip():
                others.append(line)
        # "Made with ..." is a credit when it stands alone, not inside a paragraph of prose.
        if len(others) == 1 and MADE_BY_LINE.match(others[0]):
            yield from credit_rules(others[0], author, policy)


# ------------------------------------------------------------------------ text, links and branches


def link_rule(config: str) -> LinkRule | None:
    """Read the url-host rule of a .gitleaks.toml and every host it allows, if it has one."""
    rules = tomllib.loads(config).get("rules", [])
    rule = next((rule for rule in rules if rule.get("id") == LINK_RULE_ID), None)
    if rule is None:
        return None
    return LinkRule(
        link=re.compile(rule["regex"]),
        allowed_hosts=tuple(
            re.compile(regex)
            for allowlist in rule.get("allowlists", [])
            for regex in allowlist.get("regexes", [])
        ),
    )


def text_rules(text: str, links: LinkRule | None) -> Iterator[str]:
    """Yield the rules about dashes and links that a text breaks."""
    if DASHES.search(text):
        yield RULE_DASH
    if links and links.refuses(text):
        yield RULE_LINK


def branch_refusals(branch: str) -> list[Refusal]:
    """Refuse a branch that does not begin with an allowed kind."""
    kind, _, name = branch.partition("/")
    return [] if kind in BRANCH_KINDS and name else [Refusal("branch", RULE_BRANCH)]


# ----------------------------------------------------------------------------------- pull requests


def pull_request_refusals(
    pull: PullRequest, commits: list[Commit], links: LinkRule | None, policy: Policy
) -> list[Refusal]:
    """Judge the commits, title, description and branch. Dependabot writes its own text."""
    by_dependabot = pull.author == DEPENDABOT_LOGIN
    refused = branch_refusals(pull.branch)
    for commit in commits:
        rules = [*identity_rules(commit, policy), *trailer_rules(commit, policy)]
        if not (by_dependabot and commit.author.lower() == DEPENDABOT_EMAIL):
            rules += credit_line_rules(commit.message, policy, commit.author)
            rules += text_rules(commit.message, links)
        refused += [Refusal(f"commit {commit.sha[:12]}", rule) for rule in rules]
    if not by_dependabot:
        for where, text in (("title", pull.title), ("description", pull.description)):
            rules = [*credit_line_rules(text, policy), *text_rules(text, links)]
            refused += [Refusal(where, rule) for rule in rules]
    return list(dict.fromkeys(refused))


# ------------------------------------------------------------------------------------- accounts


def account_path(address: str) -> str | None:
    """Build the API path for a GitHub noreply address from checked parts, or nothing to ask."""
    address = address.lower()
    if address == DEPENDABOT_EMAIL or not address.endswith(NOREPLY_DOMAIN):
        return None
    local = address.removesuffix(NOREPLY_DOMAIN)
    number, plus, _ = local.partition("+")
    if plus and NUMBER.fullmatch(number):
        return f"/user/{number}"
    return f"/users/{local}" if LOGIN.fullmatch(local) else None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follow no redirect: the token goes to the one address it was meant for."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> None:
        """Leave the 3xx answer as it is, which counts as no answer."""


def ask_once(request: urllib.request.Request) -> str | None:
    """Ask for an account's type. None: there is no such account."""
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            return str(json.load(response)["type"])
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == HTTPStatus.NOT_FOUND:
            return None
        asked = error.headers.get("Retry-After", "")
        passing = error.code == HTTPStatus.TOO_MANY_REQUESTS or (
            error.code >= HTTPStatus.INTERNAL_SERVER_ERROR
        )
        after = int(asked) if asked.isdigit() else 0
        raise NoAnswerError(f"HTTP {error.code}", after if passing else None) from None
    except (OSError, http.client.HTTPException) as error:
        raise NoAnswerError(type(error).__name__, 0) from None


def account_type(url: str, token: str) -> str | None:
    """Ask, and after a passing fault ask again, a few times and with a short wait."""
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "check-files-and-credits"},
    )
    if token:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    for wait in RETRY_WAITS:
        try:
            return ask_once(request)
        except NoAnswerError as error:
            if error.after is None or error.after > LONGEST_WAIT:
                raise
            time.sleep(max(wait, error.after))
    return ask_once(request)


class Accounts:
    """What GitHub says about the accounts of noreply addresses, each asked once."""

    def __init__(self, api_url: str, token: str) -> None:
        """Take the API's address and the job's token."""
        self._api_url = api_url.rstrip("/")
        self._token = token
        self._bots: dict[str, bool] = {}

    def is_bot(self, address: str) -> bool:
        """Say whether the address is that of an account of type Bot."""
        path = account_path(address)
        if path is None:
            return False
        if path not in self._bots:
            self._bots[path] = account_type(self._api_url + path, self._token) == "Bot"
        return self._bots[path]


# ---------------------------------------------------------------------------------- git and events


def git(*arguments: str) -> str:
    """Run git in the caller's checkout and return what it prints."""
    done = subprocess.run(["git", *arguments], capture_output=True, check=False, timeout=60)
    if done.returncode != 0:
        raise CannotCheckError(
            f"git {arguments[0]} failed: is the repository checked out with fetch-depth: 0?"
        )
    return done.stdout.decode("utf-8", "replace")


def read_pull_request(event_path: str) -> PullRequest | None:
    """Read the pull request of the event, if it has one."""
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    pull = event.get("pull_request")
    if pull is None:
        return None
    return PullRequest(
        base=pull["base"]["sha"],
        head=pull["head"]["sha"],
        branch=pull["head"]["ref"],
        author=pull["user"]["login"],
        title=pull["title"],
        description=pull["body"] or "",
    )


def read_commits(base: str, head: str) -> list[Commit]:
    """Every commit of base..head. A shallow history would leave some out, so it is refused."""
    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise CannotCheckError("the checkout is shallow: set fetch-depth: 0")
    log = git(
        "log",
        "--no-show-signature",
        "--format=%H%x00%ae%x00%ce%x00%(trailers:only,unfold)%x00%B%x00",
        f"{base}..{head}",
        "--",
    )
    fields = log.split("\0")[:-1]
    return [
        Commit(sha.lstrip("\n"), author, committer, trailers, message)
        for sha, author, committer, trailers, message in zip(*[iter(fields)] * 5, strict=True)
    ]


def check(environment: Mapping[str, str]) -> list[Refusal]:
    """Everything that is refused for the event described by the environment."""
    pull = read_pull_request(environment["GITHUB_EVENT_PATH"])
    head = pull.head if pull else "HEAD"
    paths = git("ls-tree", "-r", "-z", "--full-tree", "--name-only", head).split("\0")[:-1]
    own: frozenset[str] = frozenset()
    if CALLER_LIST in paths:
        own = caller_entries(git("show", f"{head}:{CALLER_LIST}"))
    refused = file_refusals(paths, own)
    if pull is None:
        return refused
    links = None
    if ".gitleaks.toml" in paths:
        links = link_rule(git("show", f"{head}:.gitleaks.toml"))
    noreply = environment.get("REQUIRE_NOREPLY", "").strip().lower() != "false"
    accounts = Accounts(
        environment.get("GITHUB_API_URL", GITHUB_API), environment.get("GITHUB_TOKEN", "")
    )
    policy = Policy(noreply, accounts.is_bot)
    commits = read_commits(pull.base, pull.head)
    return refused + pull_request_refusals(pull, commits, links, policy)


def report(refused: list[Refusal]) -> str:
    """Word the refusals, with each rule's way to mend it once."""
    lines = [f"{refusal.where}: {refusal.rule}" for refusal in refused]
    lines.append("")
    rules = dict.fromkeys(refusal.rule for refusal in refused)
    lines += [f'For "{rule}": {MEND[rule]}.' for rule in rules]
    if any(refusal.where in ("title", "description") for refusal in refused):
        lines.append(MEND_TEXT)
    lines.append(f"{len(refused)} refused.")
    return "\n".join(lines)


def main() -> int:
    """Check the repository the process stands in."""
    try:
        refused = check(os.environ)
    except CannotCheckError as error:
        print(f"the check could not be made: {error}")
        return 2
    except (
        OSError,
        subprocess.TimeoutExpired,
        ValueError,
        KeyError,
        TypeError,
        re.error,
    ) as error:
        # Only the kind of error: its message may repeat text that was read.
        print(f"the check could not be made: {type(error).__name__}")
        return 2
    if refused:
        print(report(refused))
        return 1
    print("files and credits pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
