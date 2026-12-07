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

_PAGE_GAP_RATIO = 24.0 / 1350.0
_PAGE_COUNT_RE = re.compile(r"Sayfa\s*:\s*(\d+)\s*/\s*(\d+)", re.IGNORECASE)


def _format_cm_tr(value):
	"""Santimetre değerini Türkçe biçimde (örn. 1,5 veya 1,25) döndürür."""
	rounded = round(float(value), 2)
	if rounded == 0.0:
		rounded = 0.0
	text = f"{rounded:.2f}".rstrip("0").rstrip(".")
	return text.replace(".", ",")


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
	"""UYAP belge metni için santimetre konumu, sayfa numarası ve paragraf sınırları sağlar."""

	def _getParagraphOffsets(self, offset):
		return _find_paragraph_offsets(
			self._getTextRange,
			self._getStoryLength(),
			offset,
		)

	def getTextWithFields(self, formatConfig=None):
		fields = super().getTextWithFields(formatConfig)
		try:
			report_page = (
				formatConfig.get("reportPage", False)
				if formatConfig is not None
				else config.conf["documentFormatting"]["reportPage"]
			)
		except Exception:
			report_page = False

		if not report_page:
			return fields

		try:
			page_num = self.obj._getPageNumberForTextInfo(self)
		except Exception:
			page_num = None

		if page_num is None:
			return fields

		page_str = str(page_num)
		has_format_change = False
		for item in fields:
			if (
				isinstance(item, textInfos.FieldCommand)
				and item.command == "formatChange"
				and isinstance(item.field, dict)
			):
				item.field["page-number"] = page_str
				has_format_change = True

		if not has_format_change:
			fields.insert(
				0,
				textInfos.FieldCommand(
					"formatChange",
					textInfos.FormatField({"page-number": page_str}),
				),
			)
		return fields

	def _get_locationText(self):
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

	def _reportCaretPosition(self):
		if api.getFocusObject() != self:
			return
		try:
			ti = self.makeTextInfo(textInfos.POSITION_CARET)
		except Exception as e:
			logHandler.log.debug(f"UYAP Tab konum okunamadı: {e!r}")
			return

		loc_text = getattr(ti, "locationText", None)
		if loc_text:
			ui.message(loc_text)
			return

		pt = self._getPointForTextInfo(ti)
		if pt is None:
			logHandler.log.debug("UYAP Tab sonrası imleç koordinatı alınamadı.")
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
		gesture="kb:tab",
		description="Sekme ekler ve yeni imleç konumunu santimetre olarak bildirir",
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
	)
	def script_nextParagraph(self, gesture):
		self._moveToParagraph(1)

	@script(
		gesture="kb:control+upArrow",
		description="Paragraf başına veya önceki paragrafa gider ve paragrafı okur",
	)
	def script_previousParagraph(self, gesture):
		self._moveToParagraph(-1)

	@script(
		gestures=["kb:applications", "kb:shift+f10"],
		description="İmleç konumunda sağ tık bağlam menüsünü açar",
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


class AppModule(appModuleHandler.AppModule):
	"""UYAP Doküman Editörü için NVDA AppModule sınıfı."""

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self._cachedStatusBar = None
		self._cachedStatusBarHwnd = None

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
