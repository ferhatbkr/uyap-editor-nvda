# -*- coding: utf-8 -*-
"""UYAP Doküman Editörü için uygulama modülü eşleyici ve NVDA ayar paneli."""

import wx

import api
import appModuleHandler
import config
import globalPluginHandler
import gui
from gui import guiHelper, settingsDialogs
from scriptHandler import getLastScriptRepeatCount, script
import ui

UYAP_APP_NAME = "uyap doküman editörü"
UYAP_MODULE_NAME = "uyap_editor"
_SCRIPT_CATEGORY = "UYAP Doküman Editörü"


def _is_nvda_gesture(gesture):
	"""Hareketin NVDA değiştirici tuşunu içerip içermediğini döndürür."""
	mod_names = [str(m).lower() for m in (getattr(gesture, "modifierNames", None) or ())]
	if "nvda" in mod_names:
		return True
	for ident in getattr(gesture, "identifiers", None) or ():
		if "nvda+" in str(ident).lower():
			return True
	return False

_CONF_SECTION = "uyapEditor"
_CONF_SPEC = {
	"enableParagraphNavigation": "boolean(default=True)",
	"enableParagraphSelection": "boolean(default=True)",
	"useWordAlignmentShortcuts": "boolean(default=True)",
	"useMetricMeasurements": "boolean(default=True)",
	"promptClassicViewOnRibbon": "boolean(default=True)",
}


def _ensure_config_spec():
	"""uyapEditor yapılandırma bölümünün NVDA ayar şemasında tanımlı olmasını sağlar."""
	if _CONF_SECTION not in config.conf.spec:
		config.conf.spec[_CONF_SECTION] = dict(_CONF_SPEC)
	else:
		spec_sec = config.conf.spec[_CONF_SECTION]
		for k, v in _CONF_SPEC.items():
			if k not in spec_sec:
				spec_sec[k] = v


_ensure_config_spec()


class UyapEditorSettingsPanel(settingsDialogs.SettingsPanel):
	"""NVDA Ayarlar penceresi altındaki UYAP Doküman Editörü ayar kategorisi."""

	title = "UYAP Doküman Editörü"

	def _addCheckBoxWithNote(self, sHelper, label, note, conf_key):
		cb = sHelper.addItem(wx.CheckBox(self, label=label))
		try:
			val = bool(config.conf[_CONF_SECTION][conf_key])
		except KeyError:
			val = True
		cb.SetValue(val)
		desc = sHelper.addItem(wx.StaticText(self, label=note))
		desc.Wrap(500)
		return cb

	def makeSettings(self, settingsSizer):
		_ensure_config_spec()
		sHelper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)
		self.paragraphNavCheckBox = self._addCheckBoxWithNote(
			sHelper,
			label=(
				"Kontrol tuşu ile yukarı ve aşağı yön tuşlarıyla "
				"paragraflar arasında dolaşımı etkinleştir"
			),
			note=(
				"Varsayılan olarak büyük/küçük harf dönüşümüne atanmış "
				"Ctrl+Yukarı ve Ctrl+Aşağı kısayolları yerine Shift+F3 "
				"kısayolunu kullanmaya devam edebilirsiniz."
			),
			conf_key="enableParagraphNavigation",
		)
		self.paragraphSelectCheckBox = self._addCheckBoxWithNote(
			sHelper,
			label=(
				"Kontrol+Shift+Yukarı/Aşağı ile paragraf paragraf "
				"metin seçimini etkinleştir"
			),
			note=(
				"Bu seçenek açıkken UYAP'ın yazı boyutu kısayolları "
				"(Ctrl+Shift+Yukarı/Aşağı) yerine Word uyumlu Ctrl+Ü / Ctrl+Ğ, "
				"Ctrl+Shift+< / Ctrl+< ve Ctrl+] / Ctrl+[ kısayolları kullanılır. "
				"Kapatıldığında Ctrl+Shift+Yukarı/Aşağı tekrar UYAP'a bırakılır."
			),
			conf_key="enableParagraphSelection",
		)
		self.wordAlignCheckBox = self._addCheckBoxWithNote(
			sHelper,
			label="Microsoft Word'ün varsayılan hizalama kısayollarını kullan",
			note=(
				"Ctrl+L (sola hizala), Ctrl+E (ortala), Ctrl+R (sağa hizala) ve "
				"Ctrl+J (iki yana yasla) olarak çalışır. Bu seçenek etkinken "
				"UYAP'ın Ctrl+L (Açıklama Sil) ve Ctrl+E (Açıklama Ekle) "
				"kısayolları devre dışı kalır; bu işlemlere Araçlar menüsünden "
				"ulaşabilirsiniz. Kapalıyken Ctrl+Alt+L/E/R/J kullanılabilir."
			),
			conf_key="useWordAlignmentShortcuts",
		)
		self.metricCheckBox = self._addCheckBoxWithNote(
			sHelper,
			label="Metnin biçim ve konum bilgisinde metrik ölçüleri kullan",
			note=(
				"Etkinleştirildiğinde Tab, NVDA+Delete ve girinti bildirimleri "
				"santimetre (cm) cinsinden okunur. Kapalıyken varsayılan "
				"NVDA/UYAP piksel ve punto davranışı kullanılır."
			),
			conf_key="useMetricMeasurements",
		)
		self.ribbonPromptCheckBox = self._addCheckBoxWithNote(
			sHelper,
			label="Ribbon görünümü algılandığında klasik menüye geçmeyi öner",
			note=(
				"UYAP Doküman Editörü ekran okuyucuyla erişilemeyen Ribbon "
				"görünümünde açıldığında klasik menüye geçmek isteyip "
				"istemediğinizi sorar. İstediğiniz zaman NVDA+Alt+K ile de "
				"geçiş yapabilirsiniz."
			),
			conf_key="promptClassicViewOnRibbon",
		)

	def onSave(self):
		_ensure_config_spec()
		conf = config.conf[_CONF_SECTION]
		conf["enableParagraphNavigation"] = self.paragraphNavCheckBox.IsChecked()
		conf["enableParagraphSelection"] = self.paragraphSelectCheckBox.IsChecked()
		conf["useWordAlignmentShortcuts"] = self.wordAlignCheckBox.IsChecked()
		conf["useMetricMeasurements"] = self.metricCheckBox.IsChecked()
		conf["promptClassicViewOnRibbon"] = self.ribbonPromptCheckBox.IsChecked()


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	"""UYAP Doküman Editörü uygulama adını uyap_editor modülüne bağlar ve ayar panelini ekler."""

	scriptCategory = _SCRIPT_CATEGORY

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		_ensure_config_spec()
		appModuleHandler.registerExecutableWithAppModule(
			UYAP_APP_NAME,
			UYAP_MODULE_NAME,
		)
		if UyapEditorSettingsPanel not in settingsDialogs.NVDASettingsDialog.categoryClasses:
			settingsDialogs.NVDASettingsDialog.categoryClasses.append(
				UyapEditorSettingsPanel
			)

	def terminate(self, *args, **kwargs):
		try:
			if UyapEditorSettingsPanel in settingsDialogs.NVDASettingsDialog.categoryClasses:
				settingsDialogs.NVDASettingsDialog.categoryClasses.remove(
					UyapEditorSettingsPanel
				)
		except Exception:
			pass
		try:
			appModuleHandler.unregisterExecutable(UYAP_APP_NAME)
		except Exception:
			pass
		super().terminate(*args, **kwargs)

	def _getUyapAppModule(self):
		"""Odaktaki veya ön plandaki pencereye ait uyap_editor AppModule nesnesini döndürür."""
		for getter in (api.getFocusObject, api.getForegroundObject):
			try:
				obj = getter()
			except Exception:
				obj = None
			am = getattr(obj, "appModule", None) if obj is not None else None
			if am is not None and hasattr(am, "toggleClassicView"):
				return am
		return None

	@script(
		gesture="kb:NVDA+alt+k",
		description="Klasik menü ile Ribbon görünümü arasında geçiş yapar",
		category=_SCRIPT_CATEGORY,
	)
	def script_toggleClassicView(self, gesture):
		am = self._getUyapAppModule()
		if am is not None:
			am.toggleClassicView()
			return
		if not _is_nvda_gesture(gesture) and hasattr(gesture, "send"):
			gesture.send()
			return
		ui.message("Bu komut yalnızca UYAP Doküman Editörü etkinken kullanılabilir.")

	@script(
		gesture="kb:NVDA+alt+h",
		description=(
			"Seçili künye metnindeki başlık, ayraç ve alt satır hizalamalarını "
			"kontrol eder (iki kez basıldığında ayrıntılı rapor açar)"
		),
		category=_SCRIPT_CATEGORY,
	)
	def script_checkColonAlignment(self, gesture):
		try:
			focus = api.getFocusObject()
		except Exception:
			focus = None
		if focus is not None and hasattr(focus, "_checkKunyeAlignment"):
			focus._checkKunyeAlignment(show_details=getLastScriptRepeatCount() >= 1)
			return
		if self._getUyapAppModule() is not None:
			ui.message("Künye hizalama kontrolü için önce UYAP belge metninde ilgili alanı seçin.")
			return
		if not _is_nvda_gesture(gesture) and hasattr(gesture, "send"):
			gesture.send()
			return
		ui.message("Bu komut yalnızca UYAP Doküman Editörü etkinken kullanılabilir.")
