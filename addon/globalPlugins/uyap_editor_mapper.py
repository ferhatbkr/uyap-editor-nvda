# -*- coding: utf-8 -*-
"""UYAP Doküman Editörü için uygulama modülü eşleyici global eklentisi."""

import appModuleHandler
import globalPluginHandler

UYAP_APP_NAME = "uyap doküman editörü"
UYAP_MODULE_NAME = "uyap_editor"


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	"""UYAP Doküman Editörü uygulama adını uyap_editor modülüne bağlar."""

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		appModuleHandler.registerExecutableWithAppModule(
			UYAP_APP_NAME,
			UYAP_MODULE_NAME,
		)

	def terminate(self, *args, **kwargs):
		try:
			appModuleHandler.unregisterExecutable(UYAP_APP_NAME)
		except Exception:
			pass
		super().terminate(*args, **kwargs)
