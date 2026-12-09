# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Linux keyboard-layout backend using XKB (the same model Linda uses)."""

import os
import subprocess
from typing import NamedTuple


# Linux evdev key codes are eight below the corresponding XKB keycodes.
# Values here identify physical positions, not the characters printed on US keys.
_VK_TO_EVDEV = {
	**{0x30 + i: code for i, code in enumerate((11, 2, 3, 4, 5, 6, 7, 8, 9, 10))},
	0x41: 30,  # A
	0x42: 48,  # B
	0x43: 46,  # C
	0x44: 32,  # D
	0x45: 18,  # E
	0x46: 33,  # F
	0x47: 34,  # G
	0x48: 35,  # H
	0x49: 23,  # I
	0x4A: 36,  # J
	0x4B: 37,  # K
	0x4C: 38,  # L
	0x4D: 50,  # M
	0x4E: 49,  # N
	0x4F: 24,  # O
	0x50: 25,  # P
	0x51: 16,  # Q
	0x52: 19,  # R
	0x53: 31,  # S
	0x54: 20,  # T
	0x55: 22,  # U
	0x56: 47,  # V
	0x57: 17,  # W
	0x58: 45,  # X
	0x59: 21,  # Y
	0x5A: 44,  # Z
	0xBA: 39,  # OEM_1: semicolon
	0xBB: 13,  # OEM_PLUS: equals
	0xBC: 51,  # OEM_COMMA
	0xBD: 12,  # OEM_MINUS
	0xBE: 52,  # OEM_PERIOD
	0xBF: 53,  # OEM_2: slash
	0xC0: 41,  # OEM_3: grave
	0xDB: 26,  # OEM_4: left bracket
	0xDC: 43,  # OEM_5: backslash
	0xDD: 27,  # OEM_6: right bracket
	0xDE: 40,  # OEM_7: apostrophe
	0xE2: 86,  # OEM_102: extra ISO key
}


class LayoutInfo(NamedTuple):
	"""An installed XKB layout and its display name."""

	hkl: str
	displayName: str


def _query_layout_names() -> tuple[str, str, str, str, str]:
	"""Read the current XKB layout configuration from setxkbmap."""
	try:
		result = subprocess.run(
			["setxkbmap", "-query"],
			check=True,
			capture_output=True,
			text=True,
			timeout=2,
		)
	except (OSError, subprocess.SubprocessError):
		layout = os.environ.get("XKB_DEFAULT_LAYOUT", "us")
		variant = os.environ.get("XKB_DEFAULT_VARIANT", "")
		return ("evdev", "pc105", layout, variant, os.environ.get("XKB_DEFAULT_OPTIONS", ""))

	values = {}
	for line in result.stdout.splitlines():
		if ":" in line:
			key, value = line.split(":", 1)
			values[key.strip()] = value.strip()
	return (
		"evdev",
		values.get("model", "pc105") or "pc105",
		values.get("layout", "us") or "us",
		values.get("variant", ""),
		values.get("options", ""),
	)


def _layout_label(layout: str, variant: str) -> str:
	"""Return a readable name for a layout code."""
	known = {
		"us": "English (US)",
		"gb": "English (UK)",
		"ru": "Русский",
		"de": "Deutsch",
		"fr": "Français",
		"es": "Español",
		"it": "Italiano",
		"uk": "Українська",
		"pl": "Polski",
		"by": "Беларуская",
	}
	name = known.get(layout, layout.upper())
	return f"{name} ({variant})" if variant else name


def get_installed_layouts() -> list[LayoutInfo]:
	"""Return layouts configured in the current XKB keymap."""
	_names = _query_layout_names()
	layouts = _names[2].split(",")
	variants = _names[3].split(",") if _names[3] else []
	result = []
	seen: dict[str, int] = {}
	for index, layout in enumerate(layouts):
		variant = variants[index] if index < len(variants) else ""
		label = _layout_label(layout, variant)
		seen[label] = seen.get(label, 0) + 1
		if seen[label] > 1:
			label = f"{label} ({seen[label]})"
		result.append(LayoutInfo(hkl=f"{layout}:{variant}", displayName=label))
	return result


def build_layout_char_table(hkl: str) -> dict[int, tuple[str, str]]:
	"""Build the physical-key to character table for one XKB layout."""
	from xkbcommon import xkb

	layout, _, variant = hkl.partition(":")
	names = list(_query_layout_names())
	names[2] = layout
	names[3] = variant
	try:
		keymap = xkb.Context().keymap_new_from_names(
			rules=names[0],
			model=names[1],
			layout=names[2],
			variant=names[3],
			options=names[4],
		)
	except (xkb.XKBError, TypeError) as error:
		raise RuntimeError(f"Cannot compile XKB layout {layout!r}: {error}") from error

	table: dict[int, tuple[str, str]] = {}
	for vk, evdev_code in _VK_TO_EVDEV.items():
		keycode = evdev_code + 8
		chars = []
		for level in (0, 1):
			try:
				syms = keymap.key_get_syms_by_level(keycode, 0, level)
			except (xkb.XKBError, IndexError):
				syms = ()
			char = ""
			if len(syms) == 1:
				# python-xkbcommon exposes keysym_to_string(), not the
				# C library's keysym_to_utf32() helper.
				char = xkb.keysym_to_string(syms[0]) or ""
			chars.append(char)
		if chars[0] or chars[1]:
			table[vk] = (chars[0], chars[1])
	return table


def get_active_layout_hkl() -> str:
	"""Return the best available active layout hint.

	setxkbmap reports the configured groups but not the currently selected
	group. Text Fixer's character scoring identifies the source for ordinary
	letter text; the first configured group is the deterministic fallback
	for punctuation-only text.
	"""
	layouts = get_installed_layouts()
	return layouts[0].hkl if layouts else "us:"
