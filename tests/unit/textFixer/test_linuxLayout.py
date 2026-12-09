# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Tests for the Linux XKB layout configuration and physical-key map."""

import subprocess
import unittest
from unittest.mock import patch

from ._loader import loadAddonModule

linuxLayout = loadAddonModule("linuxLayout.py")


class TestLinuxLayout(unittest.TestCase):
	def test_letter_virtual_keys_map_to_physical_evdev_positions(self):
		expected = {
			0x41: 30,  # A
			0x42: 48,  # B
			0x43: 46,  # C
			0x44: 32,  # D
			0x45: 18,  # E
			0x51: 16,  # Q
			0x57: 17,  # W
			0x5A: 44,  # Z
		}
		for virtualKey, evdevCode in expected.items():
			with self.subTest(virtualKey=virtualKey):
				self.assertEqual(linuxLayout._VK_TO_EVDEV[virtualKey], evdevCode)

	def test_digit_and_punctuation_positions_are_present(self):
		self.assertEqual(linuxLayout._VK_TO_EVDEV[0x30], 11)
		self.assertEqual(linuxLayout._VK_TO_EVDEV[0x31], 2)
		self.assertEqual(linuxLayout._VK_TO_EVDEV[0xBA], 39)
		self.assertEqual(linuxLayout._VK_TO_EVDEV[0xBF], 53)

	@patch.object(linuxLayout.subprocess, "run")
	def test_installed_layouts_are_parsed_from_setxkbmap(self, run):
		run.return_value.stdout = (
			"rules:      evdev\\n"
			"model:      pc105\\n"
			"layout:     us,ru\\n"
			"variant:    ,phonetic\\n"
			"options:    grp:alt_shift_toggle\\n"
		).replace("\\n", "\n")
		layouts = linuxLayout.get_installed_layouts()
		self.assertEqual([layout.hkl for layout in layouts], ["us:", "ru:phonetic"])
		self.assertEqual([layout.displayName for layout in layouts], ["English (US)", "Русский (phonetic)"])
		run.assert_called_once_with(
			["setxkbmap", "-query"],
			check=True,
			capture_output=True,
			text=True,
			timeout=2,
		)

	@patch.object(linuxLayout.subprocess, "run", side_effect=FileNotFoundError)
	@patch.dict("os.environ", {"XKB_DEFAULT_LAYOUT": "ru,us", "XKB_DEFAULT_VARIANT": ",", "XKB_DEFAULT_OPTIONS": ""})
	def test_environment_is_used_when_setxkbmap_is_unavailable(self, _run):
		self.assertEqual(linuxLayout._query_layout_names(), ("evdev", "pc105", "ru,us", ",", ""))


if __name__ == "__main__":
	unittest.main(verbosity=2)
