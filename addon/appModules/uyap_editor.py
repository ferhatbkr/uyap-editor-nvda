# -*- coding: utf-8 -*-
"""UYAP Doküman Editörü için NVDA Uygulama Modülü."""

from collections import deque
import re
import time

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
from scriptHandler import script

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
	if doc_height <= 0 or y <= -10000 or doc_top <= -10000:
		return None
	pages = max(1, int(total_pages))
	page_slot_h = doc_height / pages
	if page_slot_h <= 0:
		return None
	page_idx = max(0, min(pages - 1, int((y - doc_top) // page_slot_h)))
	return page_idx + 1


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


def _parent_menu_has_checkbox_jc(jc):
	"""JABContext üst menüsünde en az bir check box alt öğesi olup olmadığını döndürür."""
	if jc is None:
		return False
	try:
		p_jc = jc.getAccessibleParentFromContext()
		if p_jc is None:
			return False
		p_info = p_jc.getAccessibleContextInfo()
		if p_info is None:
			return False
		if getattr(p_info, "role_en_US", None) not in ("menu", "popup menu"):
			return False
		cc = getattr(p_info, "childrenCount", 0) or 0
		if not (1 <= cc <= 40):
			return False
		for i in range(int(cc)):
			try:
				c_jc = p_jc.getAccessibleChildFromContext(i)
				if c_jc is None:
					continue
				c_info = c_jc.getAccessibleContextInfo()
				if c_info is not None and getattr(c_info, "role_en_US", None) == "check box":
					return True
			except Exception:
				continue
	except Exception:
		return False
	return False


def _compute_menu_checkbox_step(items_meta, real_idx, virtual_idx, direction):
	"""Onay kutulu menüde yön tuşu adımını hesaplar: ('virtual_checkbox'|'restore_real'|'passthrough', target_idx)."""
	n = len(items_meta)
	if n <= 0 or real_idx is None:
		return ("passthrough", None)
	cur = virtual_idx if virtual_idx is not None else real_idx
	step = 1 if direction > 0 else -1
	target_idx = None
	for off in range(1, n + 1):
		idx = (cur + step * off) % n
		role_kind, is_enabled = items_meta[idx]
		if role_kind in ("menuitem", "checkbox") and is_enabled:
			target_idx = idx
			break
	if target_idx is None:
		return ("passthrough", None)
	target_kind, _ = items_meta[target_idx]
	if target_kind == "checkbox":
		return ("virtual_checkbox", target_idx)
	if virtual_idx is not None and target_idx == real_idx:
		return ("restore_real", real_idx)
	return ("passthrough", target_idx)


def _format_menu_checkbox_announcement(name, checked, include_role=True):
	"""Menüdeki onay kutusu öğesi için Türkçe NVDA seslendirme metnini üretir."""
	clean = (name or "").strip() or "Onay kutusu"
	state_txt = "işaretli" if checked else "işaretli değil"
	if include_role:
		return f"{clean}, onay kutusu, {state_txt}"
	return f"{clean}, {state_txt}"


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
	cx = int(loc.left + loc.width // 2)
	cy = int(loc.top + loc.height // 2)
	winUser.setCursorPos(cx - 2, cy)
	winUser.setCursorPos(cx, cy)
	try:
		winUser.mouse_event(getattr(winUser, "MOUSEEVENTF_MOVE", 0x0001), 0, 0, 0, 0)
	except Exception:
		pass


def _hover_location_fresh(loc):
	"""Önce menü dışına çıkıp ardından hedef öğenin merkezine taze fare girişi yapar."""
	cy = int(loc.top + loc.height // 2)
	out_x = (int(loc.left) - 8) if int(loc.left) >= 8 else (int(loc.left + loc.width) + 8)
	winUser.setCursorPos(out_x, cy)

	def _finish():
		_hover_location(loc)

	try:
		core.callLater(25, _finish)
	except Exception:
		_finish()


def _is_classic_view_checkbox_info(info):
	"""JABContext bilgisinin 'Klasik görünüme geç' onay kutusuna ait olup olmadığını döndürür."""
	if info is None or getattr(info, "role_en_US", None) != "check box":
		return False
	name = (getattr(info, "name", None) or "").replace("İ", "i").replace("I", "ı").lower()
	return "klasik" in name


def _find_ribbon_tab_bar_info(fg_jc, content_loc):
	"""Ribbon sekme çubuğu panelini (Görünüm/Giriş sekmeleri) JAB hit-test ile bulur."""
	if fg_jc is None or content_loc is None:
		return None
	scan_x = int(content_loc.left) + 168
	y_start = int(content_loc.top) + 24
	y_end = int(content_loc.top) + 96
	for sy in range(y_start, y_end + 1, 6):
		try:
			hit_jc = fg_jc.getAccessibleContextAt(scan_x, sy)
			info = hit_jc.getAccessibleContextInfo() if hit_jc is not None else None
		except Exception:
			continue
		if info is None:
			continue
		if (
			getattr(info, "role_en_US", None) == "panel"
			and 16 <= (getattr(info, "height", 0) or 0) <= 28
			and (getattr(info, "width", 0) or 0) > 500
		):
			return info
	return None


def _find_ribbon_classic_checkbox_jc(fg_jc, content_loc, band_top):
	"""Açık Ribbon şeridi üzerinde 'Klasik görünüme geç' onay kutusunu tarayıp döndürür."""
	if fg_jc is None or content_loc is None:
		return (None, None)
	x_start = int(content_loc.left) + 360
	x_end = min(
		int(content_loc.left + content_loc.width) - 20,
		int(content_loc.left) + 920,
	)
	for sy in (
		int(band_top) + 12,
		int(band_top) + 30,
		int(band_top) + 48,
		int(band_top) + 68,
	):
		for sx in range(x_start, x_end + 1, 36):
			try:
				hit_jc = fg_jc.getAccessibleContextAt(sx, sy)
				info = hit_jc.getAccessibleContextInfo() if hit_jc is not None else None
			except Exception:
				continue
			if (
				_is_classic_view_checkbox_info(info)
				and (getattr(info, "width", 0) or 0) > 0
				and (getattr(info, "height", 0) or 0) > 0
			):
				return (hit_jc, info)
	return (None, None)


def _format_left_position_tr(left_cm):
	"""Yalnızca sol kenardan santimetre uzaklığını biçimlendirir."""
	return f"{_format_cm_tr(left_cm)} cm sayfanın sol kenarından"


def _format_page_position_tr(left_cm, top_cm):
	"""Sayfa kenarlarına uzaklık metnini Word standardında biçimlendirir."""
	return (
		f"{_format_cm_tr(left_cm)} cm sayfanın sol kenarından, "
		f"{_format_cm_tr(top_cm)} cm sayfanın üst kenarından"
	)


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

	def getTextWithFields(self, formatConfig=None):
		fields = super().getTextWithFields(formatConfig)
		try:
			if formatConfig is not None:
				report_page = formatConfig.get("reportPage", False)
				report_align = formatConfig.get("reportAlignment", False)
				report_indent = formatConfig.get("reportParagraphIndentation", False)
			else:
				doc_fmt = config.conf["documentFormatting"]
				report_page = doc_fmt.get("reportPage", False)
				report_align = doc_fmt.get("reportAlignment", False)
				report_indent = doc_fmt.get("reportParagraphIndentation", False)
		except Exception:
			report_page = False
			report_align = False
			report_indent = False

		if not report_page and not report_align and not report_indent:
			return fields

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

		if not extra:
			return fields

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
			if pt is not None and pt.x > -10000 and pt.y > -10000:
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
						and r.top > -10000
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
			or doc_loc.top <= -10000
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
		description="Sekme ekler ve imlecin sol kenardan konumunu bildirir",
		category=_SCRIPT_CATEGORY,
	)
	def script_tab(self, gesture):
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
		self._tabTimer = core.callLater(80, self._reportCaretPosition)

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


class UyapMenuWithCheckBoxesItem(NVDAObject):
	"""İçinde CHECKBOX barındıran UYAP menülerinde ok tuşlarıyla onay kutularına da erişim sağlar."""

	def _getSiblingsAndMeta(self):
		parent = getattr(self, "parent", None)
		if parent is None:
			return ([], None, [])
		try:
			children = getattr(parent, "children", None) or []
		except Exception:
			return ([], None, [])

		real_idx = None
		for idx, ch in enumerate(children):
			if ch == self:
				real_idx = idx
				break
		if real_idx is None:
			my_role = getattr(self, "role", None)
			my_name = (getattr(self, "name", None) or "").strip()
			for idx, ch in enumerate(children):
				try:
					if (
						getattr(ch, "role", None) == my_role
						and (getattr(ch, "name", None) or "").strip() == my_name
					):
						real_idx = idx
						break
				except Exception:
					continue

		items_meta = []
		for ch in children:
			try:
				role = getattr(ch, "role", None)
				states = getattr(ch, "states", None) or set()
				is_enabled = controlTypes.State.UNAVAILABLE not in states
				if role in (controlTypes.Role.MENUITEM, controlTypes.Role.MENU):
					kind = "menuitem"
				elif role == controlTypes.Role.CHECKBOX:
					kind = "checkbox"
				else:
					kind = "other"
				items_meta.append((kind, is_enabled))
			except Exception:
				items_meta.append(("other", False))

		return (children, real_idx, items_meta)

	def _stepMenu(self, gesture, direction):
		am = getattr(self, "appModule", None)
		children, real_idx, items_meta = self._getSiblingsAndMeta()
		if (
			real_idx is None
			or not any(kind == "checkbox" and enabled for kind, enabled in items_meta)
		):
			if am is not None and hasattr(am, "_clearVirtualMenuCheckBox"):
				am._clearVirtualMenuCheckBox()
			gesture.send()
			return

		virtual_idx = getattr(am, "_virtualMenuCheckBoxIndex", None) if am is not None else None
		if (
			am is not None
			and getattr(am, "_virtualMenuOwner", None) != self
		):
			virtual_idx = None

		action, target_idx = _compute_menu_checkbox_step(
			items_meta,
			real_idx,
			virtual_idx,
			direction,
		)
		if action == "virtual_checkbox" and target_idx is not None:
			cb = children[target_idx]
			if am is not None:
				am._virtualMenuCheckBox = cb
				am._virtualMenuCheckBoxIndex = target_idx
				am._virtualMenuOwner = self
			checked = controlTypes.State.CHECKED in (getattr(cb, "states", None) or set())
			ui.message(
				_format_menu_checkbox_announcement(
					getattr(cb, "name", None),
					checked,
					include_role=True,
				)
			)
			return

		if action == "restore_real":
			if am is not None and hasattr(am, "_clearVirtualMenuCheckBox"):
				am._clearVirtualMenuCheckBox()
			try:
				speech.speakObject(self, reason=controlTypes.OutputReason.FOCUS)
			except Exception:
				nm = (getattr(self, "name", None) or "").strip()
				if nm:
					ui.message(nm)
			return

		if am is not None and hasattr(am, "_clearVirtualMenuCheckBox"):
			am._clearVirtualMenuCheckBox()
		if virtual_idx is not None and target_idx is not None:
			target_loc = getattr(children[target_idx], "location", None)
			if (
				target_loc is not None
				and target_loc.width > 0
				and target_loc.height > 0
				and target_loc.left > -10000
				and target_loc.top > -10000
			):
				_hover_location_fresh(target_loc)
				return
		gesture.send()

	@script(
		gesture="kb:downArrow",
		description="Menüde gömülü onay kutularını atlamadan sonraki öğeye geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveDownMenu(self, gesture):
		self._stepMenu(gesture, 1)

	@script(
		gesture="kb:upArrow",
		description="Menüde gömülü onay kutularını atlamadan önceki öğeye geçer",
		category=_SCRIPT_CATEGORY,
	)
	def script_moveUpMenu(self, gesture):
		self._stepMenu(gesture, -1)

	@script(
		gestures=["kb:enter", "kb:numpadEnter", "kb:space"],
		description="Seçili menü onay kutusunu işaretler/kaldırır veya menü öğesini çalıştırır",
		category=_SCRIPT_CATEGORY,
	)
	def script_activateOrToggle(self, gesture):
		am = getattr(self, "appModule", None)
		cb = (
			getattr(am, "_virtualMenuCheckBox", None)
			if am is not None and getattr(am, "_virtualMenuOwner", None) == self
			else None
		)
		if cb is not None:
			cb_name = getattr(cb, "name", None) or ""
			try:
				cb.doAction()
			except Exception as e:
				logHandler.log.warning(f"UYAP menü onay kutusu değiştirilemedi: {e!r}")
				return
			if am is not None and "klasik" in cb_name.replace("İ", "i").replace("I", "ı").lower():
				am._cachedStatusBar = None
				am._cachedStatusBarHwnd = None
				am._cachedToolbars = None
				am._cachedToolbarsHwnd = None

			def _announce_toggled():
				try:
					checked = controlTypes.State.CHECKED in (
						getattr(cb, "states", None) or set()
					)
				except Exception:
					return
				ui.message(
					_format_menu_checkbox_announcement(
						cb_name,
						checked,
						include_role=False,
					)
				)

			try:
				core.callLater(80, _announce_toggled)
			except Exception:
				_announce_toggled()
			return
		gesture.send()

	@script(
		gestures=["kb:leftArrow", "kb:rightArrow", "kb:escape"],
		description="Menü onay kutusu sanal odağını temizleyip menü gezinmesini sürdürür",
		category=_SCRIPT_CATEGORY,
	)
	def script_clearVirtualAndPass(self, gesture):
		am = getattr(self, "appModule", None)
		if am is not None and hasattr(am, "_clearVirtualMenuCheckBox"):
			am._clearVirtualMenuCheckBox()
		gesture.send()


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
		self._virtualMenuCheckBox = None
		self._virtualMenuCheckBoxIndex = None
		self._virtualMenuOwner = None
		self._checkedClassicViewHwnds = set()

	def _clearVirtualMenuCheckBox(self):
		self._virtualMenuCheckBox = None
		self._virtualMenuCheckBoxIndex = None
		self._virtualMenuOwner = None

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

	def isClassicViewEnabled(self, fg=None):
		"""'Klasik görünüme geç' onay kutusunun işaretli olup olmadığını döndürür."""
		_, cb = self.findClassicViewCheckBox(fg=fg)
		if cb is None:
			return None
		return controlTypes.State.CHECKED in (getattr(cb, "states", None) or set())

	def toggleClassicView(self, desired_state=None, fg=None):
		"""Klasik menü görünümü ile Ribbon görünümü arasında Ribbon onay kutusu üzerinden geçiş yapar."""
		if fg is None:
			fg = api.getForegroundObject()
		if fg is None:
			ui.message("UYAP penceresi bulunamadı")
			return False

		cur_enabled = self.isClassicViewEnabled(fg=fg)
		if (
			desired_state is not None
			and cur_enabled is not None
			and cur_enabled == bool(desired_state)
		):
			ui.message(
				"Klasik görünüm zaten açık"
				if cur_enabled
				else "Ribbon görünümü zaten açık"
			)
			return True

		fg_jc = getattr(fg, "jabContext", None)
		first_child = getattr(fg, "firstChild", None)
		content_loc = getattr(first_child, "location", None) or getattr(fg, "location", None)
		if (
			fg_jc is None
			or not hasattr(fg_jc, "getAccessibleContextAt")
			or content_loc is None
		):
			ui.message("Klasik görünüm seçeneği bulunamadı")
			return False

		def _click_ribbon_checkbox(hit_jc, info):
			tokens = [
				s.strip().lower()
				for s in (getattr(info, "states_en_US", "") or "").split(",")
			]
			is_checked = "checked" in tokens
			if desired_state is not None and is_checked == bool(desired_state):
				ui.message(
					"Klasik görünüm zaten açık"
					if is_checked
					else "Ribbon görünümü zaten açık"
				)
				return

			cx = int(info.x + info.width // 2)
			cy = int(info.y + info.height // 2)
			winUser.setCursorPos(cx, cy)
			mouseHandler.doPrimaryClick(releaseDelay=0.05)

			self._cachedStatusBar = None
			self._cachedStatusBarHwnd = None
			self._cachedToolbars = None
			self._cachedToolbarsHwnd = None

			def _announce_result():
				checked_after = None
				try:
					after_info = hit_jc.getAccessibleContextInfo()
					if after_info is not None:
						after_tokens = [
							s.strip().lower()
							for s in (getattr(after_info, "states_en_US", "") or "").split(",")
						]
						checked_after = "checked" in after_tokens
				except Exception:
					checked_after = None
				if checked_after is None:
					checked_after = self.isClassicViewEnabled(fg=fg)

				menubar = self._findMenuBar(fg=fg)
				menubar_visible = (
					menubar is not None
					and controlTypes.State.INVISIBLE
					not in (getattr(menubar, "states", None) or set())
				)
				if checked_after:
					if menubar_visible:
						ui.message("Klasik görünüm açıldı")
					else:
						ui.message(
							"Klasik görünüm işaretlendi; etkinleşmesi için editörü kapatıp yeniden açın"
						)
				else:
					ui.message("Ribbon görünümüne geçildi")

			try:
				core.callLater(220, _announce_result)
			except Exception:
				_announce_result()

		tab_bar = _find_ribbon_tab_bar_info(fg_jc, content_loc)
		band_top = (
			(int(tab_bar.y) + int(tab_bar.height) + 2)
			if tab_bar is not None
			else (int(content_loc.top) + 52)
		)
		hit_jc, info = _find_ribbon_classic_checkbox_jc(fg_jc, content_loc, band_top)
		if hit_jc is not None:
			_click_ribbon_checkbox(hit_jc, info)
			return True

		if tab_bar is None:
			if cur_enabled is True:
				ui.message(
					"Klasik görünüm zaten açık; Ribbon görünümüne geçmek için Ribbon açık olmalıdır"
				)
			else:
				ui.message("Ribbon görünümü bulunamadı")
			return False

		tab_y = int(tab_bar.y + tab_bar.height // 2)
		candidate_offsets = (380, 340, 420, 300, 460, 260, 500, 540)

		def _try_tab(step_idx=0):
			if step_idx > 0:
				found_jc, found_info = _find_ribbon_classic_checkbox_jc(
					fg_jc,
					content_loc,
					band_top,
				)
				if found_jc is not None:
					_click_ribbon_checkbox(found_jc, found_info)
					return
			if step_idx >= len(candidate_offsets):
				ui.message("Ribbon üzerinde Klasik görünüme geç seçeneği bulunamadı")
				return
			tx = int(content_loc.left) + candidate_offsets[step_idx]
			winUser.setCursorPos(tx, tab_y)
			mouseHandler.doPrimaryClick(releaseDelay=0.03)
			try:
				core.callLater(110, lambda: _try_tab(step_idx + 1))
			except Exception:
				_try_tab(step_idx + 1)

		_try_tab(0)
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
		if self.isClassicViewEnabled(fg=fg) is False:
			_show_yes_no_dialog(
				title="UYAP Doküman Editörü - Klasik Görünüm",
				message=(
					"UYAP Doküman Editörü şu an ekran okuyucuyla erişilemeyen Ribbon görünümünde açık.\n\n"
					"Klasik menü görünümüne geçmek ister misiniz?\n"
					"(İstediğiniz zaman NVDA+Alt+K kısayoluyla da geçiş yapabilirsiniz.)"
				),
				on_yes=lambda: core.callLater(
					100,
					lambda: self.toggleClassicView(desired_state=True),
				),
			)

	@script(
		gesture="kb:NVDA+alt+k",
		description="Klasik menü ile Ribbon görünümü arasında geçiş yapar",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleClassicView(self, gesture):
		self.toggleClassicView()

	def event_gainFocus(self, obj, nextHandler):
		try:
			if obj != getattr(self, "_virtualMenuOwner", None):
				self._clearVirtualMenuCheckBox()
			role = getattr(obj, "role", None)
			if role in (controlTypes.Role.MENUITEM, controlTypes.Role.MENU):
				parent = getattr(obj, "parent", None)
				if (
					parent is not None
					and getattr(parent, "role", None) == controlTypes.Role.POPUPMENU
				):
					self._lastContextPopup = parent
					self._lastContextMenuItem = obj
					self._lastContextMenuHwnd = getattr(obj, "windowHandle", None)
			elif isinstance(obj, UyapLibraryPopupDialog):
				obj._galleryItems = []
				obj._galleryRows = []
				obj._galleryIndex = 0
				obj._inGallery = not obj._hasLiveParentPopup()
			elif isinstance(obj, UyapDocumentEditor) and _get_setting(
				"promptClassicViewOnRibbon",
				True,
			):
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
				and _get_library_popup_header_jc(jc)
			):
				clsList.insert(0, UyapLibraryPopupDialog)
				return

			if (
				role == controlTypes.Role.MENUITEM
				and _parent_menu_has_checkbox_jc(jc)
			):
				clsList.insert(0, UyapMenuWithCheckBoxesItem)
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
