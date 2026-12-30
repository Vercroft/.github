"""Each rule of check-files-and-credits refuses what it should and lets through what it should.

The names are invented. Run: python3 -B -m unittest discover -s tests
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import override

SCRIPT = Path(__file__).resolve().parent.parent / "check-files-and-credits" / "check.py"
SPEC = importlib.util.spec_from_file_location("check", SCRIPT)
assert SPEC is not None
assert SPEC.loader is not None
check = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check  # its dataclasses look themselves up there
SPEC.loader.exec_module(check)

ANN = "Ann Lee <annlee@users.noreply.github.com>"
ANN_ADDRESS = "annlee@users.noreply.github.com"
NOBODY = "Example Helper"
# Put together here, so that no line of this file is itself a credit.
BY, WITH = "-" + "by", "-" + "with"
MADE = "Made " + "with " + NOBODY
EN_DASH = chr(0x2013)

LINKS = check.link_rule(
    r"""
    [[rules]]
    id = "url-host"
    regex = '''https?://([a-z0-9.-]+)'''
    [[rules.allowlists]]
    regexes = ['''^example\.com$''']
    """
)


def commit(message: str = "Add a page", trailers: str = "", **identity: str) -> object:
    """A commit by Ann Lee unless told otherwise."""
    who = {"author": ANN_ADDRESS, "committer": ANN_ADDRESS, **identity}
    return check.Commit("0123456789abcdef", who["author"], who["committer"], trailers, message)


def refusals(*commits: object, noreply: bool = True, **pull: str) -> list[tuple[str, str]]:
    """What a pull request with these commits and texts is refused for."""
    event = {
        "base": "b",
        "head": "h",
        "branch": "feat/page",
        "author": "annlee",
        "title": "Add a page",
        "description": "",
        **pull,
    }
    found = check.pull_request_refusals(
        check.PullRequest(**event), list(commits), LINKS, noreply_author=noreply
    )
    return [(refusal.where, refusal.rule) for refusal in found]


def commit_rules(*commits: object, noreply: bool = True) -> list[str]:
    return [rule for _, rule in refusals(*commits, noreply=noreply)]


class Files(unittest.TestCase):
    def refused(self, *paths: str, own: str = "") -> list[tuple[str, str]]:
        entries = check.caller_entries(own)
        return [(r.where, r.rule) for r in check.file_refusals(list(paths), entries)]

    def test_ordinary_and_shared_files_pass(self) -> None:
        self.assertEqual(
            self.refused(
                "README.md",
                "packages/a/CHANGELOG.md",
                ".gitignore",
                "a/.gitkeep",
                ".github/dependabot.yml",
                ".github/workflows/ci.yml",
                ".githooks/pre-commit",
                "docs/how-to.md",
                "docs/Notes.txt",
                "src/MAIN.py",
            ),
            [],
        )

    def test_an_unlisted_hidden_or_capital_name_is_refused(self) -> None:
        for path, named in (
            (".helper.json", ".helper.json"),
            ("a/.helper/notes.json", "a/.helper/"),
            (".github/helper.md", ".github/helper.md"),
            (".github/helper/a.yml", ".github/helper/"),
            (".github/workflows/.helper", ".github/workflows/.helper"),
            ("docs/HELPER.md", "docs/HELPER.md"),
            ("HELPER-2.TXT", "HELPER-2.TXT"),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.refused(path), [(f"path {named}", check.RULE_FILE)])

    def test_the_own_list_allows_one_exact_path(self) -> None:
        own = '[[allow]]\npath = ".helper/"\nreason = "needed by the build"\n'
        self.assertEqual(self.refused(".helper/a", ".helper/b", own=own), [])
        self.assertEqual(
            self.refused(".helper/a", "x/.helper/a", own=own),
            [("path x/.helper/", check.RULE_FILE)],
        )

    def test_an_entry_that_matches_no_file_is_refused(self) -> None:
        own = '[[allow]]\npath = ".helper/"\nreason = "needed by the build"\n'
        self.assertEqual(self.refused("a.py", own=own), [("path .helper/", check.RULE_STALE)])

    def test_an_entry_needs_a_reason_and_nothing_else_is_read(self) -> None:
        for own in (
            '[[allow]]\npath = ".a"\n',
            '[[allow]]\npath = ".a"\nreason = " "\n',
            '[[allow]]\npath = ".a"\nreason = "r"\nmore = "x"\n',
            "all = true\n",
        ):
            with self.subTest(own=own), self.assertRaises(check.CannotCheckError):
                check.caller_entries(own)

    def test_a_path_is_printed_on_one_line(self) -> None:
        self.assertEqual(self.refused(".a\n::x"), [("path .a\\n::x", check.RULE_FILE)])


class Identities(unittest.TestCase):
    def test_every_person_passes_with_either_noreply_address(self) -> None:
        numbered = "12+example@users.noreply.github.com"
        self.assertEqual(commit_rules(commit(author=numbered), commit(author=ANN_ADDRESS)), [])
        self.assertEqual(commit_rules(commit(trailers=f"Co-authored{BY}: {ANN}")), [])

    def test_what_is_no_person(self) -> None:
        for address in (
            "",
            "example",
            "noreply@example.com",
            "no-reply@example.com",
            "bot@example.com",
            "Agent@example.com",
            "assistant@example.com",
            "12+example[bot]@users.noreply.github.com",
        ):
            with self.subTest(address=address):
                self.assertEqual(commit_rules(commit(author=address)), [check.RULE_AUTHOR])
                self.assertEqual(commit_rules(commit(committer=address)), [check.RULE_COMMITTER])

    def test_the_author_address_is_noreply_unless_switched_off(self) -> None:
        private = commit(author="ann@example.com")
        self.assertEqual(commit_rules(private), [check.RULE_AUTHOR_ADDRESS])
        self.assertEqual(commit_rules(private, noreply=False), [])

    def test_the_two_exact_addresses(self) -> None:
        dependabot, merge = check.DEPENDABOT_EMAIL, check.GITHUB_MERGE_EMAIL
        self.assertEqual(commit_rules(commit(author=dependabot, committer=merge)), [])
        self.assertEqual(commit_rules(commit(committer=dependabot)), [])
        self.assertEqual(commit_rules(commit(author=merge)), [check.RULE_AUTHOR])


class Trailers(unittest.TestCase):
    def test_listed_keys_pass(self) -> None:
        trailers = f"Fixes: #12\nrefs: #3\ndocs: the page\nReviewed{BY}: {ANN}\nCc: {ANN}"
        self.assertEqual(commit_rules(commit(trailers=trailers)), [])

    def test_an_unknown_key_is_refused(self) -> None:
        self.assertEqual(commit_rules(commit(trailers="Shift: 4")), [check.RULE_KEY])

    def test_a_key_for_a_person_needs_one(self) -> None:
        for key in ("Cc", f"Signed-off{BY}", f"Acked{BY}"):
            with self.subTest(key=key):
                trailers = f"{key}: {NOBODY}"
                self.assertEqual(commit_rules(commit(trailers=trailers)), [check.RULE_CREDIT])


class CreditLines(unittest.TestCase):
    def test_a_credit_line_needs_a_person(self) -> None:
        for line in (
            f"Helped{BY}: {NOBODY}",
            f"> Built{WITH}: {NOBODY}",
            f"- **Co-authored{BY}**: {NOBODY} <noreply@example.com>",
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    refusals(description=f"Why.\n\n{line}"), [("description", check.RULE_CREDIT)]
                )
        self.assertEqual(refusals(description=f"Helped{BY}: {ANN}"), [])

    def test_a_made_with_line_that_stands_alone_needs_a_person(self) -> None:
        for text in (MADE, f"Why.\n\n{MADE}\nCo-authored{BY}: {ANN}", f"* {MADE}"):
            with self.subTest(text=text):
                self.assertEqual(refusals(title=text), [("title", check.RULE_CREDIT)])
        self.assertEqual(refusals(description=f"{MADE} <{ANN_ADDRESS}>"), [])
        self.assertEqual(refusals(description=f"The table is new.\n{MADE} in mind."), [])
        self.assertEqual(refusals(description="The page is made of parts."), [])

    def test_commit_messages_are_read_too(self) -> None:
        self.assertEqual(
            commit_rules(commit(message=f"Add a page\n\n{MADE}")), [check.RULE_CREDIT]
        )


class TextLinksAndBranch(unittest.TestCase):
    def test_dashes(self) -> None:
        for dash in (EN_DASH, chr(0x2014)):
            self.assertEqual(refusals(title=f"a {dash} b"), [("title", check.RULE_DASH)])
        self.assertEqual(commit_rules(commit(message=f"a {EN_DASH} b")), [check.RULE_DASH])

    def test_links_go_to_allowed_hosts(self) -> None:
        self.assertEqual(refusals(description="https://example.com/a."), [])
        self.assertEqual(
            refusals(description="https://elsewhere.invalid/a"), [("description", check.RULE_LINK)]
        )

    def test_without_the_url_host_rule_links_are_not_checked(self) -> None:
        self.assertIsNone(check.link_rule('title = "x"\n'))

    def test_the_branch_begins_with_a_kind(self) -> None:
        self.assertEqual(refusals(branch="dependabot/pip/a"), [])
        for branch in ("page", "annlee-patch-1", "feat/", "helper/page"):
            with self.subTest(branch=branch):
                self.assertEqual(refusals(branch=branch), [("branch", check.RULE_BRANCH)])


class Dependabot(unittest.TestCase):
    MESSAGE = f"Bump a {EN_DASH} https://elsewhere.invalid/notes"
    TRAILERS = f"Signed-off{BY}: {check.DEPENDABOT_SIGN_OFF}"

    def own(self) -> object:
        return commit(
            message=f"{self.MESSAGE}\n\n{self.TRAILERS}",
            trailers=self.TRAILERS,
            author=check.DEPENDABOT_EMAIL,
            committer=check.GITHUB_MERGE_EMAIL,
        )

    def test_its_own_text_is_not_judged_on_its_pull_request(self) -> None:
        found = refusals(self.own(), author=check.DEPENDABOT_LOGIN, description=self.MESSAGE)
        self.assertEqual(found, [])

    def test_elsewhere_its_text_is_judged_and_its_sign_off_passes(self) -> None:
        self.assertEqual(commit_rules(self.own()), [check.RULE_DASH, check.RULE_LINK])

    def test_identities_and_keys_are_still_judged_on_its_pull_request(self) -> None:
        theirs = commit(trailers="Shift: 4", author=check.DEPENDABOT_EMAIL, committer="bot@a.b")
        found = refusals(theirs, author=check.DEPENDABOT_LOGIN)
        self.assertEqual([r for _, r in found], [check.RULE_COMMITTER, check.RULE_KEY])

    def test_a_persons_commit_on_its_branch_is_judged_in_full(self) -> None:
        found = refusals(commit(message=self.MESSAGE), author=check.DEPENDABOT_LOGIN)
        self.assertEqual([r for _, r in found], [check.RULE_DASH, check.RULE_LINK])


class Repository(unittest.TestCase):
    """The script as the action runs it, in a repository made for this test."""

    @override
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.repository = self.folder / "repository"
        self.repository.mkdir()
        # The throwaway repository's guard: no GIT_* of the surrounding git, no personal
        # configuration, and nothing above the temporary folder is ever found.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env |= {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CEILING_DIRECTORIES": str(self.folder),
        }
        self.git("init", "--quiet", "--initial-branch=main")
        self.assertEqual(Path(self.git("rev-parse", "--show-toplevel")).resolve(), self.repository)

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments],
            cwd=self.repository,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()

    def commit(self, name: str, message: str, address: str = ANN_ADDRESS) -> str:
        self.assertEqual(Path(self.git("rev-parse", "--show-toplevel")).resolve(), self.repository)
        (self.repository / name).write_text("x\n")
        self.git("add", name)
        who = ["-c", "user.name=Ann Lee", "-c", f"user.email={address}"]
        self.git(*who, "commit", "--quiet", "-m", message)
        return self.git("rev-parse", "HEAD")

    def run_check(self, event: dict[str, object]) -> subprocess.CompletedProcess[str]:
        path = self.folder / "event.json"
        path.write_text(json.dumps(event))
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT)],
            cwd=self.repository,
            env={**self.env, "GITHUB_EVENT_PATH": str(path)},
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def event(self, base: str, head: str) -> dict[str, object]:
        return {
            "pull_request": {
                "base": {"sha": base},
                "head": {"sha": head, "ref": "feat/page"},
                "user": {"login": "annlee"},
                "title": "Add a page",
                "body": None,
            }
        }

    def test_a_pull_request_is_read_from_git_and_the_event(self) -> None:
        base = self.commit("a", "Start")
        head = self.commit("b", "Add b\n\nShift: 4", "ann@example.com")
        done = self.run_check(self.event(base, head))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"commit {head[:12]}: {check.RULE_AUTHOR_ADDRESS}", done.stdout)
        self.assertIn(f"commit {head[:12]}: {check.RULE_KEY}", done.stdout)
        self.assertNotIn("Shift", done.stdout)
        self.assertNotIn("ann@example.com", done.stdout)

    def test_another_event_checks_the_files_only(self) -> None:
        self.commit("a", f"a {EN_DASH} b")
        self.assertEqual(self.run_check({}).returncode, 0)
        self.commit(".helper", "Add a file")
        done = self.run_check({})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("path .helper:", done.stdout)

    def test_a_shallow_checkout_fails(self) -> None:
        base = self.commit("a", "Start")
        head = self.commit("b", "Add b")
        # What a depth of one leaves behind: git's own mark of a cut history.
        (self.repository / ".git" / "shallow").write_text(f"{head}\n")
        done = self.run_check(self.event(base, head))
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
