# -*- coding: utf-8 -*-
# Copyright (C) 2026 R1BQE
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

"""Clipboard-based replacement for Linux applications without AT-SPI EditableText.

Chromium does not expose AT-SPI EditableText on Linux. This fallback uses the
GTK clipboard and Linda's own X11 key injection, without calling external
clipboard or keyboard utilities.

GTK 3's set_with_data() API is not exposed through GObject introspection, so
PyGObject cannot use it to recreate arbitrary clipboard targets. We preserve
and restore the clipboard's UTF-8 text representation instead.
"""

import time

import api
import core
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
_CLIPBOARD_RESTORE_DELAY = 1500
_MAX_CLIPBOARD_BYTES = 32 * 1024 * 1024
_TEXT_SNAPSHOT_KEY = "__text_fixer_utf8_text__"
_pendingRestoreGeneration = 0

# GTK/X11 selection protocol bookkeeping targets, not clipboard payloads.
_META_TARGETS = frozenset({"TARGETS", "MULTIPLE", "TIMESTAMP", "SAVE_TARGETS"})
_TEXT_TARGETS = frozenset(
	{
		"text/plain;charset=utf-8",
		"text/plain",
		"UTF8_STRING",
		"TEXT",
		"STRING",
		"COMPOUND_TEXT",
	},
)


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
	"""Read clipboard targets and save GTK's best UTF-8 text representation."""
	try:
		snapshot: dict[str, tuple[int, bytes]] = {}
		totalBytes = 0

		# wait_for_text() performs GTK's target conversion, so this also handles
		# text stored as STRING, COMPOUND_TEXT, or another supported text target.
		plainText = clipboard.wait_for_text()
		if plainText is not None:
			payload = plainText.encode("utf-8")
			totalBytes += len(payload)
			if totalBytes > _MAX_CLIPBOARD_BYTES:
				log.warning("Text Fixer: clipboard is too large to preserve safely")
				return None
			snapshot[_TEXT_SNAPSHOT_KEY] = (8, payload)

		hasTargets, atoms = clipboard.wait_for_targets()
		if not hasTargets:
			return snapshot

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
	"""Restore the original text using GTK's introspectable clipboard API.

	Gtk.Clipboard.set_with_data() exists in GTK 3's C API but is deliberately
	not exposed to language bindings. set_text() is the supported PyGObject
	route; it restores text but cannot recreate additional rich formats.
	"""
	if not snapshot:
		clipboard.clear()
		return True

	textItem = snapshot.get(_TEXT_SNAPSHOT_KEY)
	if textItem is None:
		for name in ("text/plain;charset=utf-8", "text/plain", "UTF8_STRING"):
			textItem = snapshot.get(name)
			if textItem is not None:
				break

	if textItem is None:
		log.warning("Text Fixer: original clipboard had no restorable text format")
		return False

	try:
		originalText = textItem[1].decode("utf-8")
		clipboard.set_text(originalText, -1)
		if clipboard.wait_for_text() != originalText:
			log.warning("Text Fixer: restored clipboard text could not be verified")
			return False
		clipboard.set_can_store(None)
		clipboard.store()
		if any(name not in _TEXT_TARGETS and name != _TEXT_SNAPSHOT_KEY for name in snapshot):
			log.warning(
				"Text Fixer: restored clipboard text; additional rich formats cannot be "
				"recreated through PyGObject",
			)
		return True
	except Exception:
		log.warning("Text Fixer: could not restore clipboard text", exc_info=True)
		return False



def _restoreClipboardAfterPaste(
	clipboard,
	snapshot: dict[str, tuple[int, bytes]],
	replacementText: str,
	generation: int,
) -> None:
	"""Restore the previous clipboard after the target app has had time to read it."""
	if generation != _pendingRestoreGeneration:
		return
	try:
		currentText = clipboard.wait_for_text()
		if currentText != replacementText:
			log.debug(
				"Text Fixer: clipboard changed after paste; skipping delayed restoration",
			)
			return
		if not _restoreClipboard(clipboard, snapshot):
			log.error("Text Fixer: could not fully restore the original clipboard")
		else:
			log.debug("Text Fixer: original clipboard text restored after paste")
	except Exception:
		log.exception("Text Fixer: delayed clipboard restoration failed")


def _objectSummary(obj) -> str:
	"""Return non-sensitive details identifying an NVDA object for diagnostics."""
	if obj is None:
		return "None"
	parts = [type(obj).__name__]
	for attr in ("name", "role", "windowClassName", "windowHandle", "windowControlID"):
		try:
			value = getattr(obj, attr, None)
			if value is not None:
				parts.append(f"{attr}={value!s}")
		except Exception:
			pass
	try:
		appModule = getattr(obj, "appModule", None)
		if appModule is not None:
			parts.append(f"app={getattr(appModule, 'appName', None)!s}")
			parts.append(f"pid={getattr(appModule, 'processID', None)!s}")
	except Exception:
		pass
	try:
		node = getattr(obj, "node", None)
		if node is not None:
			parts.append(f"node={node!r}")
	except Exception:
		pass
	return ", ".join(parts)


def _logFocusState(stage: str, expectedObj=None) -> None:
	"""Log focus and foreground identity without logging user text."""
	try:
		focus = api.getFocusObject()
	except Exception:
		focus = None
	try:
		foreground = api.getForegroundObject()
	except Exception:
		foreground = None
	log.warning(
		"Text Fixer DIAG %s: focus=[%s]; expectedSame=%s; foreground=[%s]",
		stage,
		_objectSummary(focus),
		focus is expectedObj,
		_objectSummary(foreground),
	)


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
		log.debug(
			"Text Fixer: could not verify selection before clipboard paste",
			exc_info=True,
		)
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

	The original clipboard text is snapshotted and restored in a finally block.
	The operation aborts if the user still holds Shift, the clipboard cannot be
	preserved, or focus/selection changed before the paste.
	"""
	if selection is None or selection.isCollapsed or not newText:
		return False
	if not _waitForShiftRelease():
		return False

	obj = selection.obj
	selectedText = selection.text
	_logFocusState("fallback entered", obj)
	log.warning(
		"Text Fixer DIAG selection object=[%s]; selectedLength=%d",
		_objectSummary(obj),
		len(selectedText or ""),
	)
	if not selectedText or not _sameFocusAndSelection(obj, selectedText):
		log.warning("Text Fixer: focus or selection changed before clipboard fallback")
		return False

	clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
	snapshot = _snapshotClipboard(clipboard)
	if snapshot is None:
		log.warning(
			"Text Fixer: refusing clipboard fallback because clipboard could not be preserved",
		)
		return False
	if _TEXT_SNAPSHOT_KEY not in snapshot and not any(name in _TEXT_TARGETS for name in snapshot):
		log.warning(
			"Text Fixer: refusing clipboard fallback because original clipboard has no restorable text",
		)
		return False

	pasteSent = False
	global _pendingRestoreGeneration
	_pendingRestoreGeneration += 1
	restoreGeneration = _pendingRestoreGeneration
	try:
		clipboard.set_text(newText, -1)
		log.warning("Text Fixer DIAG temporary clipboard text set; length=%d", len(newText))
		if clipboard.wait_for_text() != newText:
			log.warning("Text Fixer: temporary clipboard text could not be verified")
			return False
		if not _sameFocusAndSelection(obj, selectedText):
			log.warning("Text Fixer: focus or selection changed before Ctrl+V")
			_logFocusState("focus/selection check failed", obj)
			return False
		_logFocusState("immediately before Ctrl+V", obj)
		if not _sendCtrlV():
			log.error("Text Fixer DIAG Ctrl+V injection returned failure")
			return False
		pasteSent = True
		log.warning("Text Fixer DIAG Ctrl+V injection returned success")
		time.sleep(_PASTE_SETTLE_DELAY)
		_logFocusState("after paste settle delay", obj)
		try:
			postSelection = obj.makeTextInfo(textInfos.POSITION_SELECTION)
			log.warning(
				"Text Fixer DIAG post-paste selection: collapsed=%s; selectedLength=%d",
				postSelection.isCollapsed,
				len(postSelection.text or ""),
			)
		except Exception:
			log.warning("Text Fixer DIAG could not read post-paste selection", exc_info=True)
		try:
			allText = obj.makeTextInfo(textInfos.POSITION_ALL).text
			log.warning(
				"Text Fixer DIAG focused object's accessible text length after paste=%d",
				len(allText or ""),
			)
		except Exception:
			log.warning(
				"Text Fixer DIAG could not read focused object's full text after paste",
				exc_info=True,
			)
		log.debug(
			"Text Fixer: Ctrl+V sent through clipboard fallback; insertion not yet verified (%d chars)",
			len(newText),
		)
		return True
	except Exception:
		log.exception("Text Fixer: clipboard fallback failed")
		return False
	finally:
		if pasteSent:
			try:
				core.callLater(
					_CLIPBOARD_RESTORE_DELAY,
					_restoreClipboardAfterPaste,
					clipboard,
					snapshot,
					newText,
					restoreGeneration,
				)
				log.debug(
					"Text Fixer: scheduled original clipboard restoration in %d ms",
					_CLIPBOARD_RESTORE_DELAY,
				)
			except Exception:
				log.exception(
					"Text Fixer: could not schedule clipboard restoration; "
					"leaving replacement text in clipboard",
				)
		elif not _restoreClipboard(clipboard, snapshot):
			log.error("Text Fixer: could not fully restore the original clipboard")
