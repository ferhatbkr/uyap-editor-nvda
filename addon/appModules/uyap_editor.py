# -*- coding: utf-8 -*-
# Copyright (C) 2026 Av. Ferhat Bakıroğlu <audivisplayer@gmail.com>
# This file is covered by the GNU General Public License version 2 or later.
# See the file LICENSE for more details.
"""UYAP Doküman Editörü için NVDA Uygulama Modülü."""

from collections import deque
import ctypes
import ctypes.wintypes
import os
import re
import time
import xml.etree.ElementTree as ET

import api
import appModuleHandler
import braille
import config
import controlTypes
import core
import keyboardHandler
import logHandler
import mouseHandler
import review
import speech
import textInfos
import textInfos.offsets
import ui
import winUser
from NVDAObjects import NVDAObject
from NVDAObjects.JAB import JABTextInfo
from scriptHandler import getLastScriptRepeatCount, script

_SCRIPT_CATEGORY = "UYAP Doküman Editörü"

_CONF_SECTION = "uyapEditor"
_CONF_DEFAULTS = {
	"enableParagraphNavigation": True,
	"enableParagraphSelection": True,
	"useWordAlignmentShortcuts": True,
	"useMetricMeasurements": True,
	"promptClassicViewOnRibbon": True,
}

_SKIP_STATUS_ROLES = frozenset(
	{
		controlTypes.Role.MENUBAR,
		controlTypes.Role.MENU,
		controlTypes.Role.TOOLBAR,
		controlTypes.Role.SCROLLPANE,
		controlTypes.Role.EDITABLETEXT,
		controlTypes.Role.LIST,
		controlTypes.Role.COMBOBOX,
		controlTypes.Role.SCROLLBAR,
	}
)

_SKIP_TEXT_ROLES = frozenset(
	{
		controlTypes.Role.SEPARATOR,
		controlTypes.Role.ICON,
		controlTypes.Role.SLIDER,
		controlTypes.Role.SCROLLBAR,
		controlTypes.Role.BUTTON,
	}
)

_STATUS_KEYWORDS = ("Sayfa", "Paragraf", "Karakter")

_PAPER_SIZES_CM = {
	"a4": (21.0, 29.7),
	"a3": (29.7, 42.0),
	"a5": (14.8, 21.0),
	"b5": (17.6, 25.0),
	"letter": (21.59, 27.94),
	"mektup": (21.59, 27.94),
	"legal": (21.59, 35.56),
}

try:
	from controlTypes.formatFields import TextAlign

	_JAB_ALIGN_TO_NVDA = {
		0: TextAlign.LEFT,
		1: TextAlign.CENTER,
		2: TextAlign.RIGHT,
		3: TextAlign.JUSTIFY,
	}
except Exception:
	_JAB_ALIGN_TO_NVDA = {}

_JAB_ALIGN_TO_TR = {
	0: "sola hizalı",
	1: "ortalı",
	2: "sağa hizalı",
	3: "iki yana yaslı",
}

_PAGE_GAP_RATIO = 24.0 / 1350.0
_MIN_VALID_Y = -1000000
_PAGE_COUNT_RE = re.compile(r"Sayfa\s*:\s*(\d+)\s*/\s*(\d+)", re.IGNORECASE)


def _get_setting(key, default=True):
	"""uyapEditor yapılandırma anahtarının bool değerini güvenli biçimde okur."""
	try:
		if _CONF_SECTION not in config.conf.spec:
			config.conf.spec[_CONF_SECTION] = {
				k: f"boolean(default={bool(v)})" for k, v in _CONF_DEFAULTS.items()
			}
		else:
			spec_sec = config.conf.spec[_CONF_SECTION]
			for k, v in _CONF_DEFAULTS.items():
				if k not in spec_sec:
					spec_sec[k] = f"boolean(default={bool(v)})"
		return bool(config.conf[_CONF_SECTION][key])
	except Exception:
		return _CONF_DEFAULTS.get(key, default)


def _format_cm_tr(value):
	"""Santimetre değerini Türkçe biçimde (örn. 1,5 veya 1,25) döndürür."""
	rounded = round(float(value), 2)
	if rounded == 0.0:
		rounded = 0.0
	text = f"{rounded:.2f}".rstrip("0").rstrip(".")
	return text.replace(".", ",")


def _pt_to_cm(points):
	"""PostScript punto değerini santimetreye çevirir."""
	return float(points) * 2.54 / 72.0


def _classify_case_mode(text):
	"""Metnin harf biçimi durumunu (büyük/küçük/baş harfler büyük/karma) belirler."""
	all_letters = [ch for ch in (text or "") if ch.isalpha()]
	if not all_letters:
		return None
	if all(ch.isupper() for ch in all_letters):
		return "büyük harf"
	if all(ch.islower() for ch in all_letters):
		return "küçük harf"

	words = (text or "").split()
	is_title = True
	has_word_letters = False
	for word in words:
		letters = [ch for ch in word if ch.isalpha()]
		if not letters:
			continue
		has_word_letters = True
		if not (letters[0].isupper() and all(ch.islower() for ch in letters[1:])):
			is_title = False
			break
	if has_word_letters and is_title:
		return "baş harfler büyük"
	return "karma harf"


def _parse_paper_size_cm(text):
	"""Durum çubuğu kağıt metninden (genişlik, yükseklik) cm boyutunu döndürür."""
	lowered = (text or "").lower()
	for key, dims in _PAPER_SIZES_CM.items():
		if key in lowered:
			return dims
	return (21.0, 29.7)


def _compute_page_cm(
	x,
	y,
	doc_left,
	doc_top,
	doc_width,
	doc_height,
	total_pages=1,
	paper_w_cm=21.0,
	paper_h_cm=29.7,
):
	"""Ekran piksel koordinatını aktif sayfanın sol ve üst kenarından cm'ye çevirir."""
	if (
		doc_width <= 0
		or doc_height <= 0
		or doc_left <= -10000
		or paper_w_cm <= 0
		or paper_h_cm <= 0
	):
		return None

	pages = max(1, int(total_pages))
	page_slot_h = doc_height / pages
	gap_px = page_slot_h * _PAGE_GAP_RATIO
	page_h_px = page_slot_h - gap_px
	if page_h_px <= 0:
		return None

	px_per_cm = page_h_px / paper_h_cm
	page_w_px = paper_w_cm * px_per_cm
	page_left_px = doc_left + (doc_width - page_w_px) / 2.0
	left_cm = (x - page_left_px) / px_per_cm

	y_in_doc = y - doc_top
	page_idx = max(0, min(pages - 1, int(y_in_doc // page_slot_h)))
	page_top_px = doc_top + page_idx * page_slot_h + (gap_px / 2.0)
	top_cm = (y - page_top_px) / px_per_cm

	if -0.05 < left_cm < 0.0:
		left_cm = 0.0
	if -0.05 < top_cm < 0.0:
		top_cm = 0.0
	return (left_cm, top_cm)


def _compute_page_number(y, doc_top, doc_height, total_pages=1):
	"""Ekran Y koordinatına göre 1 tabanlı sayfa numarasını hesaplar."""
	if doc_height <= 0 or y <= _MIN_VALID_Y or doc_top <= _MIN_VALID_Y:
		return None
	pages = max(1, int(total_pages))
	page_slot_h = doc_height / pages
	if page_slot_h <= 0:
		return None
	page_idx = max(0, min(pages - 1, int((y - doc_top) // page_slot_h)))
	return page_idx + 1


def _find_page_start_offset(
	get_page_at_offset,
	story_len,
	target_page,
	search_lo=0,
	search_hi=None,
):
	"""İkili arama ile target_page (1 tabanlı) sayfasının ilk karakter ofsetini bulur."""
	if target_page <= 1:
		return 0
	if story_len <= 0:
		return None
	lo = max(0, min(int(search_lo), story_len))
	hi = story_len if search_hi is None else max(lo, min(int(search_hi), story_len))
	best = None
	for _ in range(64):
		if lo > hi:
			break
		mid = (lo + hi) // 2
		p = get_page_at_offset(mid)
		if p is None:
			found_p = None
			for delta in (1, -1, 2, -2):
				cand = mid + delta
				if lo <= cand <= hi:
					cp = get_page_at_offset(cand)
					if cp is not None:
						mid = cand
						found_p = cp
						break
			if found_p is None:
				break
			p = found_p
		if p >= target_page:
			best = mid
			hi = mid - 1
		else:
			lo = mid + 1
	return best


def _find_paragraph_offsets(get_range_fn, story_len, offset, chunk_size=2048):
	"""Parçalı okuma ile offset konumunu kapsayan paragraf sınırlarını döndürür."""
	if story_len <= 0:
		return (0, 0)
	offset = max(0, min(int(offset), story_len))

	para_start = 0
	pos = offset
	for _ in range(64):
		if pos <= 0:
			para_start = 0
			break
		chunk_start = max(0, pos - chunk_size)
		chunk = get_range_fn(chunk_start, pos) or ""
		idx = max(chunk.rfind("\n"), chunk.rfind("\r"))
		if idx != -1:
			para_start = chunk_start + idx + 1
			break
		pos = chunk_start
		if pos == 0:
			para_start = 0
			break
	else:
		para_start = pos

	para_end = story_len
	pos = offset
	for _ in range(64):
		if pos >= story_len:
			para_end = story_len
			break
		chunk_end = min(story_len, pos + chunk_size)
		chunk = get_range_fn(pos, chunk_end) or ""
		n_idx = chunk.find("\n")
		r_idx = chunk.find("\r")
		if n_idx != -1 and r_idx != -1:
			idx = min(n_idx, r_idx)
		else:
			idx = n_idx if n_idx != -1 else r_idx
		if idx != -1:
			para_end = pos + idx + 1
			break
		pos = chunk_end
		if pos >= story_len:
			para_end = story_len
			break
	else:
		para_end = pos

	return (para_start, para_end)


def _compute_next_paragraph_target(get_range_fn, story_len, cur_offset):
	"""Ctrl+Aşağı için sonraki paragraf başlangıcı hedefini döndürür."""
	if story_len <= 0:
		return 0
	cur_offset = max(0, min(int(cur_offset), story_len))
	_, cur_end = _find_paragraph_offsets(get_range_fn, story_len, cur_offset)
	if cur_end < story_len:
		return cur_end
	if cur_offset < story_len:
		last_ch = get_range_fn(story_len - 1, story_len) or ""
		if last_ch in ("\n", "\r"):
			return story_len
	return cur_offset


def _compute_prev_paragraph_target(get_range_fn, story_len, cur_offset):
	"""Ctrl+Yukarı için Word kurallarına göre paragraf başı hedefini döndürür."""
	if story_len <= 0:
		return 0
	cur_offset = max(0, min(int(cur_offset), story_len))
	cur_start, _ = _find_paragraph_offsets(get_range_fn, story_len, cur_offset)
	if cur_offset > cur_start:
		return cur_start
	if cur_start > 0:
		prev_start, _ = _find_paragraph_offsets(get_range_fn, story_len, cur_start - 1)
		return prev_start
	return 0


def _compute_paragraph_selection_step(
	get_range_fn,
	story_len,
	sel_start,
	sel_end,
	caret_offset,
	saved_anchor,
	direction,
):
	"""Ctrl+Shift+Yukarı/Aşağı için yeni seçim aralığı (new_start, new_end, new_anchor) döndürür."""
	if story_len <= 0:
		return (0, 0, None)

	sel_start = max(0, min(int(sel_start), story_len))
	sel_end = max(sel_start, min(int(sel_end), story_len))
	caret_offset = max(0, min(int(caret_offset), story_len))

	if sel_start == sel_end:
		anchor = caret_offset
		active = caret_offset
	else:
		if saved_anchor == sel_start:
			anchor, active = sel_start, sel_end
		elif saved_anchor == sel_end:
			anchor, active = sel_end, sel_start
		elif caret_offset == sel_start:
			anchor, active = sel_end, sel_start
		elif caret_offset == sel_end:
			anchor, active = sel_start, sel_end
		elif abs(caret_offset - sel_start) < abs(caret_offset - sel_end):
			anchor, active = sel_end, sel_start
		else:
			anchor, active = sel_start, sel_end

	if direction > 0:
		_, cur_end = _find_paragraph_offsets(get_range_fn, story_len, active)
		new_active = cur_end
	else:
		new_active = _compute_prev_paragraph_target(get_range_fn, story_len, active)

	new_start = min(anchor, new_active)
	new_end = max(anchor, new_active)
	new_anchor = None if new_start == new_end else anchor
	return (new_start, new_end, new_anchor)


def _is_library_popup_header(text):
	"""Başlığın madde işareti / numaralandırma kitaplığı penceresine ait olup olmadığını döndürür."""
	if not text:
		return False
	lowered = str(text).replace("İ", "i").replace("I", "ı").lower()
	return "kitaplığı" in lowered


def _get_library_popup_header_jc(jc):
	"""NVDAObject üretmeden JABContext içinden kitaplık başlığını bulup döndürür."""
	if jc is None:
		return None
	visits = [0]

	def _walk(cur_jc, depth):
		if cur_jc is None or depth > 5 or visits[0] >= 24:
			return None
		visits[0] += 1
		try:
			info = cur_jc.getAccessibleContextInfo()
		except Exception:
			return None
		if info is None:
			return None
		role_en = getattr(info, "role_en_US", None)
		name = (getattr(info, "name", None) or "").strip()
		if role_en == "label" and _is_library_popup_header(name):
			return name
		cc = getattr(info, "childrenCount", 0) or 0
		for i in range(min(int(cc), 12)):
			if visits[0] >= 24:
				break
			try:
				child_jc = cur_jc.getAccessibleChildFromContext(i)
			except Exception:
				continue
			found = _walk(child_jc, depth + 1)
			if found:
				return found
		return None

	return _walk(jc, 0)


_TABLE_SIZE_LABEL_RE = re.compile(r"^\d+\s*[x×]\s*\d+\s+tablo$", re.IGNORECASE)


def _is_insert_table_dialog_jc(jc):
	"""JABContext ağaç yapısının 'Tablo Ekle' boyut seçici penceresine ait olup olmadığını döndürür."""
	if jc is None:
		return False
	state = {"has_grid": False, "has_size_label": False, "has_custom_label": False}
	visits = [0]

	def _walk(cur_jc, depth):
		if cur_jc is None or depth > 5 or visits[0] >= 24:
			return
		visits[0] += 1
		try:
			info = cur_jc.getAccessibleContextInfo()
		except Exception:
			return
		if info is None:
			return
		role_en = getattr(info, "role_en_US", None)
		name = (getattr(info, "name", None) or "").strip()
		cc = int(getattr(info, "childrenCount", 0) or 0)
		if role_en == "label":
			nm = name.replace("İ", "i").replace("I", "ı").lower()
			if nm == "tablo ekle":
				state["has_custom_label"] = True
			elif _TABLE_SIZE_LABEL_RE.match(nm):
				state["has_size_label"] = True
			return
		if role_en == "panel" and cc >= 16:
			try:
				first_child = cur_jc.getAccessibleChildFromContext(0)
				c_info = first_child.getAccessibleContextInfo() if first_child is not None else None
				if getattr(c_info, "role_en_US", None) == "panel":
					state["has_grid"] = True
					return
			except Exception:
				pass
		for i in range(min(cc, 12)):
			if visits[0] >= 24:
				break
			try:
				child_jc = cur_jc.getAccessibleChildFromContext(i)
			except Exception:
				continue
			_walk(child_jc, depth + 1)

	_walk(jc, 0)
	return bool(state["has_grid"] and (state["has_custom_label"] or state["has_size_label"]))


def _is_message_dialog_jc(jc):
	"""JABContext'in yalnızca mesaj metni ve düğmelerden oluşan bir diyalog olup olmadığını döndürür."""
	if jc is None:
		return False
	state = {"buttons": 0, "disqualified": False}
	visits = [0]
	disqualifying_roles = {
		"combo box",
		"list",
		"spin box",
		"table",
		"tree",
		"page tab list",
		"check box",
		"radio button",
		"slider",
		"password text",
	}

	def _walk(cur_jc, depth):
		if cur_jc is None or depth > 7 or visits[0] >= 60 or state["disqualified"]:
			return
		visits[0] += 1
		try:
			info = cur_jc.getAccessibleContextInfo()
		except Exception:
			return
		if info is None:
			return
		role_en = (getattr(info, "role_en_US", None) or "").strip().lower()
		states_raw = getattr(info, "states_en_US", None)
		if not states_raw:
			states_raw = getattr(info, "states", None) or ""
		states_set = {s.strip().lower() for s in str(states_raw).split(",") if s.strip()}
		if "invisible" in states_set or "offscreen" in states_set:
			return
		if role_en in disqualifying_roles:
			state["disqualified"] = True
			return
		if role_en == "text" and "editable" in states_set:
			state["disqualified"] = True
			return
		if role_en == "push button":
			state["buttons"] += 1
			return
		cc = int(getattr(info, "childrenCount", 0) or 0)
		for i in range(min(cc, 20)):
			if visits[0] >= 60 or state["disqualified"]:
				break
			try:
				child_jc = cur_jc.getAccessibleChildFromContext(i)
			except Exception:
				continue
			_walk(child_jc, depth + 1)

	_walk(jc, 0)
	return bool(not state["disqualified"] and state["buttons"] >= 1)


def _build_table_picker_grid(tile_rects, row_tolerance=8):
	"""Dikdörtgen koordinatlarından satır-öncelikli 2B tablo ızgarası oluşturur."""
	valid = [
		(int(l), int(t), int(w), int(h))
		for (l, t, w, h) in (tile_rects or [])
		if w > 0 and h > 0 and l > -10000 and t > -10000
	]
	if not valid:
		return []
	valid.sort(key=lambda r: (r[1], r[0]))
	rows = []
	current_row = []
	row_top = None
	for rect in valid:
		if row_top is None or abs(rect[1] - row_top) <= row_tolerance:
			if row_top is None:
				row_top = rect[1]
			current_row.append(rect)
		else:
			current_row.sort(key=lambda r: r[0])
			rows.append(current_row)
			current_row = [rect]
			row_top = rect[1]
	if current_row:
		current_row.sort(key=lambda r: r[0])
		rows.append(current_row)
	return rows


def _extract_insert_table_parts_jc(jc):
	"""JABContext içinden 2B tablo karecikleri ızgarasını ve özel 'Tablo Ekle' düğme konumunu döndürür."""
	if jc is None:
		return ([], None)
	tile_rects = []
	custom_rect = [None]
	visits = [0]

	def _walk(cur_jc, depth):
		if cur_jc is None or depth > 6 or visits[0] >= 40:
			return
		visits[0] += 1
		try:
			info = cur_jc.getAccessibleContextInfo()
		except Exception:
			return
		if info is None:
			return
		role_en = getattr(info, "role_en_US", None)
		name = (getattr(info, "name", None) or "").strip()
		cc = int(getattr(info, "childrenCount", 0) or 0)
		if role_en == "label":
			nm = name.replace("İ", "i").replace("I", "ı").lower()
			if nm == "tablo ekle":
				x = getattr(info, "x", -1)
				y = getattr(info, "y", -1)
				w = getattr(info, "width", 0)
				h = getattr(info, "height", 0)
				if w > 0 and h > 0 and x > -10000 and y > -10000:
					custom_rect[0] = (int(x), int(y), int(w), int(h))
			return
		if role_en == "panel" and cc >= 16:
			is_tile_grid = False
			try:
				first_child = cur_jc.getAccessibleChildFromContext(0)
				c_info = first_child.getAccessibleContextInfo() if first_child is not None else None
				is_tile_grid = getattr(c_info, "role_en_US", None) == "panel"
			except Exception:
				is_tile_grid = False
			if is_tile_grid:
				for i in range(min(cc, 400)):
					try:
						tile_jc = cur_jc.getAccessibleChildFromContext(i)
						t_info = tile_jc.getAccessibleContextInfo() if tile_jc is not None else None
						if t_info is None or getattr(t_info, "role_en_US", None) != "panel":
							continue
						tx = getattr(t_info, "x", -1)
						ty = getattr(t_info, "y", -1)
						tw = getattr(t_info, "width", 0)
						th = getattr(t_info, "height", 0)
						if tw > 0 and th > 0 and tx > -10000 and ty > -10000:
							tile_rects.append((int(tx), int(ty), int(tw), int(th)))
					except Exception:
						continue
				return
		for i in range(min(cc, 12)):
			if visits[0] >= 40:
				break
			try:
				child_jc = cur_jc.getAccessibleChildFromContext(i)
			except Exception:
				continue
			_walk(child_jc, depth + 1)

	_walk(jc, 0)
	return (_build_table_picker_grid(tile_rects), custom_rect[0])


def _is_window_visible(hwnd):
	"""Verilen pencere tanıtıcısının geçerli ve görünür olup olmadığını döndürür."""
	if not hwnd:
		return False
	try:
		user32 = ctypes.windll.user32
		return bool(user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd))
	except Exception:
		return False


def _get_foreground_hwnd():
	"""Ön plandaki Win32 pencere tanıtıcısını döndürür."""
	try:
		fn = getattr(winUser, "getForegroundWindow", None)
		if callable(fn):
			hwnd = fn()
			return int(hwnd) if hwnd else None
		hwnd = ctypes.windll.user32.GetForegroundWindow()
		return int(hwnd) if hwnd else None
	except Exception:
		return None


def _set_foreground_hwnd(hwnd):
	"""Verilen pencereyi öne getirmeye çalışır."""
	if not hwnd:
		return
	try:
		fn = getattr(winUser, "setForegroundWindow", None)
		if callable(fn):
			fn(hwnd)
			return
		ctypes.windll.user32.SetForegroundWindow(hwnd)
	except Exception:
		pass


def _find_visible_sun_awt_dialogs(pid, exclude_hwnd=None):
	"""Belirtilen PID'e ait görünür SunAwtDialog pencerelerinin HWND listesini döndürür."""
	if not pid:
		return []
	dialogs = []
	try:
		user32 = ctypes.windll.user32
		WNDENUMPROC = ctypes.WINFUNCTYPE(
			ctypes.wintypes.BOOL,
			ctypes.wintypes.HWND,
			ctypes.wintypes.LPARAM,
		)

		def _cb(hwnd, lparam):
			try:
				h = int(hwnd)
				if exclude_hwnd is not None and h == int(exclude_hwnd):
					return True
				if not user32.IsWindowVisible(hwnd):
					return True
				proc_id = ctypes.wintypes.DWORD()
				user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
				if int(proc_id.value) != int(pid):
					return True
				cls_buf = ctypes.create_unicode_buffer(64)
				user32.GetClassNameW(hwnd, cls_buf, 64)
				if cls_buf.value == "SunAwtDialog":
					dialogs.append(h)
			except Exception:
				pass
			return True

		user32.EnumWindows(WNDENUMPROC(_cb), 0)
	except Exception:
		pass
	return dialogs


def _get_nvda_object_for_hwnd(hwnd):
	"""HWND için uygun NVDAObject nesnesini döndürür."""
	if not hwnd:
		return None
	for getter in (api.getFocusObject, api.getForegroundObject):
		try:
			existing = getter()
			if existing is not None and getattr(existing, "windowHandle", None) == hwnd:
				return existing
		except Exception:
			pass
	try:
		from NVDAObjects.IAccessible import getNVDAObjectFromEvent

		return getNVDAObjectFromEvent(hwnd, -4, 0)
	except Exception:
		return None


def _create_fresh_nvda_object_for_hwnd(hwnd):
	"""Önbellekteki odak/ön plan nesnesini kullanmadan HWND için taze NVDAObject oluşturur."""
	if not hwnd:
		return None
	try:
		from NVDAObjects.IAccessible import getNVDAObjectFromEvent

		return getNVDAObjectFromEvent(hwnd, -4, 0)
	except Exception:
		return None


def _activate_overlay_dialog(dlg_obj):
	"""Özel kaplama diyaloğunu öne getirip NVDA odağını yerleştirir ve seslendirir."""
	if dlg_obj is None:
		return
	hwnd = getattr(dlg_obj, "windowHandle", None)
	if hwnd:
		_set_foreground_hwnd(hwnd)
	try:
		api.setFocusObject(dlg_obj)
	except Exception:
		pass
	try:
		if isinstance(dlg_obj, UyapInsertTableDialog):
			dlg_obj._resetGridState()
		elif isinstance(dlg_obj, UyapMessageDialog):
			dlg_obj._resetButtons()
	except Exception:
		pass
	try:
		speech.speakObject(dlg_obj, reason=controlTypes.OutputReason.FOCUS)
	except Exception:
		pass
	try:
		if isinstance(dlg_obj, UyapInsertTableDialog):
			dlg_obj._announceInitialSelection()
		elif isinstance(dlg_obj, UyapMessageDialog):
			dlg_obj._announceCurrentButton()
	except Exception:
		pass


def _find_first_dialog_control(dlg_obj):
	"""Diyalog içinde salt-okunur olmayan ilk etkileşimli alt denetimi döndürür."""
	if dlg_obj is None:
		return None
	primary_roles = {
		controlTypes.Role.EDITABLETEXT,
		getattr(controlTypes.Role, "SPINBUTTON", None),
		controlTypes.Role.COMBOBOX,
		controlTypes.Role.CHECKBOX,
		controlTypes.Role.RADIOBUTTON,
		controlTypes.Role.LIST,
		controlTypes.Role.SLIDER,
		controlTypes.Role.TAB,
	}
	primary_roles.discard(None)
	secondary_roles = {
		controlTypes.Role.BUTTON,
		controlTypes.Role.TOGGLEBUTTON,
	}
	first_button = [None]
	visited = [0]

	def _walk(node, depth):
		if node is None or depth > 8 or visited[0] >= 120:
			return None
		visited[0] += 1
		try:
			role = getattr(node, "role", None)
			states = getattr(node, "states", None) or set()
		except Exception:
			return None
		if (
			controlTypes.State.INVISIBLE in states
			or controlTypes.State.OFFSCREEN in states
			or controlTypes.State.UNAVAILABLE in states
		):
			return None
		if depth > 0 and (not states or controlTypes.State.FOCUSABLE in states):
			if role in primary_roles:
				if role != controlTypes.Role.EDITABLETEXT or controlTypes.State.READONLY not in states:
					return node
			elif role in secondary_roles and first_button[0] is None:
				first_button[0] = node
		try:
			children = getattr(node, "children", None) or []
		except Exception:
			children = []
		for ch in children:
			if visited[0] >= 120:
				break
			found = _walk(ch, depth + 1)
			if found is not None:
				return found
		return None

	primary = _walk(dlg_obj, 0)
	return primary if primary is not None else first_button[0]


def _focus_first_control_in_dialog_hwnd(dialog_hwnd, attempt=0):
	"""Açılan diyalog penceresinde odağı ilk etkileşimli denetime taşır."""
	if not dialog_hwnd or not _is_window_visible(dialog_hwnd):
		return
	try:
		focus = api.getFocusObject()
		if (
			focus is not None
			and getattr(focus, "windowHandle", None) == dialog_hwnd
			and getattr(focus, "role", None) != controlTypes.Role.DIALOG
		):
			return
	except Exception:
		pass

	fg_hwnd = _get_foreground_hwnd()
	if fg_hwnd != dialog_hwnd:
		_set_foreground_hwnd(dialog_hwnd)
		if attempt < 3:
			core.callLater(100, _focus_first_control_in_dialog_hwnd, dialog_hwnd, attempt + 1)
		return

	dlg_obj = _get_nvda_object_for_hwnd(dialog_hwnd)
	if dlg_obj is None:
		return
	target = _find_first_dialog_control(dlg_obj)
	if target is None:
		return

	if attempt == 0 or _get_foreground_hwnd() != dialog_hwnd:
		try:
			target.setFocus()
		except Exception:
			pass
		if attempt < 3:
			core.callLater(120, _focus_first_control_in_dialog_hwnd, dialog_hwnd, attempt + 1)
		return

	if getattr(target, "role", None) == controlTypes.Role.EDITABLETEXT:
		loc = getattr(target, "location", None)
		if (
			loc is not None
			and getattr(loc, "width", 0) > 0
			and getattr(loc, "height", 0) > 0
			and getattr(loc, "left", -10001) > -10000
			and getattr(loc, "top", -10001) > -10000
		):
			_hover_location(loc)
			mouseHandler.doPrimaryClick(releaseDelay=0.05)
	else:
		try:
			keyboardHandler.KeyboardInputGesture.fromName("tab").send()
		except Exception:
			pass


def _watch_and_focus_new_dialog(pid, old_hwnd, attempt=0, app_module=None):
	"""Yeni açılan modal SunAwtDialog penceresini yakalayıp odağı içine taşır."""
	dialogs = _find_visible_sun_awt_dialogs(pid, exclude_hwnd=old_hwnd)
	if not dialogs:
		if attempt < 8:
			core.callLater(
				100,
				_watch_and_focus_new_dialog,
				pid,
				old_hwnd,
				attempt + 1,
				app_module,
			)
		return

	new_hwnd = dialogs[0]
	if app_module is not None:
		app_module._watchedCustomTableDialogHwnd = new_hwnd
	try:
		focus = api.getFocusObject()
		if (
			focus is not None
			and getattr(focus, "windowHandle", None) == new_hwnd
			and getattr(focus, "role", None) != controlTypes.Role.DIALOG
		):
			return
	except Exception:
		pass

	if _get_foreground_hwnd() != new_hwnd:
		_set_foreground_hwnd(new_hwnd)
	core.callLater(100, _focus_first_control_in_dialog_hwnd, new_hwnd, 0)


def _find_first_visible_menu_item(menu_obj):
	"""Açık üst menünün ilk görünür (mümkünse etkin) alt menü öğesini döndürür."""
	if menu_obj is None:
		return None
	try:
		children = getattr(menu_obj, "children", None) or []
	except Exception:
		return None
	fallback = None
	for ch in children:
		try:
			role = getattr(ch, "role", None)
			if role not in (controlTypes.Role.MENUITEM, controlTypes.Role.MENU):
				continue
			states = getattr(ch, "states", None) or set()
			if (
				controlTypes.State.INVISIBLE in states
				or controlTypes.State.OFFSCREEN in states
			):
				continue
			loc = getattr(ch, "location", None)
			if (
				loc is None
				or getattr(loc, "left", -10001) <= -10000
				or getattr(loc, "top", -10001) <= -10000
				or getattr(loc, "width", 0) <= 0
				or getattr(loc, "height", 0) <= 0
			):
				continue
			if controlTypes.State.UNAVAILABLE not in states:
				return ch
			if fallback is None:
				fallback = ch
		except Exception:
			continue
	return fallback


def _find_adjacent_menu_item_index(items_meta, current_idx, direction):
	"""Bağlam menüsünde bir sonraki/önceki etkin menü öğesinin dizinini döndürür."""
	n = len(items_meta)
	if n <= 0:
		return None
	step = 1 if direction > 0 else -1
	if current_idx is None:
		start = -1 if step > 0 else n
	else:
		start = int(current_idx)
	for off in range(1, n + 1):
		idx = (start + step * off) % n
		is_sel, is_en = items_meta[idx]
		if is_sel and is_en and idx != current_idx:
			return idx
	if current_idx is not None and 0 <= current_idx < n:
		is_sel, is_en = items_meta[current_idx]
		if is_sel and is_en:
			return current_idx
	return None


def _build_gallery_grid(rects, row_tolerance=12):
	"""Dikdörtgen koordinatlarından satır-sütun galeri düzeni oluşturur."""
	if not rects:
		return ([], [])
	sorted_rects = sorted(rects, key=lambda r: (r[2], r[1]))
	visual_rows = []
	current_row = []
	row_top = None
	for item in sorted_rects:
		_, left, top, _, _ = item
		if row_top is None or abs(top - row_top) <= row_tolerance:
			if row_top is None:
				row_top = top
			current_row.append(item)
		else:
			current_row.sort(key=lambda r: r[1])
			visual_rows.append(current_row)
			current_row = [item]
			row_top = top
	if current_row:
		current_row.sort(key=lambda r: r[1])
		visual_rows.append(current_row)

	ordered_orig_indices = []
	rows = []
	seq_idx = 0
	for r in visual_rows:
		row_indices = []
		for item in r:
			ordered_orig_indices.append(item[0])
			row_indices.append(seq_idx)
			seq_idx += 1
		rows.append(row_indices)
	return (ordered_orig_indices, rows)


def _move_in_gallery_grid(rows, current_pos, direction):
	"""Galeri ızgarasında yön komutuna göre yeni sıralı dizini döndürür."""
	total = sum(len(r) for r in rows)
	if total <= 0:
		return None
	pos = max(0, min(int(current_pos), total - 1))
	if direction in ("next", "right"):
		return (pos + 1) % total
	if direction == "prev":
		return (pos - 1) % total
	if direction == "left":
		return None if pos == 0 else pos - 1
	if direction == "home":
		return 0
	if direction == "end":
		return total - 1
	if direction in ("down", "up"):
		if len(rows) <= 1:
			return (pos + 1) % total if direction == "down" else (pos - 1) % total
		for r_idx, row in enumerate(rows):
			if pos in row:
				col_idx = row.index(pos)
				target_r = (r_idx + (1 if direction == "down" else -1)) % len(rows)
				target_row = rows[target_r]
				return target_row[min(col_idx, len(target_row) - 1)]
	return pos


def _format_gallery_item_label(header_title, raw_name, index, total):
	"""Galeri öğesi için kısa etiket ve tam seslendirme metni döndürür."""
	clean = (raw_name or "").strip()
	lowered = (header_title or "").replace("İ", "i").replace("I", "ı").lower()
	if clean:
		label = clean
	elif "madde" in lowered:
		label = f"Madde işareti {index}" if index > 0 else "Madde işareti"
	elif "numara" in lowered:
		label = f"Numaralandırma stili {index}" if index > 0 else "Numaralandırma stili"
	else:
		label = f"Stil {index + 1}"
	return (label, f"{label}, {index + 1} / {total}")


def _show_yes_no_dialog(title, message, on_yes):
	"""NVDA GUI iş parçacığında Evet/Hayır onay penceresi gösterir."""
	try:
		import gui
		import wx
	except Exception:
		return

	def _open():
		confirmed = False
		try:
			from gui.message import DefaultButtonSet, MessageDialog, ReturnCode

			dlg = MessageDialog(
				gui.mainFrame,
				message,
				title,
				buttons=DefaultButtonSet.YES_NO,
			)
			gui.mainFrame.prePopup()
			try:
				confirmed = dlg.ShowModal() == ReturnCode.YES
			finally:
				gui.mainFrame.postPopup()
				try:
					dlg.Destroy()
				except Exception:
					pass
		except Exception:
			dlg = wx.MessageDialog(
				gui.mainFrame,
				message,
				title,
				wx.YES_NO | wx.ICON_QUESTION | wx.STAY_ON_TOP,
			)
			gui.mainFrame.prePopup()
			try:
				confirmed = dlg.ShowModal() == wx.ID_YES
			finally:
				gui.mainFrame.postPopup()
				try:
					dlg.Destroy()
				except Exception:
					pass
		if confirmed and callable(on_yes):
			on_yes()

	wx.CallAfter(_open)


def _hover_location(loc):
	"""Fare imlecini verilen dikdörtgenin merkezine taşıyıp MOVE olayı gönderir."""
	if isinstance(loc, tuple):
		left, top, width, height = loc
	else:
		left, top, width, height = loc.left, loc.top, loc.width, loc.height
	cx = int(left + width // 2)
	cy = int(top + height // 2)
	winUser.setCursorPos(cx - 2, cy)
	winUser.setCursorPos(cx, cy)
	try:
		winUser.mouse_event(getattr(winUser, "MOUSEEVENTF_MOVE", 0x0001), 0, 0, 0, 0)
	except Exception:
		pass


def _resolve_uki_config_path(window_title=None):
	"""UYAP Doküman Editörü'nün acilisDegerleri.xml ayar dosyasının konumunu taşınır biçimde bulur."""
	if window_title:
		match = re.search(
			r'([A-Za-z]:\\[^()<>|"*?]+?\.uki)(?=[\\/)\s]|$)',
			str(window_title),
			re.IGNORECASE,
		)
		if match:
			uki_dir = match.group(1)
			if os.path.isdir(uki_dir):
				return os.path.join(uki_dir, "acilisDegerleri.xml")

	home = os.path.expanduser("~")
	candidates = []
	if home and home != "~":
		candidates.append(os.path.join(home, ".uki", "acilisDegerleri.xml"))
	userprofile = (os.environ.get("USERPROFILE", "") or "").strip()
	if userprofile:
		candidates.append(os.path.join(userprofile, ".uki", "acilisDegerleri.xml"))

	for cand in candidates:
		if os.path.isfile(cand) or os.path.isdir(os.path.dirname(cand)):
			return cand

	return candidates[0] if candidates else None


def _read_classic_menu_config(xml_path):
	"""acilisDegerleri.xml dosyasındaki classicMenu değerini (True/False/None) okur."""
	if not xml_path or not os.path.isfile(xml_path):
		return None
	try:
		tree = ET.parse(xml_path)
		root = tree.getroot()
	except Exception:
		return None
	if root is None:
		return None

	init_group = root.find("./propertyGroup[@name='initValues']")
	prop = (
		init_group.find("./property[@name='classicMenu']")
		if init_group is not None
		else None
	)
	if prop is None:
		prop = root.find(".//property[@name='classicMenu']")
	if prop is None:
		return None

	val = (prop.text or "").strip().lower()
	if val == "true":
		return True
	if val == "false":
		return False
	return None


def _write_classic_menu_config(xml_path, enabled):
	"""acilisDegerleri.xml içindeki classicMenu ayarını atomik biçimde günceller."""
	if not xml_path:
		return False
	parent_dir = os.path.dirname(xml_path)
	if not parent_dir or not os.path.isdir(parent_dir):
		return False

	try:
		if os.path.isfile(xml_path):
			tree = ET.parse(xml_path)
			root = tree.getroot()
			if root is None:
				root = ET.Element("properties")
		else:
			root = ET.Element("properties")
	except Exception:
		return False

	init_group = root.find("./propertyGroup[@name='initValues']")
	if init_group is None:
		init_group = ET.SubElement(
			root,
			"propertyGroup",
			{"description": "Açılış Değerleri", "name": "initValues"},
		)
	prop = init_group.find("./property[@name='classicMenu']")
	if prop is None:
		prop = ET.SubElement(
			init_group,
			"property",
			{"description": "classicMenu Initial Value", "name": "classicMenu"},
		)
	prop.text = "true" if enabled else "false"

	tmp_path = xml_path + ".tmp"
	try:
		xml_body = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
			root,
			encoding="unicode",
		)
		with open(tmp_path, "w", encoding="utf-8", newline="") as f:
			f.write(xml_body)
		os.replace(tmp_path, xml_path)
		return True
	except Exception as e:
		logHandler.log.warning(f"UYAP XML ayar dosyası yazılamadı ({xml_path}): {e!r}")
		try:
			if os.path.isfile(tmp_path):
				os.remove(tmp_path)
		except Exception:
			pass
		return False


def _format_left_position_tr(left_cm):
	"""Yalnızca sol kenardan santimetre uzaklığını biçimlendirir."""
	return f"{_format_cm_tr(left_cm)} cm sayfanın sol kenarından"


def _format_page_position_tr(left_cm, top_cm):
	"""Sayfa kenarlarına uzaklık metnini Word standardında biçimlendirir."""
	return (
		f"{_format_cm_tr(left_cm)} cm sayfanın sol kenarından, "
		f"{_format_cm_tr(top_cm)} cm sayfanın üst kenarından"
	)


_KUNYE_ALIGN_TOLERANCE_CM = 0.30
_KUNYE_MAX_PARAGRAPHS = 200


def _truncate_label(text, max_len=28):
	"""Etiket metnindeki fazla boşlukları temizler ve gerekirse kısaltır."""
	cleaned = " ".join((text or "").replace("\t", " ").split())
	if len(cleaned) > max_len:
		return cleaned[: max_len - 1].rstrip() + "…"
	return cleaned


def _pick_reference_cm(values, tolerance_cm=_KUNYE_ALIGN_TOLERANCE_CM):
	"""En yoğun hiza kümesinin ortanca değerini (cm) referans olarak seçer."""
	valid = [v for v in values if v is not None]
	if not valid:
		return None
	best_cluster = None
	for v in valid:
		cluster = [x for x in valid if abs(x - v) <= tolerance_cm]
		if best_cluster is None or len(cluster) > len(best_cluster):
			best_cluster = cluster
	best_cluster.sort()
	return best_cluster[len(best_cluster) // 2]


def _classify_kunye_paragraph(para_text):
	"""Paragrafı künye satırı ('colon_row'), devam satırı ('continuation_row') veya None olarak sınıflandırır."""
	if not para_text or not para_text.strip():
		return None
	leading_ws_len = len(para_text) - len(para_text.lstrip(" \t"))
	leading_ws = para_text[:leading_ws_len]
	colon_idx = para_text.find(":")
	if colon_idx != -1:
		before = para_text[:colon_idx].strip()
		after_raw = para_text[colon_idx + 1 :]
		after = after_raw.strip()
		if not before or not after:
			return None
		if ("\t" in leading_ws or len(leading_ws) >= 4) and (
			"\t" not in para_text[leading_ws_len:colon_idx]
		):
			return {
				"kind": "continuation_row",
				"first_nonws_idx": leading_ws_len,
				"label": _truncate_label(para_text.strip()),
			}
		if len(before) > 50:
			return None
		value_idx = colon_idx + 1 + (len(after_raw) - len(after_raw.lstrip(" \t")))
		return {
			"kind": "colon_row",
			"first_nonws_idx": leading_ws_len,
			"colon_idx": colon_idx,
			"value_idx": value_idx,
			"label": _truncate_label(before),
		}
	if "\t" in leading_ws or len(leading_ws) >= 4:
		return {
			"kind": "continuation_row",
			"first_nonws_idx": leading_ws_len,
			"label": _truncate_label(para_text.strip()),
		}
	return None


def _analyze_kunye_alignment(rows, tolerance_cm=_KUNYE_ALIGN_TOLERANCE_CM):
	"""Ölçülmüş künye satırlarının hizasını denetler; (sesli_ozet, detay_raporu) döndürür."""
	colon_rows = [r for r in rows if r.get("kind") == "colon_row"]
	cont_rows = [r for r in rows if r.get("kind") == "continuation_row"]
	if not colon_rows:
		return (
			"Seçili metinde hizalaması kontrol edilecek ayraçlı (:) künye satırı bulunamadı.",
			None,
		)
	has_wraps = any(r.get("wrap_cm") is not None for r in colon_rows)
	if len(colon_rows) < 2 and not has_wraps and not cont_rows:
		return ("Karşılaştırma için en az iki künye satırı seçilmelidir.", None)

	label_ref = _pick_reference_cm([r.get("label_cm") for r in colon_rows], tolerance_cm)
	colon_ref = _pick_reference_cm([r.get("colon_cm") for r in colon_rows], tolerance_cm)
	value_ref = _pick_reference_cm([r.get("value_cm") for r in colon_rows], tolerance_cm)

	if colon_ref is not None and value_ref is not None:
		zone_min, zone_max = min(colon_ref, value_ref), max(colon_ref, value_ref)
	else:
		ref_single = colon_ref if colon_ref is not None else value_ref
		zone_min = zone_max = ref_single

	def _zone_diff(val, z_min, z_max):
		if val is None or z_min is None or z_max is None:
			return 0.0
		if val < z_min:
			return val - z_min
		if val > z_max:
			return val - z_max
		return 0.0

	def _dir_tr(diff):
		return "sağda" if diff > 0 else "solda"

	issues = []
	for r in rows:
		lbl = r.get("label") or "Satır"
		if r.get("kind") == "colon_row":
			l_cm = r.get("label_cm")
			if l_cm is not None and label_ref is not None:
				diff = l_cm - label_ref
				if abs(diff) > tolerance_cm:
					issues.append(
						(
							f"'{lbl}' başlığı {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)}",
							f"'{lbl}' başlığı {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)} "
							f"({_format_cm_tr(l_cm)} cm, referans {_format_cm_tr(label_ref)} cm)",
						)
					)

			c_cm = r.get("colon_cm")
			colon_misaligned = False
			if c_cm is not None and colon_ref is not None:
				diff = c_cm - colon_ref
				if abs(diff) > tolerance_cm:
					colon_misaligned = True
					issues.append(
						(
							f"'{lbl}' ayracı {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)}",
							f"'{lbl}' ayracı {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)} "
							f"({_format_cm_tr(c_cm)} cm, referans {_format_cm_tr(colon_ref)} cm)",
						)
					)

			v_cm = r.get("value_cm")
			if not colon_misaligned and v_cm is not None and value_ref is not None:
				diff = v_cm - value_ref
				if abs(diff) > tolerance_cm:
					issues.append(
						(
							f"'{lbl}' ayraç sonrası metni {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)}",
							f"'{lbl}' ayraç sonrası metni {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)} "
							f"({_format_cm_tr(v_cm)} cm, referans {_format_cm_tr(value_ref)} cm)",
						)
					)

			w_cm = r.get("wrap_cm")
			if w_cm is not None and zone_min is not None:
				diff = _zone_diff(w_cm, zone_min, zone_max)
				if abs(diff) > tolerance_cm:
					ref_show = colon_ref if colon_ref is not None else zone_min
					issues.append(
						(
							f"'{lbl}' alt satır girintisi {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)}",
							f"'{lbl}' alt satır girintisi {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)} "
							f"({_format_cm_tr(w_cm)} cm, beklenen hiza {_format_cm_tr(ref_show)} cm)",
						)
					)
		elif r.get("kind") == "continuation_row":
			cont_cm = r.get("cont_cm")
			if cont_cm is not None and zone_min is not None:
				diff = _zone_diff(cont_cm, zone_min, zone_max)
				if abs(diff) > tolerance_cm:
					ref_show = value_ref if value_ref is not None else zone_min
					issues.append(
						(
							f"'{lbl}' devam satırı {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)}",
							f"'{lbl}' devam satırı {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)} "
							f"({_format_cm_tr(cont_cm)} cm, beklenen hiza {_format_cm_tr(ref_show)} cm)",
						)
					)
			w_cm = r.get("wrap_cm")
			if w_cm is not None and zone_min is not None:
				diff = _zone_diff(w_cm, zone_min, zone_max)
				if abs(diff) > tolerance_cm:
					ref_show = value_ref if value_ref is not None else zone_min
					issues.append(
						(
							f"'{lbl}' alt satır girintisi {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)}",
							f"'{lbl}' alt satır girintisi {_format_cm_tr(abs(diff))} cm {_dir_tr(diff)} "
							f"({_format_cm_tr(w_cm)} cm, beklenen hiza {_format_cm_tr(ref_show)} cm)",
						)
					)

	total_checked = len(colon_rows) + len(cont_rows)
	ref_parts = []
	if label_ref is not None:
		ref_parts.append(f"başlıklar {_format_cm_tr(label_ref)} cm")
	if colon_ref is not None:
		ref_parts.append(f"ayraç {_format_cm_tr(colon_ref)} cm")
	if value_ref is not None:
		ref_parts.append(f"metin başlangıcı {_format_cm_tr(value_ref)} cm")

	if not issues:
		short_refs = [p for p in ref_parts[:2]]
		ref_note = f" ({', '.join(short_refs)})" if short_refs else ""
		summary_speech = f"Hizalama düzgün. {total_checked} satır kontrol edildi{ref_note}."
	elif len(issues) <= 3:
		joined = "; ".join(s for s, _ in issues)
		summary_speech = f"{len(issues)} hizalama farkı bulundu: {joined}. Ayrıntılar için iki kez basın."
	else:
		summary_speech = (
			f"{len(issues)} hizalama farkı bulundu. "
			f"İlk ikisi: {issues[0][0]}; {issues[1][0]}. "
			"Tüm ayrıntılar için iki kez basın."
		)

	report_lines = [
		"Künye Hizalama Raporu",
		f"Kontrol edilen satır: {total_checked} ({len(colon_rows)} başlık, {len(cont_rows)} devam satırı)",
		f"Tolerans: ±{_format_cm_tr(tolerance_cm)} cm (3 mm)",
	]
	if ref_parts:
		report_lines.append("Referans konumlar: " + ", ".join(ref_parts))
	report_lines.append("")
	if not issues:
		report_lines.append("Sonuç: Seçili künye satırlarında belirgin hizalama farkı bulunmadı.")
	else:
		report_lines.append(f"Tespit Edilen Farklar ({len(issues)}):")
		for idx, (_, detail_txt) in enumerate(issues, 1):
			report_lines.append(f"{idx}. {detail_txt}")
	report_lines.append("")
	report_lines.append("Ölçülen Satırlar:")
	for idx, r in enumerate(rows, 1):
		lbl = r.get("label") or f"Satır {idx}"
		if r.get("kind") == "colon_row":
			parts = []
			if r.get("label_cm") is not None:
				parts.append(f"başlık {_format_cm_tr(r['label_cm'])} cm")
			if r.get("colon_cm") is not None:
				parts.append(f"ayraç {_format_cm_tr(r['colon_cm'])} cm")
			if r.get("value_cm") is not None:
				parts.append(f"metin {_format_cm_tr(r['value_cm'])} cm")
			if r.get("wrap_cm") is not None:
				parts.append(f"alt satır {_format_cm_tr(r['wrap_cm'])} cm")
			report_lines.append(f"- {lbl}: {', '.join(parts)}")
		else:
			parts = []
			if r.get("cont_cm") is not None:
				parts.append(f"başlangıç {_format_cm_tr(r['cont_cm'])} cm")
			if r.get("wrap_cm") is not None:
				parts.append(f"alt satır {_format_cm_tr(r['wrap_cm'])} cm")
			report_lines.append(f"- {lbl} (devam): {', '.join(parts)}")

	return (summary_speech, "\n".join(report_lines))


def _find_visual_line_bounds(get_y_at_offset, offset, p_start, p_end):
	"""Paragraf [p_start, p_end) içinde offset konumunun bulunduğu görsel satır sınırlarını döndürür."""
	if p_end <= p_start:
		return (p_start, p_end)
	if p_end - p_start <= 2:
		return (p_start, p_end)

	last_char = p_end - 2 if p_end - p_start >= 2 else p_end - 1
	if last_char < p_start:
		return (p_start, p_end)

	cur_probe = max(p_start, min(int(offset), last_char))
	cur_y = get_y_at_offset(cur_probe)
	if cur_y is None:
		return (p_start, p_end)

	y_start = get_y_at_offset(p_start)
	y_last = get_y_at_offset(last_char)
	if (
		y_start is not None
		and y_last is not None
		and abs(y_start - cur_y) <= 4
		and abs(y_last - cur_y) <= 4
	):
		return (p_start, p_end)

	vl_start = cur_probe
	lo, hi = p_start, cur_probe
	for _ in range(32):
		if lo > hi:
			break
		mid = (lo + hi) // 2
		ym = get_y_at_offset(mid)
		if ym is not None and abs(ym - cur_y) <= 4:
			vl_start = mid
			hi = mid - 1
		else:
			lo = mid + 1

	vl_last = cur_probe
	lo, hi = cur_probe, last_char
	for _ in range(32):
		if lo > hi:
			break
		mid = (lo + hi) // 2
		ym = get_y_at_offset(mid)
		if ym is not None and abs(ym - cur_y) <= 4:
			vl_last = mid
			lo = mid + 1
		else:
			hi = mid - 1

	vl_end = p_end if vl_last >= last_char else (vl_last + 1)
	if vl_end <= vl_start:
		vl_end = min(p_end, vl_start + 1)
	return (vl_start, vl_end)


def _parse_table_at_paragraph(para_items, anchor_idx):
	"""Koordinatlı paragraf listesinden anchor_idx'i içeren çok sütunlu tabloyu ve hücre konumunu çözer."""
	n = len(para_items)
	if n < 2 or anchor_idx < 0 or anchor_idx >= n:
		return None

	rows = []
	last_claimed = -1
	j = 1
	while j < n:
		if j <= last_claimed + 1:
			j += 1
			continue
		prev_p = para_items[j - 1]
		cur_p = para_items[j]
		if (
			prev_p.get("x") is None
			or prev_p.get("y") is None
			or cur_p.get("x") is None
			or cur_p.get("y") is None
		):
			j += 1
			continue

		prev_end_y = prev_p.get("end_y")
		if prev_end_y is None:
			prev_end_y = prev_p["y"]
		if not (cur_p["x"] > prev_p["x"] + 20 and cur_p["y"] <= max(prev_end_y, prev_p["y"]) + 4):
			j += 1
			continue

		row_top_y = cur_p["y"]
		c0_start = j - 1
		k = j - 2
		while k > last_claimed:
			pk = para_items[k]
			if (
				pk.get("x") is not None
				and pk.get("y") is not None
				and pk["y"] >= row_top_y - 8
				and pk["x"] <= cur_p["x"] - 20
			):
				c0_start = k
				k -= 1
			else:
				break

		def _make_cell(p_list):
			xs = [p["x"] for p in p_list if p.get("x") is not None]
			return {
				"start": p_list[0]["start"],
				"end": p_list[-1]["end"],
				"min_x": min(xs) if xs else 0,
				"max_x": max(xs) if xs else 0,
				"top_y": p_list[0]["y"],
				"last_end_y": p_list[-1].get("end_y", p_list[-1]["y"]),
				"last_h": p_list[-1].get("h") or 20,
			}

		c0_paras = para_items[c0_start:j]
		row_top_y = min(row_top_y, c0_paras[0]["y"])
		cells = [_make_cell(c0_paras)]
		row_max_y = max(
			(p.get("end_y") if p.get("end_y") is not None else p["y"]) + (p.get("h") or 20)
			for p in c0_paras
		)

		cur_cell_paras = [cur_p]
		cur_cell_min_x = cur_p["x"]
		cur_cell_max_x = cur_p["x"]
		row_max_y = max(
			row_max_y,
			(cur_p.get("end_y") if cur_p.get("end_y") is not None else cur_p["y"])
			+ (cur_p.get("h") or 20),
		)

		cur = j + 1
		while cur < n:
			nxt = para_items[cur]
			nx = nxt.get("x")
			ny = nxt.get("y")
			if nx is None or ny is None:
				break
			last_in_cell = cur_cell_paras[-1]
			last_cell_y = last_in_cell.get("end_y")
			if last_cell_y is None:
				last_cell_y = last_in_cell["y"]
			last_cell_h = last_in_cell.get("h") or 20
			col1_min_x = cells[1]["min_x"] if len(cells) >= 2 else cur_cell_min_x

			# Case 1: next sibling cell to the right within the same row
			if nx > cur_cell_max_x + 20 and ny <= row_max_y + 2 and ny >= row_top_y - 8:
				cells.append(_make_cell(cur_cell_paras))
				cur_cell_paras = [nxt]
				cur_cell_min_x = nx
				cur_cell_max_x = nx
				row_max_y = max(
					row_max_y,
					(nxt.get("end_y") if nxt.get("end_y") is not None else ny) + (nxt.get("h") or 20),
				)
				cur += 1
				continue

			# Case 2: wrap back left to start next row (or prose below table)
			if nx < col1_min_x - 10 and ny >= row_top_y + 8:
				break

			# Case 3: additional paragraph inside current cell
			if (
				ny >= last_in_cell["y"] + 4
				and ny <= last_cell_y + last_cell_h + 8
				and cur_cell_min_x - 40 <= nx <= cur_cell_max_x + 40
			):
				cur_cell_paras.append(nxt)
				cur_cell_min_x = min(cur_cell_min_x, nx)
				cur_cell_max_x = max(cur_cell_max_x, nx)
				row_max_y = max(
					row_max_y,
					(nxt.get("end_y") if nxt.get("end_y") is not None else ny) + (nxt.get("h") or 20),
				)
				cur += 1
				continue

			break

		cells.append(_make_cell(cur_cell_paras))
		if len(cells) >= 2:
			rows.append(
				{
					"start_idx": c0_start,
					"end_idx": cur - 1,
					"start": para_items[c0_start]["start"],
					"end": para_items[cur - 1]["end"],
					"cells": cells,
				}
			)
			last_claimed = cur - 1
			j = cur
		else:
			j += 1

	found_idx = None
	for r_pos, row in enumerate(rows):
		if row["start_idx"] <= anchor_idx <= row["end_idx"]:
			found_idx = r_pos
			break
	if found_idx is None:
		return None

	first_r = found_idx
	while first_r > 0 and rows[first_r - 1]["end_idx"] + 1 == rows[first_r]["start_idx"]:
		first_r -= 1
	last_r = found_idx
	while last_r + 1 < len(rows) and rows[last_r]["end_idx"] + 1 == rows[last_r + 1]["start_idx"]:
		last_r += 1

	tbl_rows = rows[first_r : last_r + 1]
	table_start = tbl_rows[0]["start"]
	table_end = tbl_rows[-1]["end"]
	anchor_off = para_items[anchor_idx]["start"]
	rel_row_idx = found_idx - first_r
	rel_col_idx = 0
	for ci, cell in enumerate(tbl_rows[rel_row_idx]["cells"]):
		if cell["start"] <= anchor_off < cell["end"] or (
			anchor_off == cell["start"] == cell["end"]
		):
			rel_col_idx = ci
			break

	clean_rows = []
	for ri, row in enumerate(tbl_rows):
		clean_rows.append(
			[
				{"row": ri, "col": ci, "start": c["start"], "end": c["end"]}
				for ci, c in enumerate(row["cells"])
			]
		)

	table_dict = {
		"table_id": f"uyap_tbl_{table_start}",
		"start": table_start,
		"end": table_end,
		"row_count": len(clean_rows),
		"col_count": max(len(r) for r in clean_rows),
		"rows": clean_rows,
	}
	return (table_dict, rel_row_idx, rel_col_idx)


def _collect_static_texts(obj, max_depth=4):
	"""Bir kapsayıcı nesne altındaki STATICTEXT adlarını toplar."""
	texts = []

	def _walk(node, depth):
		if node is None or depth > max_depth:
			return
		try:
			role = getattr(node, "role", None)
		except Exception:
			role = None
		if role in _SKIP_TEXT_ROLES:
			return
		if role == controlTypes.Role.STATICTEXT:
			try:
				name = (getattr(node, "name", None) or "").strip()
			except Exception:
				name = ""
			if name:
				texts.append(name)
			return
		if depth == max_depth:
			return
		try:
			child_count = getattr(node, "childCount", None)
		except Exception:
			child_count = None
		if child_count == 0:
			return
		try:
			children = node.children
		except Exception:
			return
		for child in children:
			_walk(child, depth + 1)

	_walk(obj, 0)
	return texts


def _find_status_bar_fast(fg):
	"""Bilinen UYAP Swing hiyerarşisini izleyerek durum çubuğunu hızlıca bulur."""
	if fg is None:
		return None
	try:
		root = fg.firstChild
		if root is None:
			return None
		last = getattr(root, "lastChild", None)
		if last is not None and (getattr(last, "childCount", 0) or 0) >= 2:
			layered_candidates = [last]
		else:
			layered_candidates = list(root.children)
	except Exception:
		return None

	for layered in layered_candidates:
		if layered is None:
			continue
		try:
			panels = layered.children
		except Exception:
			continue
		for panel in panels:
			if panel is None or getattr(panel, "role", None) != controlTypes.Role.PANEL:
				continue
			try:
				loc = getattr(panel, "location", None)
				cc = getattr(panel, "childCount", 0) or 0
			except Exception:
				continue
			if not ((loc is not None and loc.width > 0) or cc >= 2):
				continue
			try:
				sb = getattr(panel, "lastChild", None)
			except Exception:
				continue
			if sb is None or getattr(sb, "role", None) != controlTypes.Role.PANEL:
				continue
			try:
				sb_cc = getattr(sb, "childCount", 0) or 0
			except Exception:
				continue
			if not (2 <= sb_cc <= 6):
				continue
			try:
				first = getattr(sb, "firstChild", None)
			except Exception:
				first = None
			if first is None:
				continue
			sample = _collect_static_texts(first, max_depth=1)
			if any(kw in t for t in sample for kw in _STATUS_KEYWORDS):
				return sb
	return None


def _find_status_bar_bfs(fg):
	"""Ön plan penceresinde UYAP durum çubuğu panelini BFS ile arar."""
	if fg is None:
		return None

	queue = deque([(fg, 0)])
	fallback_candidates = []

	while queue:
		node, depth = queue.popleft()
		if node is None or depth > 5:
			continue
		try:
			role = getattr(node, "role", None)
		except Exception:
			continue

		if depth > 0 and role in _SKIP_STATUS_ROLES:
			continue

		if role == controlTypes.Role.PANEL:
			try:
				child_count = getattr(node, "childCount", 0) or 0
			except Exception:
				child_count = 0

			if 2 <= child_count <= 6:
				sample_texts = _collect_static_texts(node, max_depth=2)
				if any(kw in t for t in sample_texts for kw in _STATUS_KEYWORDS):
					return node

			try:
				loc = getattr(node, "location", None)
			except Exception:
				loc = None
			if (
				loc is not None
				and loc.top >= 0
				and 12 <= loc.height <= 45
				and loc.width >= 200
			):
				if _collect_static_texts(node, max_depth=4):
					fallback_candidates.append((loc.top, node))

		if depth < 5:
			try:
				children = node.children
			except Exception:
				continue
			for child in children:
				queue.append((child, depth + 1))

	if fallback_candidates:
		fallback_candidates.sort(key=lambda item: item[0], reverse=True)
		return fallback_candidates[0][1]
	return None


def _find_menubar(fg):
	"""Ön plan penceresinde UYAP üst menü çubuğunu bulur."""
	if fg is None:
		return None
	try:
		root = fg.firstChild
		if root is not None:
			layered = getattr(root, "lastChild", None)
			if layered is not None:
				for ch in layered.children:
					if getattr(ch, "role", None) == controlTypes.Role.MENUBAR:
						return ch
	except Exception:
		pass

	queue = deque([(fg, 0)])
	while queue:
		node, depth = queue.popleft()
		if node is None or depth > 4:
			continue
		try:
			role = getattr(node, "role", None)
		except Exception:
			continue
		if role == controlTypes.Role.MENUBAR:
			return node
		if depth > 0 and role in (
			controlTypes.Role.SCROLLPANE,
			controlTypes.Role.EDITABLETEXT,
			controlTypes.Role.TOOLBAR,
		):
			continue
		try:
			for ch in node.children:
				queue.append((ch, depth + 1))
		except Exception:
			continue
	return None


def _find_giris_toolbars(fg):
	"""UYAP Giriş menüsü içindeki yazı, paragraf ve boyut araç çubuklarını döndürür."""
	result = {"font": None, "para": None, "size": None}
	menubar = _find_menubar(fg)
	if menubar is None:
		return result

	giris = None
	try:
		for item in menubar.children:
			if (
				getattr(item, "role", None) == controlTypes.Role.MENU
				and getattr(item, "name", None) == "Giriş"
			):
				giris = item
				break
	except Exception:
		return result

	if giris is None:
		return result

	try:
		children = giris.children
	except Exception:
		return result

	for ch in children:
		if getattr(ch, "role", None) != controlTypes.Role.TOOLBAR:
			continue
		try:
			cc = getattr(ch, "childCount", 0) or 0
		except Exception:
			cc = 0
		if cc == 12 and result["font"] is None:
			result["font"] = ch
		elif cc == 11 and result["para"] is None:
			result["para"] = ch
		elif cc == 3 and result["size"] is None:
			result["size"] = ch

	return result


def _is_layered_pane_jc(jc):
	"""JABContext üzerinden hiç NVDAObject üretmeden katman panelini tanır."""
	if jc is None:
		return False
	try:
		info = jc.getAccessibleContextInfo()
	except Exception:
		return False
	if info is None or info.role_en_US not in ("layered pane", "panel", "root pane"):
		return False
	if not (2 <= info.childrenCount <= 6):
		return False

	has_frame_ancestor = False
	try:
		p_jc = jc.getAccessibleParentFromContext()
		if p_jc is not None:
			p_info = p_jc.getAccessibleContextInfo()
			if p_info is not None and p_info.role_en_US == "frame":
				has_frame_ancestor = True
			else:
				gp_jc = p_jc.getAccessibleParentFromContext()
				if gp_jc is not None:
					gp_info = gp_jc.getAccessibleContextInfo()
					if gp_info is not None and gp_info.role_en_US == "frame":
						has_frame_ancestor = True
	except Exception:
		return False

	if not has_frame_ancestor:
		return False

	for i in range(info.childrenCount - 1, -1, -1):
		try:
			c_jc = jc.getAccessibleChildFromContext(i)
			if c_jc is not None:
				c_info = c_jc.getAccessibleContextInfo()
				if c_info is not None and c_info.role_en_US == "menu bar":
					return True
		except Exception:
			continue
	return False


class UyapLayeredPane(NVDAObject):
	"""Üst menü çubuğunu nesne dolaşımında ilk sıraya alan kapsayıcı panel."""

	def _getOrderedChildren(self):
		raw = []
		try:
			child = super(UyapLayeredPane, self)._get_firstChild()
		except Exception:
			child = None
		while child is not None and len(raw) < 20:
			raw.append(child)
			try:
				if isinstance(child, UyapLayeredPaneChild):
					child = super(UyapLayeredPaneChild, child)._get_next()
				else:
					child = child.next
			except Exception:
				break
		menubars = [
			c for c in raw if getattr(c, "role", None) == controlTypes.Role.MENUBAR
		]
		others = [
			c for c in raw if getattr(c, "role", None) != controlTypes.Role.MENUBAR
		]
		return menubars + others

	def _get_children(self):
		return self._getOrderedChildren()

	def _get_firstChild(self):
		ordered = self._getOrderedChildren()
		return ordered[0] if ordered else None

	def _get_lastChild(self):
		ordered = self._getOrderedChildren()
		return ordered[-1] if ordered else None


class UyapLayeredPaneChild(NVDAObject):
	"""UyapLayeredPane altındaki kardeş sırasını yeniden düzenler."""

	def _get_next(self):
		try:
			parent = self.parent
		except Exception:
			parent = None
		if isinstance(parent, UyapLayeredPane):
			ordered = parent._getOrderedChildren()
			for i, item in enumerate(ordered):
				if item == self:
					return ordered[i + 1] if i + 1 < len(ordered) else None
		return super()._get_next()

	def _get_previous(self):
		try:
			parent = self.parent
		except Exception:
			parent = None
		if isinstance(parent, UyapLayeredPane):
			ordered = parent._getOrderedChildren()
			for i, item in enumerate(ordered):
				if item == self:
					return ordered[i - 1] if i > 0 else None
		return super()._get_previous()


class UyapJABTextInfo(JABTextInfo):
	"""UYAP belge metni için santimetre konumu, sayfa numarası, hizalama ve paragraf sınırları sağlar."""

	def _getParagraphOffsets(self, offset):
		return _find_paragraph_offsets(
			self._getTextRange,
			self._getStoryLength(),
			offset,
		)

	def _getLineOffsets(self, offset):
		start, end = super()._getLineOffsets(offset)
		if end <= start:
			return (start, end)
		try:
			story_len = self._getStoryLength()
			p_start, p_end = _find_paragraph_offsets(self._getTextRange, story_len, offset)
		except Exception:
			return (start, end)
		if start >= p_start and end <= p_end:
			return (start, end)
		try:
			return self.obj._getVisualLineOffsetsInParagraph(
				offset,
				p_start,
				p_end,
				self._getTextRange,
				story_len,
			)
		except Exception:
			return (p_start, p_end)

	def getTextWithFields(self, formatConfig=None):
		fields = super().getTextWithFields(formatConfig)
		try:
			if formatConfig is not None:
				report_page = formatConfig.get("reportPage", False)
				report_align = formatConfig.get("reportAlignment", False)
				report_indent = formatConfig.get("reportParagraphIndentation", False)
				report_tables = formatConfig.get("reportTables", False)
			else:
				doc_fmt = config.conf["documentFormatting"]
				report_page = doc_fmt.get("reportPage", False)
				report_align = doc_fmt.get("reportAlignment", False)
				report_indent = doc_fmt.get("reportParagraphIndentation", False)
				report_tables = doc_fmt.get("reportTables", True)
		except Exception:
			report_page = False
			report_align = False
			report_indent = False
			report_tables = False

		if report_page or report_align or report_indent:
			extra = {}
			if report_page:
				try:
					page_num = self.obj._getPageNumberForTextInfo(self)
					if page_num is not None:
						extra["page-number"] = str(page_num)
				except Exception:
					pass

			attrs = None
			if report_align or report_indent:
				try:
					attrs = self.obj._getTextAttributesAtOffset(self.bookmark.startOffset)
				except Exception:
					attrs = None

			if report_align and _JAB_ALIGN_TO_NVDA:
				align_code = getattr(attrs, "alignment", None) if attrs is not None else None
				if align_code not in _JAB_ALIGN_TO_NVDA:
					try:
						align_code = self.obj._getAlignmentAtOffset(self.bookmark.startOffset)
					except Exception:
						align_code = None
				if align_code in _JAB_ALIGN_TO_NVDA:
					extra["text-align"] = _JAB_ALIGN_TO_NVDA[align_code]

			if report_indent and attrs is not None:
				use_metric = _get_setting("useMetricMeasurements", True)
				for jab_attr, field_key in (
					("firstLineIndent", "first-line-indent"),
					("leftIndent", "left-indent"),
					("rightIndent", "right-indent"),
				):
					val = getattr(attrs, jab_attr, None)
					if isinstance(val, (int, float)) and val > 0:
						if use_metric:
							extra[field_key] = f"{_format_cm_tr(_pt_to_cm(val))} cm"
						else:
							extra[field_key] = f"{_format_cm_tr(val)} punto"

			if extra:
				has_format_change = False
				for item in fields:
					if (
						isinstance(item, textInfos.FieldCommand)
						and item.command == "formatChange"
						and isinstance(item.field, dict)
					):
						item.field.update(extra)
						has_format_change = True

				if not has_format_change:
					fields.insert(
						0,
						textInfos.FieldCommand("formatChange", textInfos.FormatField(extra)),
					)

		if report_tables and hasattr(self.obj, "_getTableContextAtOffset"):
			try:
				s_off = self.bookmark.startOffset
				e_off = self.bookmark.endOffset
				check_end = max(s_off, e_off - 1)
				tbl_ctx = self.obj._getTableContextAtOffset(s_off)
				if tbl_ctx is not None:
					tbl, ri, ci = tbl_ctx
					cell = tbl["rows"][ri][ci]
					if cell["start"] <= check_end < cell["end"] or (
						s_off == e_off and s_off == cell["start"]
					):
						tbl_field = textInfos.ControlField(
							{
								"role": controlTypes.Role.TABLE,
								"table-id": tbl["table_id"],
								"table-rowcount": tbl["row_count"],
								"table-columncount": tbl["col_count"],
							}
						)
						cell_field = textInfos.ControlField(
							{
								"role": controlTypes.Role.TABLECELL,
								"table-id": tbl["table_id"],
								"table-rownumber": ri + 1,
								"table-columnnumber": ci + 1,
							}
						)
						fields = [
							textInfos.FieldCommand("controlStart", tbl_field),
							textInfos.FieldCommand("controlStart", cell_field),
							*fields,
							textInfos.FieldCommand("controlEnd", None),
							textInfos.FieldCommand("controlEnd", None),
						]
			except Exception as e:
				logHandler.log.debug(f"UYAP tablo alanı ekleme hatası: {e!r}")

		return fields

	def _get_locationText(self):
		if not _get_setting("useMetricMeasurements", True):
			return super()._get_locationText()
		try:
			pt = self.obj._getPointForTextInfo(self)
			if pt is not None:
				cm = self.obj._pixelToPageCm(pt[0], pt[1])
				if cm is not None:
					return _format_page_position_tr(cm[0], cm[1])
		except Exception as e:
			logHandler.log.debug(f"UYAP locationText hesaplama hatası: {e!r}")
		return super()._get_locationText()


class UyapDocumentEditor(NVDAObject):
	"""UYAP Doküman Editörü çok satırlı metin alanı için özel davranışlar."""

	TextInfo = UyapJABTextInfo

	def _getPointForTextInfo(self, ti):
		"""Verilen TextInfo için ekrandaki (x, y, height) konumunu döndürür."""
		if ti is None:
			return None

		try:
			pt = ti.pointAtStart
			if pt is not None and pt.x > -10000 and pt.y > _MIN_VALID_Y:
				height = 14
				try:
					rects = ti.boundingRects
					if rects and rects[0].height > 0:
						height = rects[0].height
				except Exception:
					pass
				return (pt.x, pt.y, height)
		except (LookupError, NotImplementedError):
			pass
		except Exception:
			pass

		try:
			prev = ti.copy()
			if prev.move(textInfos.UNIT_CHARACTER, -1) != 0:
				prev.expand(textInfos.UNIT_CHARACTER)
				rects = None
				try:
					rects = prev.boundingRects
				except Exception:
					rects = None

				if not rects:
					try:
						loc = prev.location
						self_loc = getattr(self, "location", None)
						if loc is not None and loc != self_loc:
							rects = [loc]
					except Exception:
						rects = None

				valid_rect = None
				for r in rects or ():
					if (
						r is not None
						and r.left > -10000
						and r.top > _MIN_VALID_Y
						and (r.width > 0 or r.height > 0)
					):
						valid_rect = r

				if valid_rect is not None:
					h = valid_rect.height if valid_rect.height > 0 else 14
					try:
						prev_text = prev.text
					except Exception:
						prev_text = ""
					if prev_text in ("\n", "\r"):
						return (valid_rect.left, valid_rect.top + h, h)
					return (
						valid_rect.left + max(0, valid_rect.width - 1),
						valid_rect.top,
						h,
					)
		except Exception:
			pass

		return None

	def _getCharRectFast(self, offset):
		"""Verilen karakter ofseti için ekrandaki (x, y, w, h) kutusunu döndürür."""
		jc = getattr(self, "jabContext", None)
		if jc is not None and hasattr(jc, "getAccessibleTextRect"):
			try:
				r = jc.getAccessibleTextRect(offset)
				if (
					r is not None
					and r.x > -10000
					and r.y > _MIN_VALID_Y
					and (r.width > 0 or r.height > 0)
				):
					return (r.x, r.y, r.width, r.height)
			except Exception:
				pass
		try:
			ti = self.makeTextInfo(textInfos.offsets.Offsets(offset, offset))
		except Exception:
			return None
		pt = self._getPointForTextInfo(ti)
		if pt is not None:
			return (pt[0], pt[1], 1, pt[2])
		return None

	def _getVisualLineOffsetsInParagraph(
		self,
		offset,
		p_start,
		p_end,
		get_range_fn=None,
		story_len=None,
	):
		"""Paragraf içindeki görsel satır sınırlarını karakter Y koordinatlarıyla hesaplar."""
		def _get_y(off):
			rect = self._getCharRectFast(off)
			return rect[1] if rect is not None else None

		return _find_visual_line_bounds(_get_y, offset, p_start, p_end)

	def _getTableContextAtOffset(self, offset):
		"""Verilen karakter ofseti tablo içindeyse (tablo_bilgisi, satır_indisi, sütun_indisi) döndürür."""
		try:
			ti_caret = self.makeTextInfo(textInfos.offsets.Offsets(offset, offset))
			story_len = ti_caret._getStoryLength()
		except Exception:
			return None
		if story_len <= 0:
			return None

		offset = max(0, min(int(offset), max(0, story_len - 1)))
		doc_loc = getattr(self, "location", None)
		doc_height = doc_loc.height if doc_loc is not None else 0
		now = time.monotonic()

		tbl_cache = getattr(self, "_tableCache", None)
		if (
			tbl_cache is not None
			and tbl_cache[0] == story_len
			and tbl_cache[1] == doc_height
			and (now - tbl_cache[2]) < 2.0
		):
			tbl = tbl_cache[3]
			if tbl is not None and tbl["start"] <= offset < tbl["end"]:
				for ri, row in enumerate(tbl["rows"]):
					for ci, cell in enumerate(row):
						if cell["start"] <= offset < cell["end"]:
							return (tbl, ri, ci)

		try:
			p_start, p_end = _find_paragraph_offsets(
				ti_caret._getTextRange,
				story_len,
				offset,
			)
		except Exception:
			return None

		non_tbl = getattr(self, "_nonTableCache", None)
		if (
			non_tbl is not None
			and non_tbl[0] == story_len
			and non_tbl[1] == doc_height
			and non_tbl[2] == p_start
			and non_tbl[3] == p_end
			and (now - non_tbl[4]) < 2.0
		):
			return None

		# Fast O(1) table-likelihood precheck before scanning neighbors
		jc = getattr(self, "jabContext", None)
		likely_table = False
		if jc is not None and hasattr(jc, "getAccessibleTextLineBounds"):
			try:
				lb_s, lb_e = jc.getAccessibleTextLineBounds(p_start)
				if lb_e >= lb_s and (lb_s < p_start or (lb_e + 1) > p_end):
					likely_table = True
			except Exception:
				pass
			if not likely_table and p_start > 0:
				try:
					prev_ps, _ = _find_paragraph_offsets(
						ti_caret._getTextRange,
						story_len,
						p_start - 1,
					)
					prev_lb_s, prev_lb_e = jc.getAccessibleTextLineBounds(p_start - 1)
					if prev_lb_e >= prev_lb_s and (
						prev_lb_s < prev_ps or (prev_lb_e + 1) > p_start
					):
						likely_table = True
				except Exception:
					pass

		if not likely_table and p_end < story_len:
			r_cur = self._getCharRectFast(p_start)
			r_nxt = self._getCharRectFast(p_end)
			if r_cur is not None and r_nxt is not None and r_nxt[0] > r_cur[0] + 20 and r_nxt[1] <= r_cur[1] + 6:
				likely_table = True

		if not likely_table:
			self._nonTableCache = (story_len, doc_height, p_start, p_end, now)
			return None

		win_start = max(0, p_start - 6000)
		win_end = min(story_len, p_end + 6000)
		if win_start > 0:
			win_start, _ = _find_paragraph_offsets(ti_caret._getTextRange, story_len, win_start)
		if win_end < story_len:
			_, win_end = _find_paragraph_offsets(ti_caret._getTextRange, story_len, win_end)

		try:
			win_text = ti_caret._getTextRange(win_start, win_end) or ""
		except Exception:
			return None

		raw_paras = []
		pos = 0
		n_win = len(win_text)
		while pos < n_win:
			nl = win_text.find("\n", pos)
			if nl == -1:
				end_pos = n_win
			else:
				end_pos = nl + 1
			abs_s = win_start + pos
			abs_e = win_start + end_pos
			if abs_e > abs_s:
				raw_paras.append((abs_s, abs_e))
			pos = end_pos

		if len(raw_paras) < 2:
			self._nonTableCache = (story_len, doc_height, p_start, p_end, now)
			return None

		anchor_raw_idx = None
		for idx, (ps, pe) in enumerate(raw_paras):
			if ps <= offset < pe:
				anchor_raw_idx = idx
				break
		if anchor_raw_idx is None:
			return None

		lo_raw = max(0, anchor_raw_idx - 100)
		hi_raw = min(len(raw_paras), anchor_raw_idx + 100)

		para_items = []
		rel_anchor = anchor_raw_idx - lo_raw
		for ps, pe in raw_paras[lo_raw:hi_raw]:
			r_start = self._getCharRectFast(ps)
			last_probe = pe - 2 if (pe - ps >= 2) else ps
			r_end = r_start if last_probe <= ps else self._getCharRectFast(last_probe)
			para_items.append(
				{
					"start": ps,
					"end": pe,
					"x": r_start[0] if r_start is not None else None,
					"y": r_start[1] if r_start is not None else None,
					"end_y": r_end[1] if r_end is not None else (r_start[1] if r_start is not None else None),
					"h": r_start[3] if r_start is not None else 20,
				}
			)

		res = _parse_table_at_paragraph(para_items, rel_anchor)
		if res is None:
			self._nonTableCache = (story_len, doc_height, p_start, p_end, now)
			return None

		tbl, ri, ci = res
		self._tableCache = (story_len, doc_height, now, tbl)
		self._nonTableCache = None
		return (tbl, ri, ci)

	def _moveTableCell(self, row_delta, col_delta):
		"""Tablo hücreleri arasında Ctrl+Alt+Ok yön tuşlarıyla gezinir."""
		self._selectionAnchor = None
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
			cur_offset = ti.bookmark.startOffset
		except Exception as e:
			logHandler.log.warning(f"UYAP tablo imleç konumu alınamadı: {e!r}")
			return

		ctx = self._getTableContextAtOffset(cur_offset)
		if ctx is None:
			ui.message("Tabloda değil")
			return

		tbl, ri, ci = ctx
		target_r = ri + row_delta
		target_c = ci + col_delta
		if target_r < 0 or target_r >= tbl["row_count"]:
			ui.message("Tablo kenarı")
			return
		target_row = tbl["rows"][target_r]
		if target_c < 0 or target_c >= len(target_row):
			ui.message("Tablo kenarı")
			return

		cell = target_row[target_c]
		target_off = cell["start"]
		try:
			target_ti = self.makeTextInfo(textInfos.offsets.Offsets(target_off, target_off))
		except Exception as e:
			logHandler.log.warning(f"UYAP hedef hücre TextInfo oluşturulamadı: {e!r}")
			return

		if target_off != cur_offset:
			moved = False
			try:
				target_ti.updateCaret()
				moved = True
			except NotImplementedError:
				pass
			except Exception as e:
				logHandler.log.debug(f"UYAP tablo updateCaret hatası: {e!r}")

			if not moved:
				jc = getattr(self, "jabContext", None)
				if jc is not None and hasattr(jc, "selectTextRange"):
					try:
						jc.selectTextRange(target_off, target_off)
						moved = True
					except Exception as e:
						logHandler.log.warning(f"UYAP tablo selectTextRange hatası: {e!r}")

			if not moved:
				logHandler.log.warning("UYAP tablo gezinmesinde imleç taşınamadı.")

		try:
			review.handleCaretMove(target_ti)
		except Exception:
			pass

		try:
			speak_ti = self.makeTextInfo(
				textInfos.offsets.Offsets(cell["start"], cell["end"])
			)
			speech.speakTextInfo(speak_ti, reason=controlTypes.OutputReason.CARET)
		except Exception as e:
			logHandler.log.warning(f"UYAP tablo hücresi seslendirilemedi: {e!r}")

		try:
			braille.handler.handleCaretMove(self)
		except Exception:
			pass

	def _reportAfterTab(self, prev_cell_key=None):
		"""Tab sonrası yeni hücreye geçildiyse hücreyi, aksi halde santimetre konumunu bildirir."""
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
			cur_off = ti.bookmark.startOffset
		except Exception:
			self._reportCaretPosition()
			return

		ctx = self._getTableContextAtOffset(cur_off)
		if ctx is not None:
			tbl, ri, ci = ctx
			cell_key = (tbl["table_id"], ri, ci)
			if cell_key != prev_cell_key:
				cell = tbl["rows"][ri][ci]
				try:
					speak_ti = self.makeTextInfo(
						textInfos.offsets.Offsets(cell["start"], cell["end"])
					)
					speech.speakTextInfo(speak_ti, reason=controlTypes.OutputReason.CARET)
				except Exception:
					pass
				try:
					braille.handler.handleCaretMove(self)
				except Exception:
					pass
				return

		self._reportCaretPosition()

	def _getCaretPoint(self):
		"""İmlecin ekrandaki (x, y, height) konumunu döndürür veya None döner."""
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
		except Exception:
			return None
		return self._getPointForTextInfo(ti)

	def _getPageMetrics(self, doc_height):
		"""Toplam sayfa sayısı ve kâğıt boyutlarını kısa süreli önbellekten döndürür."""
		now = time.monotonic()
		cache = getattr(self, "_pageMetricsCache", None)
		if (
			cache is not None
			and cache[0] == doc_height
			and (now - cache[1]) < 5.0
		):
			return (cache[2], cache[3], cache[4])
		am = getattr(self, "appModule", None)
		if am is not None and hasattr(am, "getPageLayoutInfo"):
			total_pages, paper_w_cm, paper_h_cm = am.getPageLayoutInfo()
		else:
			total_pages, paper_w_cm, paper_h_cm = (1, 21.0, 29.7)
		self._pageMetricsCache = (
			doc_height,
			now,
			total_pages,
			paper_w_cm,
			paper_h_cm,
		)
		return (total_pages, paper_w_cm, paper_h_cm)

	def _getPageNumberForTextInfo(self, ti):
		"""Verilen TextInfo'nun bulunduğu 1 tabanlı sayfa numarasını döndürür."""
		doc_loc = getattr(self, "location", None)
		if (
			doc_loc is None
			or doc_loc.left <= -10000
			or doc_loc.top <= _MIN_VALID_Y
			or doc_loc.height <= 0
		):
			return None
		total_pages, _, _ = self._getPageMetrics(doc_loc.height)
		if total_pages <= 1:
			return 1
		pt = self._getPointForTextInfo(ti)
		if pt is not None:
			return _compute_page_number(pt[1], doc_loc.top, doc_loc.height, total_pages)
		am = getattr(self, "appModule", None)
		if am is not None and hasattr(am, "getCurrentPageNumber"):
			return am.getCurrentPageNumber()
		return None

	def _pixelToPageCm(self, x, y):
		"""Ekran piksel koordinatını aktif sayfaya göre (sol_cm, ust_cm) döndürür."""
		doc_loc = getattr(self, "location", None)
		if (
			doc_loc is None
			or doc_loc.left <= -10000
			or doc_loc.width <= 0
			or doc_loc.height <= 0
		):
			return None

		total_pages, paper_w_cm, paper_h_cm = self._getPageMetrics(doc_loc.height)

		return _compute_page_cm(
			x,
			y,
			doc_loc.left,
			doc_loc.top,
			doc_loc.width,
			doc_loc.height,
			total_pages,
			paper_w_cm,
			paper_h_cm,
		)

	def _getTextAttributesAtOffset(self, offset):
		"""Belirtilen karakter dizinindeki JAB metin niteliklerini döndürür."""
		jc = getattr(self, "jabContext", None)
		if jc is None or not hasattr(jc, "getTextAttributesInRange"):
			return None
		try:
			res = jc.getTextAttributesInRange(offset, offset)
		except Exception:
			return None
		if isinstance(res, tuple):
			return res[0] if res else None
		return res

	def _getActiveOffsetAndHasSelection(self):
		"""Seçim başlangıç konumunu ve seçim olup olmadığını döndürür."""
		try:
			sel = self.makeTextInfo(textInfos.POSITION_SELECTION)
			start = sel.bookmark.startOffset
			end = sel.bookmark.endOffset
			return (start, start < end)
		except Exception:
			pass
		try:
			caret = self.makeTextInfo(textInfos.POSITION_CARET)
			return (caret.bookmark.startOffset, False)
		except Exception:
			return (0, False)

	def _getAlignmentAtOffset(self, offset):
		"""Belirtilen konumdaki paragraf hizalama kodunu (0..3) döndürür."""
		attrs = self._getTextAttributesAtOffset(offset)
		align = getattr(attrs, "alignment", None) if attrs is not None else None
		if align in _JAB_ALIGN_TO_TR:
			return align
		am = getattr(self, "appModule", None)
		if am is not None and hasattr(am, "getToolbarAlignment"):
			return am.getToolbarAlignment()
		return None

	def _scheduleActionAnnouncement(self, callback, delay_ms=90):
		"""Önceki bekleyen eylem zamanlayıcısını iptal edip yenisini planlar."""
		timer = getattr(self, "_actionTimer", None)
		if timer is not None:
			try:
				if hasattr(timer, "Stop"):
					timer.Stop()
				elif hasattr(timer, "stop"):
					timer.stop()
			except Exception:
				pass
		self._actionTimer = core.callLater(delay_ms, callback)

	def _announceFontToggle(self, toggle_index, attr_name, label_tr):
		if api.getFocusObject() != self:
			return
		offset, has_selection = self._getActiveOffsetAndHasSelection()
		state = None
		if has_selection:
			attrs = self._getTextAttributesAtOffset(offset)
			if attrs is not None and hasattr(attrs, attr_name):
				state = bool(getattr(attrs, attr_name))
		if state is None:
			am = getattr(self, "appModule", None)
			if am is not None and hasattr(am, "getFontToggleState"):
				state = am.getFontToggleState(toggle_index)
		if state is None:
			attrs = self._getTextAttributesAtOffset(offset)
			if attrs is not None and hasattr(attrs, attr_name):
				state = bool(getattr(attrs, attr_name))
		if state is not None:
			ui.message(f"{label_tr} {'açık' if state else 'kapalı'}")

	def _announceFontSize(self):
		if api.getFocusObject() != self:
			return
		offset, has_selection = self._getActiveOffsetAndHasSelection()
		size = None
		if has_selection:
			attrs = self._getTextAttributesAtOffset(offset)
			val = getattr(attrs, "fontSize", None) if attrs is not None else None
			if val is not None and val > 0:
				size = val
		if size is None:
			am = getattr(self, "appModule", None)
			if am is not None and hasattr(am, "getToolbarFontSize"):
				size = am.getToolbarFontSize()
		if size is None:
			attrs = self._getTextAttributesAtOffset(offset)
			val = getattr(attrs, "fontSize", None) if attrs is not None else None
			if val is not None and val > 0:
				size = val
		if size is not None:
			ui.message(f"{size} punto")

	def _announceCaseMode(self, start, end, before_text):
		if api.getFocusObject() != self:
			return
		after_text = ""
		try:
			if end > start:
				ti = self.makeTextInfo(textInfos.offsets.Offsets(start, end))
				after_text = ti.text or ""
			else:
				sel = self.makeTextInfo(textInfos.POSITION_SELECTION)
				after_text = sel.text or ""
		except Exception:
			pass

		mode = _classify_case_mode(after_text)
		if after_text != before_text and mode is not None:
			ui.message(mode)
		elif not after_text.strip():
			ui.message("harf modu değiştirmek için metin seçin")

	def _announceIndent(self, attr_name, label_tr, fallback_msg):
		if api.getFocusObject() != self:
			return
		offset, _ = self._getActiveOffsetAndHasSelection()
		attrs = self._getTextAttributesAtOffset(offset)
		val = getattr(attrs, attr_name, None) if attrs is not None else None
		if val is not None and val > 0:
			if _get_setting("useMetricMeasurements", True):
				ui.message(f"{label_tr} {_format_cm_tr(_pt_to_cm(val))} cm")
			else:
				ui.message(f"{label_tr} {_format_cm_tr(val)} punto")
		else:
			ui.message(fallback_msg)

	def _announceSave(self, was_dirty):
		if api.getFocusObject() != self:
			return
		try:
			fg = api.getForegroundObject()
			fg_name = (getattr(fg, "name", None) or "") if fg is not None else ""
		except Exception:
			fg_name = ""
		if was_dirty and "(*)" not in fg_name:
			ui.message("kaydedildi")

	def _announceAlignment(self, expected_code):
		if api.getFocusObject() != self:
			return
		offset, _ = self._getActiveOffsetAndHasSelection()
		actual = self._getAlignmentAtOffset(offset)
		code = actual if actual in _JAB_ALIGN_TO_TR else expected_code
		ui.message(_JAB_ALIGN_TO_TR[code])

	def _applyAlignment(self, align_code):
		am = getattr(self, "appModule", None)
		btns = (
			am.getAlignmentButtons()
			if am is not None and hasattr(am, "getAlignmentButtons")
			else None
		)
		if not btns or not (0 <= align_code < len(btns)):
			ui.message("hizalama düğmesi bulunamadı")
			return
		try:
			btns[align_code].doAction()
		except Exception as e:
			logHandler.log.warning(f"UYAP hizalama eylemi başarısız: {e!r}")
			return
		self._scheduleActionAnnouncement(
			lambda: self._announceAlignment(align_code),
			delay_ms=90,
		)

	def _reportCaretPosition(self):
		if api.getFocusObject() != self:
			return
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
		except Exception as e:
			logHandler.log.debug(f"UYAP Tab konum okunamadı: {e!r}")
			return

		pt = self._getPointForTextInfo(ti)
		if pt is None:
			logHandler.log.debug("UYAP Tab sonrası imleç koordinatı alınamadı.")
			return

		if _get_setting("useMetricMeasurements", True):
			cm = self._pixelToPageCm(pt[0], pt[1])
			if cm is not None:
				ui.message(_format_left_position_tr(cm[0]))
				return

		pct = 0
		try:
			offset = ti.bookmark.startOffset
			all_ti = self.makeTextInfo(textInfos.POSITION_ALL)
			total = all_ti.bookmark.endOffset
			if total > 0:
				pct = round((offset / total) * 100)
		except Exception:
			pass

		ui.message(f"%{pct}, {pt[0]}, {pt[1]} konumunda")

	def _moveToParagraph(self, direction):
		"""Word benzeri paragraf gezinmesi yapar ve hedef paragrafı okur."""
		self._selectionAnchor = None
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
			cur_offset = ti.bookmark.startOffset
			story_len = ti._getStoryLength()
		except Exception as e:
			logHandler.log.warning(f"UYAP paragraf konumu alınamadı: {e!r}")
			return

		if direction > 0:
			target = _compute_next_paragraph_target(
				ti._getTextRange,
				story_len,
				cur_offset,
			)
		else:
			target = _compute_prev_paragraph_target(
				ti._getTextRange,
				story_len,
				cur_offset,
			)

		try:
			target_ti = self.makeTextInfo(textInfos.offsets.Offsets(target, target))
		except Exception as e:
			logHandler.log.warning(f"UYAP hedef paragraf TextInfo oluşturulamadı: {e!r}")
			return

		if target != cur_offset:
			moved = False
			try:
				target_ti.updateCaret()
				moved = True
			except NotImplementedError:
				pass
			except Exception as e:
				logHandler.log.debug(f"UYAP updateCaret hatası: {e!r}")

			if not moved:
				jc = getattr(self, "jabContext", None)
				if jc is not None and hasattr(jc, "selectTextRange"):
					try:
						jc.selectTextRange(target, target)
						moved = True
					except Exception as e:
						logHandler.log.warning(f"UYAP selectTextRange hatası: {e!r}")

			if not moved:
				logHandler.log.warning("UYAP paragraf gezinmesinde imleç taşınamadı.")

		try:
			review.handleCaretMove(target_ti)
		except Exception:
			pass

		try:
			speak_ti = target_ti.copy()
			speak_ti.expand(textInfos.UNIT_PARAGRAPH)
			speech.speakTextInfo(
				speak_ti,
				unit=textInfos.UNIT_PARAGRAPH,
				reason=controlTypes.OutputReason.CARET,
			)
		except Exception as e:
			logHandler.log.warning(f"UYAP paragraf seslendirilemedi: {e!r}")

		try:
			braille.handler.handleCaretMove(self)
		except Exception:
			pass

	def _moveToPage(self, direction):
		"""Word benzeri Ctrl+PageUp/PageDown ile önceki veya sonraki sayfanın başına gider."""
		self._selectionAnchor = None
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
			cur_offset = ti.bookmark.startOffset
			story_len = ti._getStoryLength()
		except Exception as e:
			logHandler.log.warning(f"UYAP sayfa gezinmesinde imleç konumu alınamadı: {e!r}")
			return

		doc_loc = getattr(self, "location", None)
		if (
			doc_loc is None
			or doc_loc.height <= 0
			or doc_loc.left <= -10000
			or doc_loc.top <= _MIN_VALID_Y
		):
			logHandler.log.warning("UYAP sayfa gezinmesi için belge konumu geçersiz.")
			return

		self._pageMetricsCache = None
		total_pages, _, _ = self._getPageMetrics(doc_loc.height)
		total_pages = max(1, int(total_pages))

		cur_page = self._getPageNumberForTextInfo(ti)
		if cur_page is None:
			am = getattr(self, "appModule", None)
			if am is not None and hasattr(am, "getCurrentPageNumber"):
				cur_page = am.getCurrentPageNumber()
		if cur_page is None:
			cur_page = 1
		cur_page = max(1, min(total_pages, int(cur_page)))

		def _page_at(off):
			try:
				off_ti = self.makeTextInfo(textInfos.offsets.Offsets(off, off))
			except Exception:
				return None
			pt = self._getPointForTextInfo(off_ti)
			if pt is None:
				return None
			return _compute_page_number(pt[1], doc_loc.top, doc_loc.height, total_pages)

		target_offset = None
		if direction > 0:
			if cur_page >= total_pages:
				ui.message(f"Son sayfa, sayfa {cur_page} / {total_pages}")
				return
			target_page = cur_page + 1
			target_offset = _find_page_start_offset(
				_page_at,
				story_len,
				target_page,
				search_lo=cur_offset,
				search_hi=story_len,
			)
			if target_offset is None and target_page == total_pages:
				target_offset = story_len
		else:
			if cur_page <= 1:
				if cur_offset <= 0:
					ui.message(f"İlk sayfa, sayfa 1 / {total_pages}")
					return
				target_page = 1
				target_offset = 0
			else:
				target_page = cur_page - 1
				if target_page == 1:
					target_offset = 0
				else:
					target_offset = _find_page_start_offset(
						_page_at,
						story_len,
						target_page,
						search_lo=0,
						search_hi=cur_offset,
					)

		if target_offset is None:
			logHandler.log.warning(
				f"UYAP sayfa gezinmesinde hedef sayfa başlangıcı bulunamadı: {target_page}"
			)
			return

		try:
			target_ti = self.makeTextInfo(
				textInfos.offsets.Offsets(target_offset, target_offset)
			)
		except Exception as e:
			logHandler.log.warning(f"UYAP hedef sayfa TextInfo oluşturulamadı: {e!r}")
			return

		if target_offset != cur_offset:
			moved = False
			try:
				target_ti.updateCaret()
				moved = True
			except NotImplementedError:
				pass
			except Exception as e:
				logHandler.log.debug(f"UYAP sayfa updateCaret hatası: {e!r}")

			if not moved:
				jc = getattr(self, "jabContext", None)
				if jc is not None and hasattr(jc, "selectTextRange"):
					try:
						jc.selectTextRange(target_offset, target_offset)
						moved = True
					except Exception as e:
						logHandler.log.warning(f"UYAP sayfa selectTextRange hatası: {e!r}")

			if not moved:
				logHandler.log.warning("UYAP sayfa gezinmesinde imleç taşınamadı.")

		try:
			review.handleCaretMove(target_ti)
		except Exception:
			pass

		try:
			speak_ti = target_ti.copy()
			speak_ti.expand(textInfos.UNIT_LINE)
			speech.speakTextInfo(
				speak_ti,
				unit=textInfos.UNIT_LINE,
				reason=controlTypes.OutputReason.CARET,
			)
		except Exception as e:
			logHandler.log.warning(f"UYAP hedef sayfa ilk satırı seslendirilemedi: {e!r}")

		try:
			braille.handler.handleCaretMove(self)
		except Exception:
			pass

	def _selectByParagraph(self, direction):
		"""Word benzeri paragraf paragraf metin seçimi yapar ve değişikliği seslendirir."""
		try:
			old_sel = self.makeTextInfo(textInfos.POSITION_SELECTION)
			caret_ti = self.makeTextInfo(textInfos.POSITION_CARET)
			sel_start = old_sel.bookmark.startOffset
			sel_end = old_sel.bookmark.endOffset
			caret_offset = caret_ti.bookmark.startOffset
			story_len = caret_ti._getStoryLength()
		except Exception as e:
			logHandler.log.warning(f"UYAP paragraf seçim bilgisi alınamadı: {e!r}")
			return

		new_start, new_end, new_anchor = _compute_paragraph_selection_step(
			caret_ti._getTextRange,
			story_len,
			sel_start,
			sel_end,
			caret_offset,
			getattr(self, "_selectionAnchor", None),
			direction,
		)
		self._selectionAnchor = new_anchor

		if (new_start, new_end) == (sel_start, sel_end):
			return

		try:
			new_sel = self.makeTextInfo(textInfos.offsets.Offsets(new_start, new_end))
		except Exception as e:
			logHandler.log.warning(f"UYAP hedef seçim TextInfo oluşturulamadı: {e!r}")
			return

		updated = False
		try:
			new_sel.updateSelection()
			updated = True
		except NotImplementedError:
			pass
		except Exception as e:
			logHandler.log.debug(f"UYAP updateSelection hatası: {e!r}")

		if not updated:
			jc = getattr(self, "jabContext", None)
			if jc is not None and hasattr(jc, "selectTextRange"):
				try:
					jc.selectTextRange(new_start, new_end)
					updated = True
				except Exception as e:
					logHandler.log.warning(f"UYAP selectTextRange hatası: {e!r}")

		if not updated:
			logHandler.log.warning("UYAP paragraf seçimi uygulanamadı.")
			return

		try:
			review.handleCaretMove(new_sel)
		except Exception:
			pass

		try:
			speech.speakSelectionChange(old_sel, new_sel)
		except Exception as e:
			logHandler.log.warning(f"UYAP seçim değişikliği seslendirilemedi: {e!r}")

		try:
			braille.handler.handleCaretMove(self)
		except Exception:
			pass

	def _sendUyapFontSizeKey(self, direction):
		"""UYAP'ın kendi Ctrl+Shift+Yukarı/Aşağı yazı boyutu kısayolunu iletir."""
		key_name = "control+shift+upArrow" if direction > 0 else "control+shift+downArrow"
		try:
			keyboardHandler.KeyboardInputGesture.fromName(key_name).send()
		except Exception as e:
			logHandler.log.warning(
				f"UYAP yazı boyutu kısayolu gönderilemedi ({key_name}): {e!r}"
			)
			return
		self._scheduleActionAnnouncement(self._announceFontSize, delay_ms=100)

	def _clickWhenModifiersReleased(self, x, y, attempts_left=12):
		for vk in (winUser.VK_SHIFT, winUser.VK_CONTROL, winUser.VK_MENU):
			try:
				if winUser.getKeyState(vk) & 0x8000:
					if attempts_left > 0:
						core.callLater(
							40,
							self._clickWhenModifiersReleased,
							x,
							y,
							attempts_left - 1,
						)
						return
					break
			except Exception:
				pass
		try:
			winUser.setCursorPos(int(x), int(y))
			mouseHandler.doSecondaryClick(releaseDelay=0.05)
		except Exception as e:
			logHandler.log.warning(f"UYAP bağlam menüsü açılamadı: {e!r}")

	@script(
		gestures=["kb:tab", "kb:shift+tab"],
		description="Sekme ekler veya tablo hücresi değiştirir ve yeni hücreyi/konumu bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_tab(self, gesture):
		prev_cell_key = None
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
			ctx = self._getTableContextAtOffset(ti.bookmark.startOffset)
			if ctx is not None:
				prev_cell_key = (ctx[0]["table_id"], ctx[1], ctx[2])
		except Exception:
			prev_cell_key = None

		gesture.send()
		timer = getattr(self, "_tabTimer", None)
		if timer is not None:
			try:
				if hasattr(timer, "Stop"):
					timer.Stop()
				elif hasattr(timer, "stop"):
					timer.stop()
			except Exception:
				pass
		self._tabTimer = core.callLater(80, lambda: self._reportAfterTab(prev_cell_key))

	@script(
		gesture="kb:control+alt+rightArrow",
		description="Tabloda bir sonraki sütuna gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_tableNextColumn(self, gesture):
		self._moveTableCell(0, 1)

	@script(
		gesture="kb:control+alt+leftArrow",
		description="Tabloda bir önceki sütuna gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_tablePreviousColumn(self, gesture):
		self._moveTableCell(0, -1)

	@script(
		gesture="kb:control+alt+downArrow",
		description="Tabloda bir sonraki satıra gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_tableNextRow(self, gesture):
		self._moveTableCell(1, 0)

	@script(
		gesture="kb:control+alt+upArrow",
		description="Tabloda bir önceki satıra gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_tablePreviousRow(self, gesture):
		self._moveTableCell(-1, 0)

	@script(
		gesture="kb:control+downArrow",
		description="Sonraki paragrafa gider ve paragrafı okur",
		category=_SCRIPT_CATEGORY,
	)
	def script_nextParagraph(self, gesture):
		if _get_setting("enableParagraphNavigation", True):
			self._moveToParagraph(1)
		else:
			gesture.send()

	@script(
		gesture="kb:control+upArrow",
		description="Paragraf başına veya önceki paragrafa gider ve paragrafı okur",
		category=_SCRIPT_CATEGORY,
	)
	def script_previousParagraph(self, gesture):
		if _get_setting("enableParagraphNavigation", True):
			self._moveToParagraph(-1)
		else:
			gesture.send()

	@script(
		gesture="kb:control+pageDown",
		description="Sonraki sayfanın başına gider ve ilk satırı okur",
		category=_SCRIPT_CATEGORY,
	)
	def script_nextPage(self, gesture):
		self._moveToPage(1)

	@script(
		gesture="kb:control+pageUp",
		description="Önceki sayfanın başına gider ve ilk satırı okur",
		category=_SCRIPT_CATEGORY,
	)
	def script_previousPage(self, gesture):
		self._moveToPage(-1)

	@script(
		gesture="kb:control+k",
		description="Kalın biçimini değiştirir ve yeni durumu bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleBold(self, gesture):
		gesture.send()
		self._scheduleActionAnnouncement(
			lambda: self._announceFontToggle(0, "bold", "kalın"),
		)

	@script(
		gesture="kb:control+t",
		description="İtalik biçimini değiştirir ve yeni durumu bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleItalic(self, gesture):
		gesture.send()
		self._scheduleActionAnnouncement(
			lambda: self._announceFontToggle(1, "italic", "italik"),
		)

	@script(
		gesture="kb:control+shift+a",
		description="Altı çizili biçimini değiştirir ve yeni durumu bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleUnderline(self, gesture):
		gesture.send()
		self._scheduleActionAnnouncement(
			lambda: self._announceFontToggle(2, "underline", "altı çizili"),
		)

	@script(
		gesture="kb:control+shift+upArrow",
		description=(
			"Açıksa önceki paragrafa kadar metni seçer; kapalıysa "
			"yazı tipi boyutunu büyütür"
		),
		category=_SCRIPT_CATEGORY,
	)
	def script_selectPrevParagraphOrIncreaseFontSize(self, gesture):
		if _get_setting("enableParagraphSelection", True):
			self._selectByParagraph(-1)
		else:
			gesture.send()
			self._scheduleActionAnnouncement(self._announceFontSize, delay_ms=100)

	@script(
		gesture="kb:control+shift+downArrow",
		description=(
			"Açıksa sonraki paragrafa kadar metni seçer; kapalıysa "
			"yazı tipi boyutunu küçültür"
		),
		category=_SCRIPT_CATEGORY,
	)
	def script_selectNextParagraphOrDecreaseFontSize(self, gesture):
		if _get_setting("enableParagraphSelection", True):
			self._selectByParagraph(1)
		else:
			gesture.send()
			self._scheduleActionAnnouncement(self._announceFontSize, delay_ms=100)

	@script(
		gestures=["kb:control+shift+<", "kb:control+ü", "kb:control+]", "kb:control+shift+."],
		description="Word uyumlu kısayollarla yazı tipi boyutunu büyütür",
		category=_SCRIPT_CATEGORY,
	)
	def script_wordIncreaseFontSize(self, gesture):
		self._sendUyapFontSizeKey(1)

	@script(
		gestures=["kb:control+<", "kb:control+ğ", "kb:control+[", "kb:control+shift+,"],
		description="Word uyumlu kısayollarla yazı tipi boyutunu küçültür",
		category=_SCRIPT_CATEGORY,
	)
	def script_wordDecreaseFontSize(self, gesture):
		self._sendUyapFontSizeKey(-1)

	@script(
		gesture="kb:shift+f3",
		description="Harf modunu değiştirir ve yeni modu bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_cycleCaseMode(self, gesture):
		start = 0
		end = 0
		before_text = ""
		try:
			sel = self.makeTextInfo(textInfos.POSITION_SELECTION)
			start = sel.bookmark.startOffset
			end = sel.bookmark.endOffset
			before_text = sel.text or ""
			if start == end:
				word_ti = sel.copy()
				word_ti.expand(textInfos.UNIT_WORD)
				start = word_ti.bookmark.startOffset
				end = word_ti.bookmark.endOffset
				before_text = word_ti.text or ""
		except Exception:
			pass
		gesture.send()
		self._scheduleActionAnnouncement(
			lambda: self._announceCaseMode(start, end, before_text),
		)

	@script(
		gesture="kb:control+shift+q",
		description="İlk satır girintisini artırır ve yeni değeri bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_increaseFirstLineIndent(self, gesture):
		gesture.send()
		self._scheduleActionAnnouncement(
			lambda: self._announceIndent(
				"firstLineIndent",
				"ilk satır girintisi",
				"ilk satır girintisi artırıldı",
			),
		)

	@script(
		gesture="kb:control+shift+i",
		description="Asılı girintiyi artırır ve yeni değeri bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_increaseHangingIndent(self, gesture):
		gesture.send()
		self._scheduleActionAnnouncement(
			lambda: self._announceIndent(
				"leftIndent",
				"asılı girinti",
				"asılı girinti artırıldı",
			),
		)

	@script(
		gesture="kb:control+shift+b",
		description="Biçimi kopyalar ve bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_copyFormat(self, gesture):
		gesture.send()
		ui.message("biçim kopyalandı")

	@script(
		gesture="kb:control+w",
		description="Boşluk ve düzenleme işaretlerini açıp kapatır ve bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleWhitespace(self, gesture):
		gesture.send()
		ui.message("boşluk işaretleri değiştirildi")

	@script(
		gesture="kb:control+s",
		description="Belgeyi kaydeder ve kayıt tamamlandığında bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_saveDocument(self, gesture):
		try:
			fg = api.getForegroundObject()
			was_dirty = "(*)" in ((getattr(fg, "name", None) or "") if fg else "")
		except Exception:
			was_dirty = False
		gesture.send()
		self._scheduleActionAnnouncement(
			lambda: self._announceSave(was_dirty),
			delay_ms=150,
		)

	@script(
		gesture="kb:control+l",
		description="Word hizalama etkinken sola hizalar, aksi halde UYAP Ctrl+L kısayolunu iletir",
		category=_SCRIPT_CATEGORY,
	)
	def script_wordAlignLeft(self, gesture):
		if _get_setting("useWordAlignmentShortcuts", True):
			self._applyAlignment(0)
		else:
			gesture.send()

	@script(
		gesture="kb:control+e",
		description="Word hizalama etkinken ortalar, aksi halde UYAP Ctrl+E kısayolunu iletir",
		category=_SCRIPT_CATEGORY,
	)
	def script_wordAlignCenter(self, gesture):
		if _get_setting("useWordAlignmentShortcuts", True):
			self._applyAlignment(1)
		else:
			gesture.send()

	@script(
		gesture="kb:control+r",
		description="Word hizalama etkinken sağa hizalar, aksi halde UYAP Ctrl+R kısayolunu iletir",
		category=_SCRIPT_CATEGORY,
	)
	def script_wordAlignRight(self, gesture):
		if _get_setting("useWordAlignmentShortcuts", True):
			self._applyAlignment(2)
		else:
			gesture.send()

	@script(
		gesture="kb:control+j",
		description="Word hizalama etkinken iki yana yaslar, aksi halde UYAP Ctrl+J kısayolunu iletir",
		category=_SCRIPT_CATEGORY,
	)
	def script_wordAlignJustify(self, gesture):
		if _get_setting("useWordAlignmentShortcuts", True):
			self._applyAlignment(3)
		else:
			gesture.send()

	@script(
		gesture="kb:control+alt+l",
		description="Paragrafı sola hizalar ve bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_alignLeft(self, gesture):
		self._applyAlignment(0)

	@script(
		gesture="kb:control+alt+e",
		description="Paragrafı ortalar ve bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_alignCenter(self, gesture):
		self._applyAlignment(1)

	@script(
		gesture="kb:control+alt+r",
		description="Paragrafı sağa hizalar ve bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_alignRight(self, gesture):
		self._applyAlignment(2)

	@script(
		gesture="kb:control+alt+j",
		description="Paragrafı iki yana yaslar ve bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_alignJustify(self, gesture):
		self._applyAlignment(3)

	def _checkKunyeAlignment(self, show_details=False):
		"""Seçili künye satırlarındaki başlık, iki nokta, devam ve asılı girinti hizalarını kontrol eder."""
		try:
			sel_ti = self.makeTextInfo(textInfos.POSITION_SELECTION)
			sel_start = sel_ti.bookmark.startOffset
			sel_end = sel_ti.bookmark.endOffset
			story_len = sel_ti._getStoryLength()
		except Exception as e:
			logHandler.log.warning(f"UYAP künye hizalama seçimi okunamadı: {e!r}")
			ui.message("Seçili metin bilgisi alınamadı.")
			return

		if sel_start == sel_end or story_len <= 0:
			ui.message("Lütfen önce hizalamasını kontrol etmek istediğiniz künye metnini seçin.")
			return

		cached = getattr(self, "_lastAlignmentCheck", None)
		if (
			show_details
			and cached is not None
			and cached[0] == sel_start
			and cached[1] == sel_end
		):
			if cached[3]:
				ui.browseableMessage(cached[3], title="Künye Hizalama Raporu", isHtml=False)
			else:
				ui.message(cached[2])
			return

		doc_loc = getattr(self, "location", None)
		if (
			doc_loc is None
			or doc_loc.left <= -10000
			or doc_loc.top <= _MIN_VALID_Y
			or doc_loc.width <= 0
			or doc_loc.height <= 0
		):
			ui.message("Belge penceresi konumu alınamadığı için hizalama ölçülemedi.")
			return

		self._pageMetricsCache = None
		total_pages, paper_w_cm, paper_h_cm = self._getPageMetrics(doc_loc.height)

		try:
			raw_sel = sel_ti._getTextRange(sel_start, sel_end)
		except Exception:
			raw_sel = ""
		eff_end = sel_end
		idx_tail = len(raw_sel) - 1
		while eff_end > sel_start and idx_tail >= 0 and raw_sel[idx_tail] in ("\r", "\n"):
			eff_end -= 1
			idx_tail -= 1

		exp_start, _ = _find_paragraph_offsets(sel_ti._getTextRange, story_len, sel_start)
		_, exp_end = _find_paragraph_offsets(
			sel_ti._getTextRange,
			story_len,
			max(exp_start, eff_end - 1),
		)

		try:
			block_text = sel_ti._getTextRange(exp_start, exp_end)
		except Exception as e:
			logHandler.log.warning(f"UYAP künye blok metni okunamadı: {e!r}")
			ui.message("Seçili metin okunamadı.")
			return

		paragraphs = []
		pos = 0
		n_text = len(block_text)
		while pos <= n_text and len(paragraphs) < _KUNYE_MAX_PARAGRAPHS:
			nl = block_text.find("\n", pos)
			if nl == -1:
				end_pos = n_text
				next_pos = n_text + 1
			else:
				end_pos = nl
				next_pos = nl + 1
			p_slice = block_text[pos:end_pos]
			if p_slice.endswith("\r"):
				p_slice = p_slice[:-1]
				end_pos -= 1
			if end_pos > pos:
				paragraphs.append((exp_start + pos, exp_start + end_pos, p_slice))
			pos = next_pos

		def _cm_and_y_at(off):
			try:
				off_ti = self.makeTextInfo(textInfos.offsets.Offsets(off, off))
			except Exception:
				return (None, None)
			pt = self._getPointForTextInfo(off_ti)
			if pt is None:
				return (None, None)
			cm = _compute_page_cm(
				pt[0],
				pt[1],
				doc_loc.left,
				doc_loc.top,
				doc_loc.width,
				doc_loc.height,
				total_pages,
				paper_w_cm,
				paper_h_cm,
			)
			if cm is None:
				return (None, None)
			return (cm[0], pt[1])

		def _find_wrapped_line_cm(p_start, p_end, p_text, first_line_y):
			try:
				l1_ti = self.makeTextInfo(textInfos.offsets.Offsets(p_start, p_start))
				l1_ti.expand(textInfos.UNIT_LINE)
				l1_end = l1_ti.bookmark.endOffset
			except Exception:
				return None
			if l1_end <= p_start or l1_end >= p_end:
				return None
			rel = l1_end - p_start
			while rel < len(p_text) and p_text[rel] in (" ", "\t"):
				rel += 1
			if rel >= len(p_text):
				return None
			w_cm, w_y = _cm_and_y_at(p_start + rel)
			if w_cm is None:
				return None
			if first_line_y is not None and w_y is not None and w_y <= first_line_y + 2:
				return None
			return w_cm

		rows = []
		seen_colon_row = False
		for p_start, p_end, p_text in paragraphs:
			info = _classify_kunye_paragraph(p_text)
			if info is None:
				continue
			if info["kind"] == "colon_row":
				seen_colon_row = True
				label_cm, label_y = _cm_and_y_at(p_start + info["first_nonws_idx"])
				colon_cm, colon_y = _cm_and_y_at(p_start + info["colon_idx"])
				value_cm, value_y = _cm_and_y_at(p_start + info["value_idx"])
				first_y = colon_y if colon_y is not None else (label_y if label_y is not None else value_y)
				wrap_cm = _find_wrapped_line_cm(p_start, p_end, p_text, first_y)
				rows.append(
					{
						"kind": "colon_row",
						"label": info["label"],
						"label_cm": label_cm,
						"colon_cm": colon_cm,
						"value_cm": value_cm,
						"wrap_cm": wrap_cm,
					}
				)
			elif info["kind"] == "continuation_row" and seen_colon_row:
				cont_cm, cont_y = _cm_and_y_at(p_start + info["first_nonws_idx"])
				wrap_cm = _find_wrapped_line_cm(p_start, p_end, p_text, cont_y)
				rows.append(
					{
						"kind": "continuation_row",
						"label": info["label"],
						"cont_cm": cont_cm,
						"wrap_cm": wrap_cm,
					}
				)

		summary_speech, detail_report = _analyze_kunye_alignment(rows)
		self._lastAlignmentCheck = (sel_start, sel_end, summary_speech, detail_report)
		if show_details and detail_report:
			ui.browseableMessage(detail_report, title="Künye Hizalama Raporu", isHtml=False)
		else:
			ui.message(summary_speech)

	@script(
		gesture="kb:NVDA+alt+h",
		description=(
			"Seçili künye metnindeki başlık, ayraç ve alt satır hizalamalarını "
			"kontrol eder (iki kez basıldığında ayrıntılı rapor açar)"
		),
		category=_SCRIPT_CATEGORY,
	)
	def script_checkColonAlignment(self, gesture):
		self._checkKunyeAlignment(show_details=getLastScriptRepeatCount() >= 1)

	@script(
		gestures=["kb:applications", "kb:shift+f10"],
		description="İmleç konumunda sağ tık bağlam menüsünü açar",
		category=_SCRIPT_CATEGORY,
	)
	def script_openContextMenu(self, gesture):
		viewport = None
		try:
			parent_loc = getattr(self.parent, "location", None)
			if (
				parent_loc is not None
				and parent_loc.left > -10000
				and parent_loc.top > -10000
				and parent_loc.width > 0
				and parent_loc.height > 0
			):
				viewport = parent_loc
		except Exception:
			pass
		if viewport is None:
			try:
				self_loc = getattr(self, "location", None)
				if (
					self_loc is not None
					and self_loc.left > -10000
					and self_loc.top > -10000
					and self_loc.width > 0
					and self_loc.height > 0
				):
					viewport = self_loc
			except Exception:
				pass

		pt = self._getCaretPoint()
		if pt is not None:
			x = pt[0] + 2
			y = pt[1] + max(2, pt[2] // 2)
			if viewport is not None:
				x = max(viewport.left + 1, min(x, viewport.left + viewport.width - 2))
				y = max(viewport.top + 1, min(y, viewport.top + viewport.height - 2))
		elif viewport is not None:
			x, y = viewport.center
		else:
			gesture.send()
			return

		winUser.setCursorPos(int(x), int(y))
		core.callLater(30, self._clickWhenModifiersReleased, int(x), int(y))


class UyapLibraryPopupDialog(NVDAObject):
	"""Bağlam menüsündeki Madde işaretleri / Numaralandırma açılır kitaplık penceresini erişilebilir yapar."""

	def initOverlayClass(self):
		self._headerTitle = (
			_get_library_popup_header_jc(getattr(self, "jabContext", None)) or ""
		)
		self._galleryItems = []
		self._galleryRows = []
		self._galleryIndex = 0
		self._inGallery = not self._hasLiveParentPopup()

	def _isLivePopup(self, popup):
		if popup is None:
			return False
		try:
			if getattr(popup, "role", None) != controlTypes.Role.POPUPMENU:
				return False
			loc = getattr(popup, "location", None)
			if not (
				loc is not None
				and loc.width > 0
				and loc.height > 0
				and loc.left > -10000
			):
				return False
			children = getattr(popup, "children", None) or []
			return any(
				getattr(ch, "location", None) is not None
				and getattr(ch.location, "width", 0) > 0
				for ch in children
			)
		except Exception:
			return False

	def _getParentPopup(self):
		am = getattr(self, "appModule", None)
		if am is not None:
			cached = getattr(am, "_lastContextPopup", None)
			if self._isLivePopup(cached):
				return cached

		pid = getattr(self, "processID", None)
		if not pid:
			return None
		try:
			desktop = api.getDesktopObject()
			frames = [
				ch
				for ch in (getattr(desktop, "children", None) or [])
				if getattr(ch, "processID", None) == pid
				and getattr(ch, "windowClassName", None) == "SunAwtFrame"
			]
		except Exception:
			frames = []

		container_roles = {
			controlTypes.Role.PANEL,
			getattr(controlTypes.Role, "ROOTPANE", None),
			getattr(controlTypes.Role, "LAYEREDPANE", None),
			getattr(controlTypes.Role, "PANE", None),
			controlTypes.Role.WINDOW,
		}

		def _walk(node, depth):
			if node is None or depth > 4:
				return None
			if self._isLivePopup(node):
				return node
			role = getattr(node, "role", None)
			if depth > 0 and role not in container_roles:
				return None
			try:
				children = getattr(node, "children", None) or []
			except Exception:
				children = []
			for ch in children[:20]:
				found = _walk(ch, depth + 1)
				if found is not None:
					return found
			return None

		for frame in frames:
			found = _walk(frame, 0)
			if found is not None:
				return found
		return None

	def _hasLiveParentPopup(self):
		return self._getParentPopup() is not None

	def _findOwnMenuItem(self, popup):
		try:
			children = getattr(popup, "children", None) or []
		except Exception:
			return (None, None)

		header_lower = (
			(getattr(self, "_headerTitle", "") or "")
			.replace("İ", "i")
			.replace("I", "ı")
			.lower()
		)
		for idx, ch in enumerate(children):
			try:
				if getattr(ch, "role", None) != controlTypes.Role.MENU:
					continue
				nm = (getattr(ch, "name", None) or "").strip()
				nm_lower = nm.replace("İ", "i").replace("I", "ı").lower()
				if "madde" in header_lower and "madde" in nm_lower:
					return (idx, ch)
				if "numara" in header_lower and "numara" in nm_lower:
					return (idx, ch)
			except Exception:
				continue

		self_loc = getattr(self, "location", None)
		if self_loc is not None and getattr(self_loc, "top", -10001) > -10000:
			for idx, ch in enumerate(children):
				try:
					if getattr(ch, "role", None) != controlTypes.Role.MENU:
						continue
					cloc = getattr(ch, "location", None)
					if cloc is not None and abs(cloc.top - self_loc.top) <= 10:
						return (idx, ch)
				except Exception:
					continue

		am = getattr(self, "appModule", None)
		last_item = getattr(am, "_lastContextMenuItem", None) if am is not None else None
		if last_item is not None:
			for idx, ch in enumerate(children):
				if ch == last_item:
					return (idx, ch)
		return (None, None)

	def _get_name(self):
		popup = self._getParentPopup()
		if popup is not None:
			_, item = self._findOwnMenuItem(popup)
			if item is not None:
				nm = (getattr(item, "name", None) or "").strip()
				if nm:
					return nm
		if getattr(self, "_headerTitle", ""):
			return self._headerTitle
		return super()._get_name()

	def _get_role(self):
		if not getattr(self, "_inGallery", False) and self._hasLiveParentPopup():
			return controlTypes.Role.MENU
		return super()._get_role()

	def _get_description(self):
		return ""

	def _hoverLocation(self, loc):
		_hover_location(loc)

	def _navigateParentPopup(self, direction):
		popup = self._getParentPopup()
		if popup is None:
			return False
		try:
			children = getattr(popup, "children", None) or []
		except Exception:
			return False

		cur_idx, _ = self._findOwnMenuItem(popup)
		items_meta = []
		for ch in children:
			try:
				role = getattr(ch, "role", None)
				states = getattr(ch, "states", None) or set()
				loc = getattr(ch, "location", None)
				is_sel = role in (controlTypes.Role.MENUITEM, controlTypes.Role.MENU)
				is_en = (
					controlTypes.State.UNAVAILABLE not in states
					and loc is not None
					and loc.width > 0
					and loc.height > 0
					and loc.left > -10000
				)
				items_meta.append((is_sel, is_en))
			except Exception:
				items_meta.append((False, False))

		target_idx = _find_adjacent_menu_item_index(items_meta, cur_idx, direction)
		if target_idx is None:
			return False
		self._hoverLocation(children[target_idx].location)
		return True

	def _loadGalleryItems(self):
		raw = []
		allowed_roles = {
			controlTypes.Role.STATICTEXT,
			controlTypes.Role.BUTTON,
			controlTypes.Role.TOGGLEBUTTON,
			controlTypes.Role.MENUITEM,
			controlTypes.Role.LISTITEM,
		}
		visited = [0]

		def _walk(node, depth):
			if node is None or depth > 8 or visited[0] >= 120:
				return
			visited[0] += 1
			try:
				role = getattr(node, "role", None)
				states = getattr(node, "states", None) or set()
			except Exception:
				return
			if (
				controlTypes.State.INVISIBLE in states
				or controlTypes.State.OFFSCREEN in states
			):
				return
			if role in allowed_roles and (getattr(node, "childCount", 0) or 0) == 0:
				if role == controlTypes.Role.STATICTEXT and _is_library_popup_header(
					getattr(node, "name", None)
				):
					return
				loc = getattr(node, "location", None)
				if (
					loc is not None
					and loc.width > 0
					and loc.height > 0
					and loc.left > -10000
					and loc.top > -10000
				):
					raw.append(node)
					return
			try:
				children = getattr(node, "children", None) or []
			except Exception:
				children = []
			for ch in children:
				if visited[0] >= 120:
					break
				_walk(ch, depth + 1)

		_walk(self, 0)
		rects = [
			(i, ch.location.left, ch.location.top, ch.location.width, ch.location.height)
			for i, ch in enumerate(raw)
		]
		ordered, rows = _build_gallery_grid(rects)
		self._galleryItems = [raw[i] for i in ordered]
		self._galleryRows = rows

	def _announceGalleryItem(self, include_header=False):
		if not getattr(self, "_galleryItems", None):
			self._loadGalleryItems()
		if not self._galleryItems:
			ui.message("Seçenek bulunamadı")
			return
		self._galleryIndex = max(0, min(self._galleryIndex, len(self._galleryItems) - 1))
		item = self._galleryItems[self._galleryIndex]
		_, msg = _format_gallery_item_label(
			getattr(self, "_headerTitle", ""),
			getattr(item, "name", ""),
			self._galleryIndex,
			len(self._galleryItems),
		)
		try:
			loc = getattr(item, "location", None)
			if loc is not None and getattr(loc, "width", 0) > 0:
				self._hoverLocation(loc)
		except Exception:
			pass
		if include_header and getattr(self, "_headerTitle", ""):
			ui.message(f"{self._headerTitle}, {msg}")
		else:
			ui.message(msg)

	def _enterGallery(self, start_end=False):
		self._inGallery = True
		self._loadGalleryItems()
		self._galleryIndex = (
			(len(self._galleryItems) - 1) if (start_end and self._galleryItems) else 0
		)
		self._announceGalleryItem(include_header=True)

	def _moveGallery(self, direction):
		if not getattr(self, "_galleryItems", None):
			self._loadGalleryItems()
		if not self._galleryItems:
			ui.message("Seçenek bulunamadı")
			return
		nxt = _move_in_gallery_grid(self._galleryRows, self._galleryIndex, direction)
		if nxt is None:
			if direction == "left" and self._hasLiveParentPopup():
				self._inGallery = False
				ui.message(f"{self.name}, alt menü")
				return
			nxt = len(self._galleryItems) - 1
		self._galleryIndex = nxt
		self._announceGalleryItem(include_header=False)

	@script(
		gesture="kb:downArrow",
		description="Bağlam menüsünde veya kitaplık içinde sonraki öğeye geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveDown(self, gesture):
		if not getattr(self, "_inGallery", False) and self._navigateParentPopup(1):
			return
		self._moveGallery("down")

	@script(
		gesture="kb:upArrow",
		description="Bağlam menüsünde veya kitaplık içinde önceki öğeye geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveUp(self, gesture):
		if not getattr(self, "_inGallery", False) and self._navigateParentPopup(-1):
			return
		self._moveGallery("up")

	@script(
		gesture="kb:rightArrow",
		description="Kitaplık galerisine girer veya sonraki stile geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveRight(self, gesture):
		if not getattr(self, "_inGallery", False):
			self._enterGallery()
		else:
			self._moveGallery("right")

	@script(
		gesture="kb:leftArrow",
		description="Kitaplık galerisinde önceki stile geçer veya alt menüye döner",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveLeft(self, gesture):
		if getattr(self, "_inGallery", False):
			self._moveGallery("left")

	@script(
		gesture="kb:tab",
		description="Kitaplık galerisinde sonraki stile geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_nextGalleryItem(self, gesture):
		if not getattr(self, "_inGallery", False):
			self._enterGallery()
		else:
			self._moveGallery("next")

	@script(
		gesture="kb:shift+tab",
		description="Kitaplık galerisinde önceki stile geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_prevGalleryItem(self, gesture):
		if not getattr(self, "_inGallery", False):
			self._enterGallery(start_end=True)
		else:
			self._moveGallery("prev")

	@script(
		gesture="kb:home",
		description="Kitaplık galerisinde ilk stile gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_firstGalleryItem(self, gesture):
		if getattr(self, "_inGallery", False):
			self._moveGallery("home")

	@script(
		gesture="kb:end",
		description="Kitaplık galerisinde son stile gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_lastGalleryItem(self, gesture):
		if getattr(self, "_inGallery", False):
			self._moveGallery("end")

	@script(
		gestures=["kb:enter", "kb:numpadEnter", "kb:space"],
		description="Kitaplık galerisine girer veya seçili stili uygular",
		category=_SCRIPT_CATEGORY,
	)
	def script_activate(self, gesture):
		if not getattr(self, "_inGallery", False):
			self._enterGallery()
			return
		if not getattr(self, "_galleryItems", None):
			self._loadGalleryItems()
		if not self._galleryItems:
			ui.message("Seçenek bulunamadı")
			return
		self._galleryIndex = max(0, min(self._galleryIndex, len(self._galleryItems) - 1))
		item = self._galleryItems[self._galleryIndex]
		label, _ = _format_gallery_item_label(
			getattr(self, "_headerTitle", ""),
			getattr(item, "name", ""),
			self._galleryIndex,
			len(self._galleryItems),
		)
		loc = getattr(item, "location", None)
		if loc is not None and getattr(loc, "width", 0) > 0:
			cx = int(loc.left + loc.width // 2)
			cy = int(loc.top + loc.height // 2)
			winUser.setCursorPos(cx, cy)
			mouseHandler.doPrimaryClick(releaseDelay=0.05)
			ui.message(f"{label} uygulandı")

	@script(
		gesture="kb:escape",
		description="Kitaplık penceresini ve açık bağlam menüsünü kapatır",
		category=_SCRIPT_CATEGORY,
	)
	def script_closePopup(self, gesture):
		popup = self._getParentPopup()
		if popup is not None:
			neutral = None
			try:
				for ch in getattr(popup, "children", None) or []:
					role = getattr(ch, "role", None)
					states = getattr(ch, "states", None) or set()
					loc = getattr(ch, "location", None)
					if (
						role == controlTypes.Role.MENUITEM
						and controlTypes.State.UNAVAILABLE not in states
						and loc is not None
						and loc.width > 0
						and loc.height > 0
						and loc.left > -10000
					):
						neutral = ch
						break
			except Exception:
				neutral = None

			if neutral is not None:
				self._hoverLocation(neutral.location)
				try:
					core.callLater(
						70,
						lambda: keyboardHandler.KeyboardInputGesture.fromName("escape").send(),
					)
				except Exception:
					pass
				return

		try:
			winUser.sendMessage(
				self.windowHandle,
				getattr(winUser, "WM_CLOSE", 0x0010),
				0,
				0,
			)
		except Exception:
			try:
				keyboardHandler.KeyboardInputGesture.fromName("alt+f4").send()
			except Exception:
				pass


class UyapInsertTableDialog(NVDAObject):
	"""Ekle > Tablo Ekle açılır boyut seçici penceresini klavye ve konuşma için erişilebilir yapar."""

	def initOverlayClass(self):
		self._tableGrid = []
		self._customButtonRect = None
		self._gridRow = 0
		self._gridCol = 0
		self._onCustomButton = False

	def _get_name(self):
		return "Tablo Ekle"

	def _get_description(self):
		return ""

	def _loadTableGrid(self):
		grid, custom_rect = _extract_insert_table_parts_jc(getattr(self, "jabContext", None))
		if not grid:
			tile_rects = []
			nvda_custom = [None]
			visited = [0]

			def _walk_nvda(node, depth):
				if node is None or depth > 6 or visited[0] >= 40:
					return
				visited[0] += 1
				try:
					role = getattr(node, "role", None)
					children = getattr(node, "children", None) or []
				except Exception:
					return
				if role == controlTypes.Role.STATICTEXT:
					nm = (
						(getattr(node, "name", None) or "")
						.strip()
						.replace("İ", "i")
						.replace("I", "ı")
						.lower()
					)
					if nm == "tablo ekle":
						loc = getattr(node, "location", None)
						if (
							loc is not None
							and loc.width > 0
							and loc.height > 0
							and loc.left > -10000
							and loc.top > -10000
						):
							nvda_custom[0] = (
								int(loc.left),
								int(loc.top),
								int(loc.width),
								int(loc.height),
							)
					return
				if (
					role == controlTypes.Role.PANEL
					and len(children) >= 16
					and getattr(children[0], "role", None) == controlTypes.Role.PANEL
				):
					for ch in children[:400]:
						try:
							if getattr(ch, "role", None) != controlTypes.Role.PANEL:
								continue
							loc = getattr(ch, "location", None)
							if (
								loc is not None
								and loc.width > 0
								and loc.height > 0
								and loc.left > -10000
								and loc.top > -10000
							):
								tile_rects.append(
									(
										int(loc.left),
										int(loc.top),
										int(loc.width),
										int(loc.height),
									)
								)
						except Exception:
							continue
					return
				for ch in children[:12]:
					if visited[0] >= 40:
						break
					_walk_nvda(ch, depth + 1)

			_walk_nvda(self, 0)
			if tile_rects:
				grid = _build_table_picker_grid(tile_rects)
			if custom_rect is None:
				custom_rect = nvda_custom[0]
		self._tableGrid = grid
		self._customButtonRect = custom_rect

	def _ensureGridLoaded(self):
		if not getattr(self, "_tableGrid", None):
			self._loadTableGrid()
		return bool(self._tableGrid)

	def _resetGridState(self):
		self._loadTableGrid()
		self._gridRow = 0
		self._gridCol = 0
		self._onCustomButton = False
		if self._tableGrid and self._tableGrid[0]:
			try:
				_hover_location(self._tableGrid[0][0])
			except Exception:
				pass

	def _announceInitialSelection(self):
		if not getattr(self, "_tableGrid", None) and getattr(self, "_customButtonRect", None) is None:
			self._loadTableGrid()
		if getattr(self, "_tableGrid", None) and self._tableGrid[0]:
			ui.message(
				"1 satır, 1 sütun. Yön tuşlarıyla boyut seçin, Enter ile ekleyin, özel tablo için Tab."
			)
		elif getattr(self, "_customButtonRect", None):
			self._onCustomButton = True
			ui.message("Tablo Ekle düğmesi, özel boyut")

	def _announceCurrentCell(self, prefix=""):
		if not getattr(self, "_tableGrid", None):
			return
		self._gridRow = max(0, min(self._gridRow, len(self._tableGrid) - 1))
		row = self._tableGrid[self._gridRow]
		if not row:
			return
		self._gridCol = max(0, min(self._gridCol, len(row) - 1))
		try:
			_hover_location(row[self._gridCol])
		except Exception:
			pass
		ui.message(f"{prefix}{self._gridRow + 1} satır, {self._gridCol + 1} sütun")

	def _announceCustomButton(self):
		rect = getattr(self, "_customButtonRect", None)
		if rect is not None:
			try:
				_hover_location(rect)
			except Exception:
				pass
		ui.message("Tablo Ekle düğmesi, özel boyut")

	@script(
		gesture="kb:rightArrow",
		description="Tablo ızgarasında sütun sayısını artırır",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveRight(self, gesture):
		if getattr(self, "_onCustomButton", False):
			self._announceCustomButton()
			return
		if not self._ensureGridLoaded():
			return
		self._gridRow = max(0, min(self._gridRow, len(self._tableGrid) - 1))
		row_len = len(self._tableGrid[self._gridRow])
		if self._gridCol < row_len - 1:
			self._gridCol += 1
			self._announceCurrentCell()
		else:
			self._announceCurrentCell("En sağda, ")

	@script(
		gesture="kb:leftArrow",
		description="Tablo ızgarasında sütun sayısını azaltır",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveLeft(self, gesture):
		if getattr(self, "_onCustomButton", False):
			self._announceCustomButton()
			return
		if not self._ensureGridLoaded():
			return
		if self._gridCol > 0:
			self._gridCol -= 1
			self._announceCurrentCell()
		else:
			self._announceCurrentCell("En solda, ")

	@script(
		gesture="kb:downArrow",
		description="Tablo ızgarasında satır sayısını artırır veya Tablo Ekle düğmesine geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveDown(self, gesture):
		if getattr(self, "_onCustomButton", False):
			self._announceCustomButton()
			return
		if not self._ensureGridLoaded():
			return
		if self._gridRow < len(self._tableGrid) - 1:
			self._gridRow += 1
			self._announceCurrentCell()
		elif getattr(self, "_customButtonRect", None):
			self._onCustomButton = True
			self._announceCustomButton()
		else:
			self._announceCurrentCell("En altta, ")

	@script(
		gesture="kb:upArrow",
		description="Tablo ızgarasında satır sayısını azaltır veya ızgaraya döner",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveUp(self, gesture):
		if getattr(self, "_onCustomButton", False):
			if self._ensureGridLoaded():
				self._onCustomButton = False
				self._gridRow = len(self._tableGrid) - 1
				self._announceCurrentCell()
			else:
				self._announceCustomButton()
			return
		if not self._ensureGridLoaded():
			return
		if self._gridRow > 0:
			self._gridRow -= 1
			self._announceCurrentCell()
		else:
			self._announceCurrentCell("En üstte, ")

	@script(
		gestures=["kb:tab", "kb:shift+tab"],
		description="Tablo ızgarası ile özel Tablo Ekle düğmesi arasında geçiş yapar",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleCustomButton(self, gesture):
		self._ensureGridLoaded()
		if getattr(self, "_onCustomButton", False) and self._tableGrid:
			self._onCustomButton = False
			self._announceCurrentCell("Tablo ızgarası, ")
		elif getattr(self, "_customButtonRect", None):
			self._onCustomButton = True
			self._announceCustomButton()
		elif self._tableGrid:
			self._announceCurrentCell()

	@script(
		gesture="kb:home",
		description="Tablo ızgarasında 1 satır, 1 sütun konumuna gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_firstCell(self, gesture):
		if not self._ensureGridLoaded():
			return
		self._onCustomButton = False
		self._gridRow = 0
		self._gridCol = 0
		self._announceCurrentCell()

	@script(
		gesture="kb:end",
		description="Tablo ızgarasında en büyük boyuta gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_lastCell(self, gesture):
		if not self._ensureGridLoaded():
			return
		self._onCustomButton = False
		self._gridRow = len(self._tableGrid) - 1
		self._gridCol = max(0, len(self._tableGrid[-1]) - 1)
		self._announceCurrentCell()

	@script(
		gestures=["kb:enter", "kb:numpadEnter", "kb:space"],
		description="Seçili tablo boyutunu ekler veya özel Tablo Ekle penceresini açar",
		category=_SCRIPT_CATEGORY,
	)
	def script_activate(self, gesture):
		self._ensureGridLoaded()
		if getattr(self, "_onCustomButton", False) and getattr(self, "_customButtonRect", None):
			old_hwnd = getattr(self, "windowHandle", None)
			pid = getattr(self, "processID", None)
			am = getattr(self, "appModule", None)
			if am is not None:
				am._staleInsertTablePopupHwnd = old_hwnd
				am._watchedCustomTableDialogHwnd = None
				am._lastTabloEkleMenuTime = 0.0
			_hover_location(self._customButtonRect)
			mouseHandler.doPrimaryClick(releaseDelay=0.05)
			ui.message("Özel tablo penceresi açılıyor")
			if pid:
				try:
					core.callLater(120, _watch_and_focus_new_dialog, pid, old_hwnd, 0, am)
				except Exception:
					pass
			return
		if getattr(self, "_tableGrid", None):
			self._gridRow = max(0, min(self._gridRow, len(self._tableGrid) - 1))
			row = self._tableGrid[self._gridRow]
			self._gridCol = max(0, min(self._gridCol, len(row) - 1))
			rect = row[self._gridCol]
			_hover_location(rect)
			mouseHandler.doPrimaryClick(releaseDelay=0.05)
			ui.message(f"{self._gridRow + 1} satır, {self._gridCol + 1} sütun tablo eklendi")
			return
		ui.message("Tablo boyutu seçilemedi")

	@script(
		gesture="kb:escape",
		description="Tablo Ekle penceresini kapatır",
		category=_SCRIPT_CATEGORY,
	)
	def script_closePopup(self, gesture):
		try:
			winUser.sendMessage(
				self.windowHandle,
				getattr(winUser, "WM_CLOSE", 0x0010),
				0,
				0,
			)
		except Exception:
			try:
				keyboardHandler.KeyboardInputGesture.fromName("alt+f4").send()
			except Exception:
				pass
		ui.message("İptal edildi")


class UyapMessageDialog(NVDAObject):
	"""Uyarı / kayıt sorgusu gibi modal Swing mesaj pencerelerini klavyeyle erişilebilir yapar."""

	def initOverlayClass(self):
		self._dialogButtons = []
		self._buttonIndex = 0
		self._dialogMessage = None

	def _loadDialogParts(self):
		msg_parts = []
		buttons = []
		visited = [0]

		def _walk(node, depth):
			if node is None or depth > 8 or visited[0] >= 80:
				return
			visited[0] += 1
			try:
				role = getattr(node, "role", None)
				states = getattr(node, "states", None) or set()
			except Exception:
				return
			if (
				controlTypes.State.INVISIBLE in states
				or controlTypes.State.OFFSCREEN in states
			):
				return
			if role == controlTypes.Role.EDITABLETEXT and controlTypes.State.READONLY in states:
				txt = ""
				try:
					ti = node.makeTextInfo(getattr(textInfos, "POSITION_ALL", "all"))
					txt = getattr(ti, "text", "") or ""
				except Exception:
					txt = getattr(node, "value", None) or getattr(node, "name", None) or ""
				clean = " ".join(str(txt).split())
				if clean:
					msg_parts.append(clean)
				return
			if role == controlTypes.Role.STATICTEXT:
				clean = " ".join((getattr(node, "name", None) or "").split())
				if clean:
					msg_parts.append(clean)
				return
			if role == controlTypes.Role.BUTTON:
				if controlTypes.State.UNAVAILABLE not in states:
					loc = getattr(node, "location", None)
					if (
						loc is not None
						and getattr(loc, "width", 0) > 0
						and getattr(loc, "height", 0) > 0
						and getattr(loc, "left", -10001) > -10000
						and getattr(loc, "top", -10001) > -10000
					):
						buttons.append(node)
				return
			try:
				children = getattr(node, "children", None) or []
			except Exception:
				children = []
			for ch in children:
				if visited[0] >= 80:
					break
				_walk(ch, depth + 1)

		_walk(self, 0)
		buttons.sort(
			key=lambda b: (
				int(getattr(b.location, "top", 0)) // 16,
				int(getattr(b.location, "left", 0)),
			)
		)
		self._dialogButtons = buttons
		self._dialogMessage = " ".join(msg_parts).strip()

	def _get_description(self):
		if getattr(self, "_dialogMessage", None) is None:
			self._loadDialogParts()
		return self._dialogMessage or ""

	def _resetButtons(self):
		self._loadDialogParts()
		self._buttonIndex = 0
		if self._dialogButtons:
			try:
				_hover_location(self._dialogButtons[0].location)
			except Exception:
				pass

	def _ensureButtonsLoaded(self):
		if not getattr(self, "_dialogButtons", None):
			self._loadDialogParts()
		return bool(self._dialogButtons)

	def _announceCurrentButton(self):
		if not self._ensureButtonsLoaded():
			return
		self._buttonIndex = max(0, min(self._buttonIndex, len(self._dialogButtons) - 1))
		btn = self._dialogButtons[self._buttonIndex]
		try:
			loc = getattr(btn, "location", None)
			if loc is not None:
				_hover_location(loc)
		except Exception:
			pass
		label = (getattr(btn, "name", None) or "").strip() or f"Düğme {self._buttonIndex + 1}"
		ui.message(f"{label} düğme, {self._buttonIndex + 1} / {len(self._dialogButtons)}")

	@script(
		gestures=["kb:tab", "kb:rightArrow", "kb:downArrow"],
		description="Diyalogdaki sonraki düğmeye geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_nextButton(self, gesture):
		if not self._ensureButtonsLoaded():
			return
		self._buttonIndex = (self._buttonIndex + 1) % len(self._dialogButtons)
		self._announceCurrentButton()

	@script(
		gestures=["kb:shift+tab", "kb:leftArrow", "kb:upArrow"],
		description="Diyalogdaki önceki düğmeye geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_prevButton(self, gesture):
		if not self._ensureButtonsLoaded():
			return
		self._buttonIndex = (self._buttonIndex - 1) % len(self._dialogButtons)
		self._announceCurrentButton()

	@script(
		gesture="kb:home",
		description="Diyalogdaki ilk düğmeye gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_firstButton(self, gesture):
		if not self._ensureButtonsLoaded():
			return
		self._buttonIndex = 0
		self._announceCurrentButton()

	@script(
		gesture="kb:end",
		description="Diyalogdaki son düğmeye gider",
		category=_SCRIPT_CATEGORY,
	)
	def script_lastButton(self, gesture):
		if not self._ensureButtonsLoaded():
			return
		self._buttonIndex = len(self._dialogButtons) - 1
		self._announceCurrentButton()

	@script(
		gestures=["kb:enter", "kb:numpadEnter", "kb:space"],
		description="Seçili diyalog düğmesine basar",
		category=_SCRIPT_CATEGORY,
	)
	def script_activateButton(self, gesture):
		if not self._ensureButtonsLoaded():
			return
		self._buttonIndex = max(0, min(self._buttonIndex, len(self._dialogButtons) - 1))
		btn = self._dialogButtons[self._buttonIndex]
		_set_foreground_hwnd(getattr(self, "windowHandle", None))
		_hover_location(btn.location)
		mouseHandler.doPrimaryClick(releaseDelay=0.05)

	@script(
		gesture="kb:escape",
		description="Diyalogu iptal eder",
		category=_SCRIPT_CATEGORY,
	)
	def script_cancelDialog(self, gesture):
		self._ensureButtonsLoaded()
		cancel_btn = None
		for btn in self._dialogButtons:
			nm = (
				(getattr(btn, "name", None) or "")
				.strip()
				.replace("İ", "i")
				.replace("I", "ı")
				.lower()
			)
			if nm in ("vazgeç", "iptal"):
				cancel_btn = btn
				break
		if cancel_btn is not None:
			_set_foreground_hwnd(getattr(self, "windowHandle", None))
			_hover_location(cancel_btn.location)
			mouseHandler.doPrimaryClick(releaseDelay=0.05)
			return
		try:
			winUser.sendMessage(
				self.windowHandle,
				getattr(winUser, "WM_CLOSE", 0x0010),
				0,
				0,
			)
		except Exception:
			pass


class AppModule(appModuleHandler.AppModule):
	"""UYAP Doküman Editörü için NVDA AppModule sınıfı."""

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self._cachedStatusBar = None
		self._cachedStatusBarHwnd = None
		self._cachedToolbars = None
		self._cachedToolbarsHwnd = None
		self._lastContextPopup = None
		self._lastContextMenuItem = None
		self._lastContextMenuHwnd = None
		self._checkedClassicViewHwnds = set()
		self._pendingClassicMenuValue = None
		self._pendingClassicMenuPath = None
		self._lastTabloEkleMenuTime = 0.0
		self._staleInsertTablePopupHwnd = None
		self._watchedCustomTableDialogHwnd = None
		self._menuRecoveryToken = 0

	def _findMenuBar(self, fg=None):
		if fg is None:
			fg = api.getForegroundObject()
		if fg is None:
			return None
		visited = [0]

		def _walk(node, depth):
			if node is None or depth > 4 or visited[0] >= 40:
				return None
			visited[0] += 1
			role = getattr(node, "role", None)
			if role == controlTypes.Role.MENUBAR:
				return node
			if depth > 0 and role not in (
				controlTypes.Role.PANEL,
				getattr(controlTypes.Role, "ROOTPANE", None),
				getattr(controlTypes.Role, "LAYEREDPANE", None),
				getattr(controlTypes.Role, "PANE", None),
			):
				return None
			try:
				children = getattr(node, "children", None) or []
			except Exception:
				return None
			for ch in children:
				found = _walk(ch, depth + 1)
				if found is not None:
					return found
			return None

		return _walk(fg, 0)

	def findClassicViewCheckBox(self, fg=None):
		"""MENUBAR > Görünüm altındaki 'Klasik görünüme geç' onay kutusunu döndürür."""
		menubar = self._findMenuBar(fg=fg)
		if menubar is None:
			return (None, None)
		try:
			menus = getattr(menubar, "children", None) or []
		except Exception:
			return (menubar, None)
		view_menu = None
		for m in menus:
			try:
				nm = (getattr(m, "name", None) or "").replace("İ", "i").replace("I", "ı").lower()
				if "görünüm" in nm:
					view_menu = m
					break
			except Exception:
				continue
		if view_menu is None:
			return (menubar, None)
		try:
			for ch in getattr(view_menu, "children", None) or []:
				if getattr(ch, "role", None) != controlTypes.Role.CHECKBOX:
					continue
				nm = (getattr(ch, "name", None) or "").replace("İ", "i").replace("I", "ı").lower()
				if "klasik" in nm:
					return (menubar, ch)
		except Exception:
			pass
		return (menubar, None)

	def _getUkiConfigPath(self, fg=None):
		if fg is None:
			try:
				fg = api.getForegroundObject()
			except Exception:
				fg = None
		title = getattr(fg, "name", None) if fg is not None else None
		return _resolve_uki_config_path(title)

	def isClassicViewEnabled(self, fg=None):
		"""'Klasik görünüme geç' seçeneğinin açık olup olmadığını (önce JAB, yoksa XML) döndürür."""
		_, cb = self.findClassicViewCheckBox(fg=fg)
		if cb is not None:
			return controlTypes.State.CHECKED in (getattr(cb, "states", None) or set())
		return _read_classic_menu_config(self._getUkiConfigPath(fg=fg))

	def toggleClassicView(self, desired_state=None, fg=None):
		"""acilisDegerleri.xml içindeki classicMenu ayarını güncelleyip yeniden başlatma bildirir."""
		if fg is None:
			try:
				fg = api.getForegroundObject()
			except Exception:
				fg = None

		xml_path = self._getUkiConfigPath(fg=fg)
		live_enabled = self.isClassicViewEnabled(fg=fg)
		xml_enabled = _read_classic_menu_config(xml_path)

		if (
			desired_state is not None
			and live_enabled is bool(desired_state)
			and xml_enabled is bool(desired_state)
		):
			ui.message(
				"Klasik görünüm zaten açık"
				if live_enabled
				else "Ribbon görünümü zaten açık"
			)
			return True

		if self._pendingClassicMenuValue is not None:
			current_state = self._pendingClassicMenuValue
		elif xml_enabled is not None:
			current_state = xml_enabled
		elif live_enabled is not None:
			current_state = live_enabled
		else:
			current_state = False

		target_state = bool(desired_state) if desired_state is not None else (not current_state)

		if not _write_classic_menu_config(xml_path, target_state):
			ui.message("UYAP ayar dosyası güncellenemedi")
			return False

		self._pendingClassicMenuValue = target_state
		self._pendingClassicMenuPath = xml_path

		if target_state:
			ui.message(
				"Klasik görünüm ayarı açıldı. Etkinleşmesi için UYAP Doküman Editörü'nü kapatıp yeniden açın."
			)
		else:
			ui.message(
				"Ribbon görünümü ayarı açıldı. Etkinleşmesi için UYAP Doküman Editörü'nü kapatıp yeniden açın."
			)
		return True

	def _checkAndPromptClassicView(self, hwnd):
		try:
			fg = api.getForegroundObject()
		except Exception:
			fg = None
		if fg is None or getattr(fg, "processID", None) != self.processID:
			return
		fg_hwnd = getattr(fg, "windowHandle", None)
		if fg_hwnd is not None and fg_hwnd != hwnd:
			return
		xml_enabled = _read_classic_menu_config(self._getUkiConfigPath(fg=fg))
		if self.isClassicViewEnabled(fg=fg) is False and xml_enabled is not True:
			_show_yes_no_dialog(
				title="UYAP Doküman Editörü - Klasik Görünüm",
				message=(
					"UYAP Doküman Editörü şu an ekran okuyucuyla erişilemeyen Ribbon görünümünde açık.\n\n"
					"Klasik menü görünümünü ayar dosyasında etkinleştirmek ister misiniz?\n"
					"(Değişikliğin etkinleşmesi için UYAP Doküman Editörü'nü kapatıp yeniden açmanız gerekir. "
					"İstediğiniz zaman NVDA+Alt+K ile de değiştirebilirsiniz.)"
				),
				on_yes=lambda: core.callLater(
					100,
					lambda fg_ref=fg: self.toggleClassicView(desired_state=True, fg=fg_ref),
				),
			)

	def terminate(self):
		if self._pendingClassicMenuValue is not None and self._pendingClassicMenuPath:
			try:
				_write_classic_menu_config(
					self._pendingClassicMenuPath,
					self._pendingClassicMenuValue,
				)
			except Exception as e:
				logHandler.log.debug(
					f"UYAP kapanış classicMenu koruma hatası: {e!r}"
				)
		super().terminate()

	@script(
		gesture="kb:NVDA+alt+k",
		description="Klasik menü ile Ribbon görünümü arasında geçiş yapar",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleClassicView(self, gesture):
		self.toggleClassicView()

	def _closeStaleInsertTablePopup(self):
		stale_hwnd = getattr(self, "_staleInsertTablePopupHwnd", None)
		if not stale_hwnd:
			return
		custom_hwnd = getattr(self, "_watchedCustomTableDialogHwnd", None)
		if custom_hwnd and _is_window_visible(custom_hwnd):
			return
		self._staleInsertTablePopupHwnd = None
		self._watchedCustomTableDialogHwnd = None
		if _is_window_visible(stale_hwnd):
			try:
				winUser.sendMessage(
					stale_hwnd,
					getattr(winUser, "WM_CLOSE", 0x0010),
					0,
					0,
				)
			except Exception:
				pass

	def _upgradeAndFocusInsertTableDialog(self, hwnd):
		if not hwnd or not _is_window_visible(hwnd):
			return
		if hwnd == getattr(self, "_staleInsertTablePopupHwnd", None):
			return
		try:
			cur_focus = api.getFocusObject()
			if (
				isinstance(cur_focus, UyapInsertTableDialog)
				and getattr(cur_focus, "windowHandle", None) == hwnd
			):
				return
		except Exception:
			pass
		fresh = _create_fresh_nvda_object_for_hwnd(hwnd)
		if isinstance(fresh, UyapInsertTableDialog):
			self._lastTabloEkleMenuTime = 0.0
			_activate_overlay_dialog(fresh)

	def _checkAndFocusInsertTablePopup(self, attempt=0):
		pid = getattr(self, "processID", None)
		dialogs = _find_visible_sun_awt_dialogs(
			pid,
			exclude_hwnd=getattr(self, "_staleInsertTablePopupHwnd", None),
		)
		for dlg_hwnd in dialogs:
			fresh = _create_fresh_nvda_object_for_hwnd(dlg_hwnd)
			if isinstance(fresh, UyapInsertTableDialog):
				try:
					cur_focus = api.getFocusObject()
					if (
						isinstance(cur_focus, UyapInsertTableDialog)
						and getattr(cur_focus, "windowHandle", None) == dlg_hwnd
					):
						return
				except Exception:
					pass
				_activate_overlay_dialog(fresh)
				return
		if attempt < 6:
			core.callLater(100, self._checkAndFocusInsertTablePopup, attempt + 1)

	def _ensureOverlayDialogFocused(self, dlg_obj):
		hwnd = getattr(dlg_obj, "windowHandle", None)
		if not hwnd or not _is_window_visible(hwnd):
			return
		try:
			cur_focus = api.getFocusObject()
			if (
				cur_focus is not None
				and getattr(cur_focus, "windowHandle", None) == hwnd
				and isinstance(cur_focus, type(dlg_obj))
			):
				return
		except Exception:
			pass
		_activate_overlay_dialog(dlg_obj)

	def _findOpenMenuBarMenu(self, fg=None):
		menubar = self._findMenuBar(fg=fg)
		if menubar is None:
			return (None, None)
		try:
			menus = getattr(menubar, "children", None) or []
		except Exception:
			return (None, None)
		for menu in menus:
			try:
				if getattr(menu, "role", None) != controlTypes.Role.MENU:
					continue
				states = getattr(menu, "states", None) or set()
				if controlTypes.State.CHECKED in states:
					return (menu, _find_first_visible_menu_item(menu))
			except Exception:
				continue
		return (None, None)

	def _recoverOpenMenuFocus(self, frame_obj, token, attempt=0):
		if token != getattr(self, "_menuRecoveryToken", None):
			return
		try:
			cur_focus = api.getFocusObject()
		except Exception:
			cur_focus = None
		if cur_focus is not None:
			f_role = getattr(cur_focus, "role", None)
			f_parent = getattr(cur_focus, "parent", None)
			is_stuck_frame = f_role == controlTypes.Role.FRAME
			is_stuck_menu = (
				f_role == controlTypes.Role.MENU
				and f_parent is not None
				and getattr(f_parent, "role", None) == controlTypes.Role.MENUBAR
			)
			if not (is_stuck_frame or is_stuck_menu):
				return

		try:
			fg = frame_obj or api.getForegroundObject()
		except Exception:
			fg = frame_obj
		open_menu, first_item = self._findOpenMenuBarMenu(fg=fg)
		if open_menu is None:
			return
		if first_item is None:
			if attempt < 3:
				core.callLater(80, self._recoverOpenMenuFocus, fg, token, attempt + 1)
			return
		if attempt == 0:
			try:
				_hover_location(first_item.location)
			except Exception:
				pass
			core.callLater(90, self._recoverOpenMenuFocus, fg, token, 1)
			return
		if attempt == 1:
			try:
				keyboardHandler.KeyboardInputGesture.fromName("downArrow").send()
			except Exception:
				pass
			core.callLater(90, self._recoverOpenMenuFocus, fg, token, 2)
			return
		if attempt == 2:
			try:
				_hover_location(first_item.location)
			except Exception:
				pass

	def event_foreground(self, obj, nextHandler):
		nextHandler()
		try:
			if isinstance(obj, (UyapInsertTableDialog, UyapMessageDialog)):
				core.callLater(100, self._ensureOverlayDialogFocused, obj)
			elif (
				getattr(obj, "role", None) == controlTypes.Role.DIALOG
				and getattr(obj, "windowClassName", None) == "SunAwtDialog"
				and not isinstance(obj, UyapLibraryPopupDialog)
			):
				hwnd = getattr(obj, "windowHandle", None)
				nm = (getattr(obj, "name", None) or "").strip()
				if hwnd and not nm:
					core.callLater(120, self._upgradeAndFocusInsertTableDialog, hwnd)
				elif hwnd and nm:
					core.callLater(150, _focus_first_control_in_dialog_hwnd, hwnd, 0)
		except Exception:
			pass

	def event_gainFocus(self, obj, nextHandler):
		is_insert_table = False
		is_message_dialog = False
		try:
			self._menuRecoveryToken = getattr(self, "_menuRecoveryToken", 0) + 1
			menu_tok = self._menuRecoveryToken
			role = getattr(obj, "role", None)
			if role in (controlTypes.Role.MENUITEM, controlTypes.Role.MENU):
				if role == controlTypes.Role.MENUITEM:
					nm = (
						(getattr(obj, "name", None) or "")
						.strip()
						.replace("İ", "i")
						.replace("I", "ı")
						.lower()
					)
					if nm == "tablo ekle":
						self._lastTabloEkleMenuTime = time.monotonic()
				parent = getattr(obj, "parent", None)
				if (
					parent is not None
					and getattr(parent, "role", None) == controlTypes.Role.POPUPMENU
				):
					self._lastContextPopup = parent
					self._lastContextMenuItem = obj
					self._lastContextMenuHwnd = getattr(obj, "windowHandle", None)
				elif (
					role == controlTypes.Role.MENU
					and parent is not None
					and getattr(parent, "role", None) == controlTypes.Role.MENUBAR
				):
					fg = api.getForegroundObject()
					core.callLater(60, self._recoverOpenMenuFocus, fg, menu_tok, 0)
			elif (
				role == controlTypes.Role.FRAME
				and getattr(obj, "windowClassName", None) == "SunAwtFrame"
			):
				core.callLater(50, self._recoverOpenMenuFocus, obj, menu_tok, 0)
			elif isinstance(obj, UyapLibraryPopupDialog):
				obj._galleryItems = []
				obj._galleryRows = []
				obj._galleryIndex = 0
				obj._inGallery = not obj._hasLiveParentPopup()
			elif isinstance(obj, UyapInsertTableDialog):
				is_insert_table = True
				self._lastTabloEkleMenuTime = 0.0
				obj._resetGridState()
			elif isinstance(obj, UyapMessageDialog):
				is_message_dialog = True
				obj._resetButtons()
			elif (
				role == controlTypes.Role.DIALOG
				and getattr(obj, "windowClassName", None) == "SunAwtDialog"
			):
				dlg_hwnd = getattr(obj, "windowHandle", None)
				if (getattr(obj, "name", None) or "").strip():
					if dlg_hwnd:
						core.callLater(150, _focus_first_control_in_dialog_hwnd, dlg_hwnd, 0)
				elif dlg_hwnd:
					core.callLater(120, self._upgradeAndFocusInsertTableDialog, dlg_hwnd)
			elif isinstance(obj, UyapDocumentEditor):
				self._closeStaleInsertTablePopup()
				last_menu_t = getattr(self, "_lastTabloEkleMenuTime", 0.0)
				if last_menu_t and (time.monotonic() - last_menu_t) <= 2.0:
					self._lastTabloEkleMenuTime = 0.0
					core.callLater(120, self._checkAndFocusInsertTablePopup, 0)
				if _get_setting("promptClassicViewOnRibbon", True):
					fg = api.getForegroundObject()
					hwnd = (
						getattr(fg, "windowHandle", None) if fg is not None else None
					) or getattr(obj, "windowHandle", None)
					if hwnd and hwnd not in self._checkedClassicViewHwnds:
						self._checkedClassicViewHwnds.add(hwnd)
						core.callLater(
							600,
							lambda h=hwnd: self._checkAndPromptClassicView(h),
						)
		except Exception:
			pass
		nextHandler()
		if is_insert_table:
			try:
				obj._announceInitialSelection()
			except Exception:
				pass
		elif is_message_dialog:
			try:
				obj._announceCurrentButton()
			except Exception:
				pass

	def _get_statusBar(self):
		fg = api.getForegroundObject()
		if fg is None:
			return None
		hwnd = getattr(fg, "windowHandle", None)
		cached = self._cachedStatusBar
		if cached is not None and self._cachedStatusBarHwnd == hwnd:
			try:
				if (getattr(cached, "childCount", 0) or 0) >= 2:
					return cached
			except Exception:
				pass
		sb = _find_status_bar_fast(fg) or _find_status_bar_bfs(fg)
		self._cachedStatusBar = sb
		self._cachedStatusBarHwnd = hwnd
		return sb

	def getGirisToolbars(self):
		"""UYAP Giriş menüsündeki biçim, paragraf ve boyut araç çubuklarını döndürür."""
		fg = api.getForegroundObject()
		if fg is None:
			return {"font": None, "para": None, "size": None}
		hwnd = getattr(fg, "windowHandle", None)
		if (
			self._cachedToolbars is not None
			and self._cachedToolbarsHwnd == hwnd
			and any(self._cachedToolbars.values())
		):
			return self._cachedToolbars
		toolbars = _find_giris_toolbars(fg)
		if any(toolbars.values()):
			self._cachedToolbars = toolbars
			self._cachedToolbarsHwnd = hwnd
		return toolbars

	def getFontToggleState(self, toggle_index):
		"""Yazı tipi araç çubuğundaki geçiş düğmesinin (0:kalın, 1:italik, 2:altı çizili) durumunu döndürür."""
		font_bar = self.getGirisToolbars().get("font")
		if font_bar is None:
			return None
		try:
			toggles = [
				ch
				for ch in font_bar.children
				if getattr(ch, "role", None) == controlTypes.Role.TOGGLEBUTTON
			]
			if 0 <= toggle_index < len(toggles):
				return controlTypes.State.PRESSED in getattr(
					toggles[toggle_index], "states", set()
				)
		except Exception:
			pass
		return None

	def getAlignmentButtons(self):
		"""Paragraf araç çubuğundaki 4 hizalama düğmesini [sol, orta, sağ, iki yana] döndürür."""
		para_bar = self.getGirisToolbars().get("para")
		if para_bar is None:
			return None
		try:
			children = para_bar.children
			if len(children) >= 9:
				btns = children[5:9]
				if all(
					getattr(b, "role", None) == controlTypes.Role.TOGGLEBUTTON
					for b in btns
				):
					return btns
		except Exception:
			pass
		return None

	def getToolbarAlignment(self):
		"""Araç çubuğundaki basılı hizalama düğmesinin indeksini (0..3) döndürür."""
		btns = self.getAlignmentButtons()
		if not btns:
			return None
		for idx, btn in enumerate(btns):
			try:
				if controlTypes.State.PRESSED in getattr(btn, "states", set()):
					return idx
			except Exception:
				continue
		return None

	def getToolbarFontSize(self):
		"""Yazı boyutu açılır kutusundaki güncel punto değerini döndürür."""
		size_bar = self.getGirisToolbars().get("size")
		if size_bar is None:
			return None
		try:
			combos = [
				ch
				for ch in size_bar.children
				if getattr(ch, "role", None) == controlTypes.Role.COMBOBOX
			]
			if len(combos) >= 3:
				size_combo = combos[2]
				for ch in size_combo.children:
					if getattr(ch, "role", None) == controlTypes.Role.EDITABLETEXT:
						ti = ch.makeTextInfo(textInfos.POSITION_ALL)
						txt = (ti.text or "").strip()
						if txt:
							try:
								return int(txt)
							except ValueError:
								return txt
				val = (getattr(size_combo, "value", None) or "").strip()
				if val:
					try:
						return int(val)
					except ValueError:
						return val
		except Exception:
			pass
		return None

	def getStatusBarText(self, obj):
		texts = _collect_static_texts(obj, max_depth=4)
		return ", ".join(texts) if texts else ""

	def getCurrentPageNumber(self):
		"""Durum çubuğundan aktif sayfa numarasını (1 tabanlı) okur."""
		sb = self.statusBar
		if sb is None:
			return None
		try:
			first_panel = getattr(sb, "firstChild", None)
			page_label = (
				getattr(first_panel, "firstChild", None)
				if first_panel is not None
				else None
			)
			page_name = (getattr(page_label, "name", None) or "").strip()
			match = _PAGE_COUNT_RE.search(page_name)
			if match:
				return max(1, int(match.group(1)))
		except Exception:
			pass
		return None

	def getPageLayoutInfo(self):
		"""Durum çubuğundan toplam sayfa sayısı ve kağıt boyutunu (cm) okur."""
		sb = self.statusBar
		if sb is None:
			return (1, 21.0, 29.7)

		total_pages = None
		paper_dims = None

		try:
			first_panel = getattr(sb, "firstChild", None)
			page_label = (
				getattr(first_panel, "firstChild", None)
				if first_panel is not None
				else None
			)
			page_name = (getattr(page_label, "name", None) or "").strip()
			match = _PAGE_COUNT_RE.search(page_name)
			if match:
				total_pages = max(1, int(match.group(2)))
		except Exception:
			pass

		try:
			sb_children = sb.children
			if len(sb_children) >= 2:
				paper_label = getattr(sb_children[1], "firstChild", None)
				paper_name = (getattr(paper_label, "name", None) or "").strip()
				if paper_name:
					paper_dims = _parse_paper_size_cm(paper_name)
		except Exception:
			pass

		if total_pages is None or paper_dims is None:
			texts = _collect_static_texts(sb, max_depth=3)
			joined = " ".join(texts)
			if total_pages is None:
				match = _PAGE_COUNT_RE.search(joined)
				total_pages = max(1, int(match.group(2))) if match else 1
			if paper_dims is None:
				paper_dims = _parse_paper_size_cm(joined)

		return (total_pages, paper_dims[0], paper_dims[1])

	def chooseNVDAObjectOverlayClasses(self, obj, clsList):
		try:
			role = getattr(obj, "role", None)
			if (
				role == controlTypes.Role.EDITABLETEXT
				and controlTypes.State.MULTILINE in getattr(obj, "states", set())
			):
				clsList.insert(0, UyapDocumentEditor)
				return

			jc = getattr(obj, "jabContext", None)
			if jc is None:
				return

			if (
				role == controlTypes.Role.DIALOG
				and getattr(obj, "windowClassName", None) == "SunAwtDialog"
				and not (getattr(obj, "name", None) or "").strip()
			):
				if _get_library_popup_header_jc(jc):
					clsList.insert(0, UyapLibraryPopupDialog)
					return
				if _is_insert_table_dialog_jc(jc):
					clsList.insert(0, UyapInsertTableDialog)
					return

			if (
				role == controlTypes.Role.DIALOG
				and getattr(obj, "windowClassName", None) == "SunAwtDialog"
				and (getattr(obj, "name", None) or "").strip()
				and controlTypes.State.MODAL in (getattr(obj, "states", None) or set())
				and _is_message_dialog_jc(jc)
			):
				clsList.insert(0, UyapMessageDialog)
				return


			if role == controlTypes.Role.PANEL and _is_layered_pane_jc(jc):
				clsList.insert(0, UyapLayeredPane)
				return

			if role in (controlTypes.Role.MENUBAR, controlTypes.Role.PANEL):
				p_jc = jc.getAccessibleParentFromContext()
				if _is_layered_pane_jc(p_jc):
					clsList.insert(0, UyapLayeredPaneChild)
					return
		except Exception as e:
			logHandler.log.debug(f"UYAP overlay kontrol hatası: {e!r}")
