"""The laptop link task puts the repo's laptop config into a home directory.

agents/laptop/common holds files for both Local Hosts, agents/laptop/linux and
agents/laptop/macos the per-OS ones. Each file links to the same path under
HOME with a dot on its first segment: claude/settings.json becomes
~/.claude/settings.json. These checks run the task against a temporary HOME.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agents"))

from link_laptop_config import LinkError, link  # noqa: E402


class LinkLaptopConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.laptop = root / "laptop"
        self.home = root / "home"
        self.home.mkdir()
        self.write(self.laptop / "common" / "claude" / "statusline.sh", "echo status\n")
        self.write(self.laptop / "linux" / "claude" / "settings.json", '{"theme": "linux"}\n')
        self.write(self.laptop / "macos" / "claude" / "settings.json", '{"theme": "macos"}\n')

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_common_and_os_files_are_linked_under_dotted_paths(self):
        link(self.laptop, self.home, "linux")
        self.assertEqual(
            (self.home / ".claude" / "statusline.sh").resolve(),
            (self.laptop / "common" / "claude" / "statusline.sh").resolve(),
        )
        self.assertEqual((self.home / ".claude" / "settings.json").read_text(), '{"theme": "linux"}\n')

    def test_only_the_named_os_is_linked(self):
        link(self.laptop, self.home, "macos")
        self.assertEqual((self.home / ".claude" / "settings.json").read_text(), '{"theme": "macos"}\n')

    def test_a_second_run_changes_nothing(self):
        link(self.laptop, self.home, "linux")
        self.assertEqual(link(self.laptop, self.home, "linux"), [])
        self.assertEqual(sorted(p.name for p in (self.home / ".claude").iterdir()), ["settings.json", "statusline.sh"])

    def test_an_existing_file_is_backed_up_not_overwritten(self):
        self.write(self.home / ".claude" / "settings.json", '{"mine": true}\n')
        link(self.laptop, self.home, "linux")
        self.assertEqual((self.home / ".claude" / "settings.json.pre-ixian-forge").read_text(), '{"mine": true}\n')
        self.assertEqual((self.home / ".claude" / "settings.json").read_text(), '{"theme": "linux"}\n')

    def test_an_earlier_backup_is_never_overwritten(self):
        self.write(self.home / ".claude" / "settings.json.pre-ixian-forge", '{"first": true}\n')
        self.write(self.home / ".claude" / "settings.json", '{"second": true}\n')
        link(self.laptop, self.home, "linux")
        self.assertEqual((self.home / ".claude" / "settings.json.pre-ixian-forge").read_text(), '{"first": true}\n')
        self.assertEqual((self.home / ".claude" / "settings.json.pre-ixian-forge.1").read_text(), '{"second": true}\n')
        self.assertEqual((self.home / ".claude" / "settings.json").read_text(), '{"theme": "linux"}\n')

    def test_a_link_a_tool_replaced_with_a_file_is_relinked(self):
        # Claude Code can save settings.json by writing a new file over the link.
        link(self.laptop, self.home, "linux")
        target = self.home / ".claude" / "settings.json"
        target.unlink()
        target.write_text('{"theme": "dark"}\n')
        link(self.laptop, self.home, "linux")
        self.assertTrue(target.is_symlink())
        self.assertEqual((self.home / ".claude" / "settings.json.pre-ixian-forge").read_text(), '{"theme": "dark"}\n')

    def test_a_file_in_both_common_and_an_os_part_is_refused(self):
        self.write(self.laptop / "common" / "claude" / "settings.json", "{}\n")
        with self.assertRaises(LinkError):
            link(self.laptop, self.home, "linux")
        self.assertFalse((self.home / ".claude").exists())


if __name__ == "__main__":
    unittest.main()
