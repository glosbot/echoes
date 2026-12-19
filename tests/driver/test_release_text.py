"""Text checks on files that tell a stranger what to do on their own machine.

These are regression tests for release blockers that were wording, not logic: an installer
that told people to delete a folder it does not own, and a fixed purchase label.
"""
import os
import re
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def read(*rel):
    with open(os.path.join(REPO, *rel), encoding="utf-8") as fh:
        return fh.read()


class InstallerNeverAsksForADeletionTests(unittest.TestCase):
    """`C:\\c` existing does not prove this project created it. The installer may refuse unsafe
    DESTINATIONS and may report a folder its own run created; it must never tell the user to
    delete an existing folder, and must never delete one itself."""

    FILES = (("pcb", "system", "setup", "install_tools.ps1"), ("pcb", "system", "setup", "SETUP.md"),
             ("pcb", "docs", "troubleshooting.md"))

    def test_no_instruction_to_delete_the_folder(self):
        for rel in self.FILES:
            for line in read(*rel).splitlines():
                if "C:\\c" not in line:
                    continue
                low = line.lower()
                self.assertNotRegex(low, r"delet\w* (it|the stray tree|`?c:\\c`?)( by hand| yourself)? (first|is safe)",
                                    "%s: %s" % (rel[-1], line))
                self.assertNotIn("delete it by hand", low, rel[-1])
                self.assertNotIn("is safe", low, rel[-1])

    def test_the_installer_does_not_stop_because_the_folder_exists(self):
        src = read(*self.FILES[0])
        self.assertNotRegex(src, r"if \(Test-Path 'C:\\c'\) \{ Fail")
        self.assertIn("$StrayExisted = Test-Path -LiteralPath $StrayRoot", src)
        # the "created by this run" failures are conditional on the folder having been absent at the start
        self.assertEqual(len(re.findall(r"-not \$StrayExisted -and \(Test-Path -LiteralPath \$StrayRoot\)", src)), 2)
        self.assertNotRegex(src, r"Remove-Item[^\n]*(StrayRoot|C:\\c)")

    def test_unsafe_destinations_are_still_refused(self):
        src = read(*self.FILES[0])
        self.assertIn("unsafe destination", src)                       # the repository itself under C:\c
        self.assertIn("is not an absolute path inside", src)           # every UV_* value


class NoFixedPurchaseTextTests(unittest.TestCase):
    def test_dashboard_battery_links_name_no_part_and_no_seller(self):
        src = read("pcb", "system", "runner", "dashboard_sections.py")
        for label in re.findall(r'<a href="%s">([^<]*)</a>', src):
            self.assertNotRegex(label, r"\d", label)                   # no part number baked into a label
            self.assertNotRegex(label.lower(), r"\bfrom\b", label)     # no "order X from <seller>"

    def test_no_owner_instruction_fragment_in_the_runner(self):
        for name in ("now_update.py", "review_report.py", "parts_explained.py"):
            src = read("pcb", "system", "runner", name)
            self.assertNotIn("the owner: \"", src, name)


class QuickStartsRunFromAFreshCloneTests(unittest.TestCase):
    """After a clone nothing named `echoes` is on PATH: first-run commands must call
    `cli/echoes.py` through Python."""

    BARE = re.compile(r"^\s*echoes\s")

    def command_lines(self, block):
        for line in block.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                yield line

    def test_readme_quick_start(self):
        src = read("README.md")
        section = src.split("## Quick start", 1)[1].split("\n## ", 1)[0]
        blocks = re.findall(r"```[a-z]*\n(.*?)```", section, re.S)
        self.assertGreaterEqual(len(blocks), 2)                        # Windows and macOS
        for block in blocks:
            lines = list(self.command_lines(block))
            self.assertTrue(lines)
            for line in lines:
                self.assertNotRegex(line, self.BARE, line)
                self.assertRegex(line, r"^python3? cli/echoes\.py ", line)
        self.assertIn("py -3.13", section)

    def test_site_quick_start(self):
        src = read("docs", "index.html")
        self.assertNotIn("cl" "aude:search", src)
        section = src.split('<section id="start">', 1)[1].split("</section>", 1)[0]
        blocks = [re.sub(r"<[^>]+>", "", b) for b in re.findall(r"<pre>(.*?)</pre>", section, re.S)]
        self.assertGreaterEqual(len(blocks), 2)
        for block in blocks:
            lines = list(self.command_lines(block))
            self.assertTrue(lines)
            for line in lines:
                self.assertRegex(line, r"^python3? cli/echoes\.py ", line)

    def test_setup_tables_name_no_bare_echoes_command(self):
        for rel in (("AGENTS.md",), (".agent", "01_operations", "01_onboard_machine.md")):
            for row in read(*rel).splitlines():
                cells = [c.strip() for c in row.split("|")]
                if len(cells) > 3 and re.fullmatch(r"\d+", cells[1]):
                    self.assertFalse(cells[2].startswith("`echoes "), "%s: %s" % (rel[-1], row))

    def test_bootstrap_points_to_a_command_that_exists_after_a_clone(self):
        # The hint names the interpreter the script resolved (the venv's python), never a bare
        # `python` that may be a different or missing interpreter on this machine.
        hints = {"bootstrap.ps1": 'Next: & ""$venvPy"" cli/echoes.py install',
                 "bootstrap.sh": 'Next: \\"$BIN/python\\" cli/echoes.py install'}
        for name, hint in hints.items():
            text = read("setup", name)
            self.assertIn(hint, text, name)
            self.assertNotIn("python cli/echoes.py", text, name)


class LicensingTests(unittest.TestCase):
    """Code AGPL-3.0-or-later, designs CERN-OHL-S-2.0, docs CC-BY-SA-4.0; the official texts are kept unchanged."""

    TEXTS = {  # file in LICENSES/: (first line, sha256 of the official text)
        "AGPL-3.0-or-later.txt": ("GNU AFFERO GENERAL PUBLIC LICENSE",
                                  "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"),
        "CERN-OHL-S-2.0.txt": ("CERN Open Hardware Licence Version 2 - Strongly Reciprocal",
                               "d6475a84171f0cf7ff52667dea714df268fc65cea42f0bf328b0b70d4cd0ebab"),
        "CC-BY-SA-4.0.txt": ("Attribution-ShareAlike 4.0 International",
                             "28a9529c7d0bb4dc51f4bf5c116a3d16ef247a052f7591466768ddf563fd1cf5"),
    }
    EXEMPT = {os.path.join("tests", "driver", "test_release_text.py")}  # holds the patterns themselves
    SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "out", ".tools", ".pytest_cache", "LICENSES"}
    BINARY = (".step", ".stp", ".jpg", ".jpeg", ".png", ".pdf")
    MIT_CLAIMS = [re.compile(r"\bMIT licen[cs]e\b", re.I), re.compile(r"released under (the )?MIT\b", re.I),
                  re.compile(r"licen[cs]e\s*=\s*(\{\s*text\s*=\s*)?\"MIT\""), re.compile(r"^MIT\.\s", re.M)]

    def sha(self, *rel):
        import hashlib
        with open(os.path.join(REPO, *rel), "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    def test_official_texts_are_present_and_unchanged(self):
        for name, (title, digest) in self.TEXTS.items():
            self.assertEqual(read("LICENSES", name).strip().splitlines()[0].strip(), title, name)
            self.assertEqual(self.sha("LICENSES", name), digest, name)

    def test_root_license_is_the_agpl(self):
        self.assertEqual(self.sha("LICENSE"), self.TEXTS["AGPL-3.0-or-later.txt"][1])

    def test_pyproject_and_licensing_page(self):
        self.assertRegex(read("pyproject.toml"), r'(?m)^license = \{ text = "AGPL-3.0-or-later" \}$')
        page = read("LICENSING.md")
        for spdx in ("AGPL-3.0-or-later", "CERN-OHL-S-2.0", "CC-BY-SA-4.0"):
            self.assertIn("LICENSES/%s.txt" % spdx, page)
        self.assertIn("these licences cover the Echoes sources, not your output", page)
        self.assertIn("Contributions are accepted under the same licence as the files they change", page)

    def test_no_file_claims_the_repository_is_mit(self):
        hits = []
        for top, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in self.SKIP_DIRS]
            for name in files:
                path = os.path.join(top, name)
                rel = os.path.relpath(path, REPO)
                if rel in self.EXEMPT or name.lower().endswith(self.BINARY):
                    continue
                with open(path, "rb") as fh:
                    data = fh.read()
                if b"\0" in data[:8192]:
                    continue
                text = data.decode("utf-8", "replace")
                hits += ["%s: %s" % (rel, rx.pattern) for rx in self.MIT_CLAIMS if rx.search(text)]
        self.assertEqual(hits, [])


class SitePagesMakeNoThirdPartyRequestTests(unittest.TestCase):
    """The pages under docs/ load their fonts, styles and scripts from docs/ itself, never from another host."""

    EXTERNAL = [
        re.compile(r"<link\b[^>]*\bhref\s*=\s*[\"']?\s*(?:https?:)?//", re.I),
        re.compile(r"<script\b[^>]*\bsrc\s*=\s*[\"']?\s*(?:https?:)?//", re.I),
        re.compile(r"@import\s+(?:url\()?\s*[\"']?\s*(?:https?:)?//", re.I),
        re.compile(r"url\(\s*[\"']?\s*(?:https?:)?//", re.I),
        re.compile(r"fonts\.(?:googleapis|gstatic)\.com|use\.typekit|fonts\.bunny\.net|cdn\.jsdelivr|unpkg\.com|cdnjs", re.I),
    ]

    def site_files(self):
        for top, dirs, files in os.walk(os.path.join(REPO, "docs")):
            for name in files:
                if name.lower().endswith((".html", ".css")):
                    yield os.path.join(top, name)

    def test_no_external_font_stylesheet_or_script(self):
        hits = []
        for path in self.site_files():
            text = read(os.path.relpath(path, REPO))
            hits += ["%s: %s" % (os.path.relpath(path, REPO), rx.pattern) for rx in self.EXTERNAL if rx.search(text)]
        self.assertEqual(hits, [])

    def test_every_font_url_resolves(self):
        base = os.path.join(REPO, "docs", "assets", "fonts")
        urls = re.findall(r"url\(\s*[\"']?([^\"')]+)[\"']?\s*\)", read("docs", "assets", "fonts", "fonts.css"))
        self.assertTrue(urls)
        for url in urls:
            path = os.path.join(base, url)
            self.assertTrue(os.path.isfile(path), url)
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(4), b"wOF2", url)

    def test_pages_link_the_shared_font_stylesheet(self):
        for rel, href in [(("docs", p + ".html"), "assets/fonts/fonts.css")
                          for p in ("index", "intro", "start", "why", "roadmap")] + \
                         [(("docs", "inventory", p + ".html"), "../assets/fonts/fonts.css") for p in ("index", "guide")]:
            self.assertRegex(read(*rel), r'<link rel="stylesheet" href="%s"' % re.escape(href), "/".join(rel))


if __name__ == "__main__":
    unittest.main()
