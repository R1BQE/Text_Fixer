# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Platform-independent clipboard interface for Text Fixer."""

import sys

if sys.platform == "win32":
	from .windowsClipboard import (  # noqa: F401
		backupClipboard,
		getSequenceNumber,
		getText,
		restoreClipboard,
		setText,
		waitForClipboardChange,
	)
elif sys.platform.startswith("linux"):
	from .linuxClipboard import (  # noqa: F401
		backupClipboard,
		getSequenceNumber,
		getText,
		restoreClipboard,
		setText,
		waitForClipboardChange,
	)
else:
	raise RuntimeError(f"Text Fixer does not support this platform: {sys.platform}")
