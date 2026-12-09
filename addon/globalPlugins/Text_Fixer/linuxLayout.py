# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Linux keyboard-layout backend using XKB (the same model Linda uses)."""

import os
import subprocess
from typing import NamedTuple

from xkbcommon import xkb

# Linux evdev key codes are eight below the corresponding XKB keycodes.
# Values here identify physical positions, not the characters printed on US keys.
_VK_TO_EVDEV = {
	**{0x30 + i: code for i, code in enumerate((11, 2, 3, 4, 5, 6, 7, 8, 9, 10))},
	**dict(zip(range(0x41, 0x5B), (
		16, 17, 18, 19, 20, 21, 22, 23, 24, 25,
		30, 31, 32, 33, 34, 35, 36, 37, 38,
		44, 45, 46, 47, 48, 49, 50,
	))),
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
				codepoint = xkb.keysym_to_utf32(syms[0])
				if codepoint and codepoint <= 0x10FFFF:
					char = chr(codepoint)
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
