# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Clipboard-based replacement for Linux applications without AT-SPI EditableText.

Chromium does not expose AT-SPI EditableText on Linux. This fallback uses the
GTK clipboard and Linda's own X11 key injection, without calling external
clipboard or keyboard utilities.
"""

import time

import api
import textInfos
import winUser
from logHandler import log

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

_KEYUP = 0x0002
_VK_CONTROL = 0x11
_VK_V = 0x56
_SHIFT_KEYS = (winUser.VK_LSHIFT, winUser.VK_RSHIFT)
_SHIFT_RELEASE_TIMEOUT = 1.5
_PASTE_SETTLE_DELAY = 0.45
_MAX_CLIPBOARD_BYTES = 32 * 1024 * 1024

# GTK/X11 selection protocol bookkeeping targets, not clipboard payloads.
_META_TARGETS = frozenset({"TARGETS", "MULTIPLE", "TIMESTAMP", "SAVE_TARGETS"})


def _waitForShiftRelease() -> bool:
	"""Wait until the add-on's physical Shift modifier is no longer held."""
	deadline = time.monotonic() + _SHIFT_RELEASE_TIMEOUT
	while time.monotonic() < deadline:
		if not any(winUser.getKeyState(vk) & 0x8000 for vk in _SHIFT_KEYS):
			return True
		time.sleep(0.01)
	log.warning("Text Fixer: Shift is still held; refusing clipboard paste")
	return False


def _snapshotClipboard(clipboard) -> dict[str, tuple[int, bytes]] | None:
	"""Read every advertised clipboard payload so rich clipboard data can be restored."""
	try:
		hasTargets, atoms = clipboard.wait_for_targets()
		if not hasTargets:
			return {}
		snapshot: dict[str, tuple[int, bytes]] = {}
		totalBytes = 0
		for atom in atoms:
			name = atom.name()
			if not name or name in _META_TARGETS:
				continue
			selectionData = clipboard.wait_for_contents(atom)
			if selectionData is None:
				log.warning("Text Fixer: could not preserve clipboard target %s", name)
				return None
			data = selectionData.get_data()
			if data is None:
				log.warning("Text Fixer: clipboard target %s returned no data", name)
				return None
			payload = bytes(data)
			totalBytes += len(payload)
			if totalBytes > _MAX_CLIPBOARD_BYTES:
				log.warning("Text Fixer: clipboard is too large to preserve safely")
				return None
			snapshot[name] = (selectionData.get_format(), payload)
		return snapshot
	except Exception:
		log.warning("Text Fixer: could not snapshot clipboard safely", exc_info=True)
		return None


def _restoreClipboard(clipboard, snapshot: dict[str, tuple[int, bytes]]) -> bool:
	"""Restore all saved clipboard targets, including HTML and other rich formats."""
	if not snapshot:
		clipboard.clear()
		return True

	names = list(snapshot)
	entries = [Gtk.TargetEntry.new(name, 0, index) for index, name in enumerate(names)]

	def provideData(_clipboard, selectionData, info, _userData):
		name = names[info]
		formatBits, payload = snapshot[name]
		target = Gdk.Atom.intern(name, False)
		selectionData.set(target, formatBits, payload)

	def clearData(_clipboard, _userData):
		return None

	try:
		if clipboard.set_with_data(entries, provideData, clearData, None):
			clipboard.set_can_store(None)
			return True
	except Exception:
		log.warning("Text Fixer: could not restore full clipboard contents", exc_info=True)

	# If restoring every rich format failed, make a final effort to restore plain text.
	for name in ("text/plain;charset=utf-8", "text/plain", "UTF8_STRING", "TEXT", "STRING"):
		item = snapshot.get(name)
		if item is None:
			continue
		try:
			clipboard.set_text(item[1].decode("utf-8"), -1)
			log.warning("Text Fixer: restored clipboard as plain text only")
			return True
		except Exception:
			log.warning("Text Fixer: could not restore plain-text clipboard", exc_info=True)
			return False
	return False


def _sameFocusAndSelection(expectedObj, expectedText: str) -> bool:
	"""Do not paste if focus or the selected text changed while preparing the clipboard."""
	currentObj = api.getFocusObject()
	if currentObj is None:
		return False
	if currentObj is not expectedObj:
		expectedNode = getattr(expectedObj, "node", None)
		currentNode = getattr(currentObj, "node", None)
		if expectedNode is None or currentNode != expectedNode:
			return False
	try:
		currentSelection = currentObj.makeTextInfo(textInfos.POSITION_SELECTION)
		return not currentSelection.isCollapsed and currentSelection.text == expectedText
	except Exception:
		log.debug("Text Fixer: could not verify selection before clipboard paste", exc_info=True)
		return False


def _sendCtrlV() -> bool:
	"""Send Ctrl+V through Linda's active Linux key source after Shift is released."""
	controlDown = False
	valueDown = False
	try:
		winUser.keybd_event(_VK_CONTROL, 0, 0, 0)
		controlDown = True
		winUser.keybd_event(_VK_V, 0, 0, 0)
		valueDown = True
		time.sleep(0.02)
		winUser.keybd_event(_VK_V, 0, _KEYUP, 0)
		valueDown = False
		winUser.keybd_event(_VK_CONTROL, 0, _KEYUP, 0)
		controlDown = False
		return True
	except Exception:
		log.exception("Text Fixer: could not send Ctrl+V through Linda's Linux key source")
		return False
	finally:
		if valueDown:
			try:
				winUser.keybd_event(_VK_V, 0, _KEYUP, 0)
			except Exception:
				log.debug("Text Fixer: could not release injected V key", exc_info=True)
		if controlDown:
			try:
				winUser.keybd_event(_VK_CONTROL, 0, _KEYUP, 0)
			except Exception:
				log.debug("Text Fixer: could not release injected Control key", exc_info=True)


def replaceSelection(selection, newText: str) -> bool:
	"""Replace a browser selection using a temporary clipboard and Ctrl+V.

	The original clipboard payloads are snapshotted and restored in a finally
	block. The operation aborts if the user still holds Shift, the clipboard
	cannot be preserved, or focus/selection changed before the paste.
	"""
	if selection is None or selection.isCollapsed or not newText:
		return False
	if not _waitForShiftRelease():
		return False

	obj = selection.obj
	selectedText = selection.text
	if not selectedText or not _sameFocusAndSelection(obj, selectedText):
		log.warning("Text Fixer: focus or selection changed before clipboard fallback")
		return False

	clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
	snapshot = _snapshotClipboard(clipboard)
	if snapshot is None:
		log.warning("Text Fixer: refusing clipboard fallback because clipboard could not be preserved")
		return False

	try:
		clipboard.set_text(newText, -1)
		if clipboard.wait_for_text() != newText:
			log.warning("Text Fixer: temporary clipboard text could not be verified")
			return False
		if not _sameFocusAndSelection(obj, selectedText):
			log.warning("Text Fixer: focus or selection changed before Ctrl+V")
			return False
		if not _sendCtrlV():
			return False
		time.sleep(_PASTE_SETTLE_DELAY)
		log.debug(f"Text Fixer: replaced selection through clipboard fallback ({len(newText)} chars)")
		return True
	except Exception:
		log.exception("Text Fixer: clipboard fallback failed")
		return False
	finally:
		if not _restoreClipboard(clipboard, snapshot):
			log.error("Text Fixer: could not fully restore the original clipboard")
