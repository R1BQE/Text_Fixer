# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Platform-independent keyboard-layout interface for Text Fixer."""

import sys

if sys.platform == "win32":
	from .windowsLayout import (  # noqa: F401
		LayoutInfo,
		build_layout_char_table,
		get_active_layout_hkl,
		get_installed_layouts,
	)
elif sys.platform.startswith("linux"):
	from .linuxLayout import (  # noqa: F401
		LayoutInfo,
		build_layout_char_table,
		get_active_layout_hkl,
		get_installed_layouts,
	)
else:
	raise RuntimeError(f"Text Fixer does not support this platform: {sys.platform}")
