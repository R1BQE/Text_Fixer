# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Replace selected text through Linda's AT-SPI EditableText interface.

Chromium on Linux does not expose AT-SPI EditableText. For that specific
limitation, a guarded clipboard-and-keyboard fallback is used instead.
"""

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402

from linuxPlatform.atspi import client as atspiClient  # noqa: E402
from logHandler import log  # noqa: E402


def replaceSelection(selection, newText: str) -> bool:
	"""Replace the selected range on an accessible that supports EditableText.

	The replacement is inserted at the selection's end first. The original
	range is then deleted, so a failed insertion never destroys the user's
	selected text. If deletion fails, the inserted text is rolled back.
	"""
	if selection is None or selection.isCollapsed or not newText:
		return False
	obj = selection.obj
	node = getattr(obj, "node", None)
	if node is None:
		log.debug("Text Fixer: focused object has no AT-SPI node")
		return False
	try:
		client = atspiClient.client
		if "EditableText" not in client.interfaces(node):
			log.info(
				"Text Fixer: focused object does not support AT-SPI EditableText; trying clipboard fallback",
			)
			from . import linuxClipboardPaste

			return linuxClipboardPaste.replaceSelection(selection, newText)
		start = selection._startOffset
		end = selection._endOffset
		if start >= end:
			return False

		insertedLength = client.textLength(node, newText)
		if not client.insertText(node, end, newText):
			log.warning("Text Fixer: AT-SPI could not insert replacement text")
			return False
		if not client.deleteText(node, start, end):
			log.warning("Text Fixer: could not delete original selection; rolling back insertion")
			if not client.deleteText(node, end, end + insertedLength):
				log.error("Text Fixer: could not roll back inserted replacement text")
			return False

		try:
			atspiClient.call(node, Atspi.Text.set_caret_offset, start + insertedLength)
		except Exception:
			# The text is already replaced; caret positioning is best-effort.
			log.debug("Text Fixer: could not position caret after replacement", exc_info=True)
		log.debug(f"Text Fixer: replaced selection through AT-SPI ({len(newText)} chars)")
		return True
	except Exception:
		log.exception("Text Fixer: AT-SPI EditableText operation failed")
		return False
