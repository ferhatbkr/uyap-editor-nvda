# UYAP Doküman Editörü NVDA Eklentisi - Yapılacaklar ve Durum Takibi

## Tamamlananlar
- **Uygulama modülü eşleyici (`uyap_editor_mapper.py`):** Boşluk ve Türkçe karakter içeren `uyap doküman editörü` uygulama adının `uyap_editor` modülüne bağlanması.
- **Durum çubuğu okuma (`NVDA+End` / `NVDA+Shift+End`):** UYAP durum çubuğu panelinin bulunması ve canlı metinlerin okunması.
- **Üst menü sırası:** Nesne dolaşımında `MENUBAR` öğesinin en sonda değil ilk sırada görünmesi.
- **Bağlam menüsü (`Applications` / `Shift+F10`):** İmleç konumunda sağ tık bağlam menüsünün açılması.
- **Santimetre konum bildirimi (`Tab` ve `NVDA+Delete`):** İmlecin sayfanın sol ve üst kenarına uzaklığının Word standardında (`X,XX cm sayfanın sol kenarından, Y,YY cm sayfanın üst kenarından`) okunması.
- **Sayfa değişimi bildirimi:** İmleç başka sayfaya geçtiğinde NVDA'nın `sayfa X` bilgisini otomatik seslendirmesi.
- **Paragraf dolaşımı (`Ctrl+Yukarı` / `Ctrl+Aşağı`):** Word'deki gibi paragraf başına / sonraki veya önceki paragrafa gidip paragrafı seslendirme.
- **Biçimlendirme ve kısayol seslendirmeleri:** `Ctrl+K` (kalın açık/kapalı), `Ctrl+T` (italik açık/kapalı), `Ctrl+Shift+A` (altı çizili açık/kapalı), `Ctrl+Shift+Yukarı/Aşağı` (punto), `Shift+F3` (büyük/küçük/baş harfler büyük modu), `Ctrl+Shift+Q` / `Ctrl+Shift+I` (girintiler), `Ctrl+Shift+B` (biçim kopyalama), `Ctrl+W` (boşluk işaretleri) ve `Ctrl+S` (kaydedildi).
- **Hizalama kısayolları ve `NVDA+F` desteği:** UYAP `Giriş` paragraf araç çubuğu üzerinden çakışmasız `Ctrl+Alt+L` (sola hizalı), `Ctrl+Alt+E` (ortalı), `Ctrl+Alt+R` (sağa hizalı), `Ctrl+Alt+J` (iki yana yaslı) kısayolları ile `NVDA+F` biçimlendirme raporlamasına hizalama bilgisi eklenmesi.

## Test Edilecekler
- Biçimlendirme kısayollarının (`Ctrl+K`, `Ctrl+T`, `Ctrl+Shift+A`, `Ctrl+Shift+Yukarı/Aşağı`, `Shift+F3`, `Ctrl+Shift+Q/I/B`, `Ctrl+W`, `Ctrl+S`) seçim varken ve yokken canlı durum seslendirmeleri.
- `Ctrl+Alt+L / E / R / J` hizalama kısayollarının farklı paragraf hizalamalarından geçişlerde çalışması ve seslendirmesi.
- `NVDA+F` ile hizalama bilgisinin okunması.

## İleride Yapılacaklar
- Numaralandırma ve liste gibi özel alt menülerde NVDA odak/hareket takılmasının incelenip çözülmesi.
- Ribbon görünümü ve öğelerinin JAB erişilebilirlik incelemesi.
- Kurulabilir `.nvda-addon` paketleme (`manifest.ini` ve sürümleme).
- İsteğe bağlı: `Ctrl+Shift+Yukarı/Aşağı` ile paragraf seçimi ve tamamen boş sayfada `NVDA+Delete` iyileştirmesi.
