# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Linux clipboard backend using Linda's native clipboard API.

Linda owns the GTK/Wayland clipboard integration. Using api.copyToClip and
api.getClipData avoids depending on xclip, xsel, wl-clipboard, or a particular
display server. Linux clipboard managers expose text rather than Windows
clipboard format handles, so this backend preserves plain text only.
"""

import time
from typing import TypedDict

import api
from logHandler import log

_CHANGE_POLL_TIMEOUT = 1.5
_CHANGE_POLL_INTERVAL = 0.05


class ClipboardBackup(TypedDict):
	text: str | None


def getSequenceNumber() -> str | None:
	"""Return a text snapshot used to detect a clipboard change.

	Linda does not expose a cross-desktop clipboard sequence counter. Comparing
	the clipboard text is the portable fallback; the caller already tries to
	read the selection through TextInfo before using this path.
	"""
	try:
		return api.getClipData()
	except Exception:
		log.debug("Text Fixer: could not read Linux clipboard snapshot", exc_info=True)
		return None


def backupClipboard() -> ClipboardBackup:
	"""Back up the clipboard's plain-text content."""
	return {"text": getSequenceNumber()}


def restoreClipboard(backup: ClipboardBackup) -> bool:
	"""Restore the saved plain-text content.

	Linux clipboard APIs do not offer a portable way to restore an empty
	clipboard as a distinct state. In that case an empty text item is copied.
	"""
	text = backup.get("text")
	try:
		# An empty string is the closest portable equivalent to an empty clipboard.
		return bool(api.copyToClip(text if text is not None else ""))
	except Exception:
		log.exception("Text Fixer: could not restore Linux clipboard")
		return False


def getText() -> str | None:
	"""Read plain text from the clipboard."""
	try:
		text = api.getClipData()
	except Exception:
		log.exception("Text Fixer: could not read Linux clipboard")
		return None
	return text if isinstance(text, str) else None


def setText(text: str) -> bool:
	"""Replace clipboard content with plain text."""
	try:
		return bool(api.copyToClip(text))
	except Exception:
		log.exception("Text Fixer: could not write Linux clipboard")
		return False


def waitForClipboardChange(previousSequence: str | None, timeout: float = _CHANGE_POLL_TIMEOUT) -> bool:
	"""Wait until clipboard text differs from the saved snapshot."""
	deadline = time.monotonic() + timeout
	while time.monotonic() < deadline:
		current = getText()
		if current is not None and current != previousSequence:
			return True
		time.sleep(_CHANGE_POLL_INTERVAL)
	log.debug("Text Fixer: Linux clipboard text did not change within the polling window")
	return False
