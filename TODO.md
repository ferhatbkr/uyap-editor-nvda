# UYAP Doküman Editörü NVDA Eklentisi - Yapılacaklar ve Durum Takibi

## Tamamlananlar
- **Uygulama modülü eşleyici (`uyap_editor_mapper.py`):** Boşluk ve Türkçe karakter içeren `uyap doküman editörü` uygulama adının `uyap_editor` modülüne bağlanması.
- **Durum çubuğu okuma (`NVDA+End` / `NVDA+Shift+End`):** UYAP durum çubuğu panelinin bulunması ve canlı metinlerin okunması.
- **Üst menü sırası:** Nesne dolaşımında `MENUBAR` öğesinin en sonda değil ilk sırada görünmesi.
- **Bağlam menüsü (`Applications` / `Shift+F10`):** İmleç konumunda sağ tık bağlam menüsünün açılması.
- **Santimetre konum bildirimi (`Tab`, `Shift+Tab` ve `NVDA+Delete`):** `Tab` ve `Shift+Tab` ile yalnızca sayfanın sol kenarından uzaklığın (`X,XX cm sayfanın sol kenarından`), `NVDA+Delete` ile sol ve üst kenar uzaklıklarının (`X,XX cm sayfanın sol kenarından, Y,YY cm sayfanın üst kenarından`) okunması.
- **Sayfa değişimi bildirimi:** İmleç başka sayfaya geçtiğinde NVDA'nın `sayfa X` bilgisini otomatik seslendirmesi.
- **Paragraf dolaşımı (`Ctrl+Yukarı` / `Ctrl+Aşağı`):** Word'deki gibi paragraf başına / sonraki veya önceki paragrafa gidip paragrafı seslendirme (Ayarlar'dan açılıp kapatılabilir).
- **Biçimlendirme ve kısayol seslendirmeleri:** `Ctrl+K` (kalın), `Ctrl+T` (italik), `Ctrl+Shift+A` (altı çizili), `Ctrl+Shift+Yukarı/Aşağı` (punto), `Shift+F3` (büyük/küçük/baş harfler büyük), `Ctrl+Shift+Q` / `Ctrl+Shift+I` (girintiler), `Ctrl+Shift+B` (biçim kopyalama), `Ctrl+W` (boşluk işaretleri) ve `Ctrl+S` (kaydedildi).
- **Microsoft Word hizalama kısayolları ve `NVDA+F` düzeltmesi:** `Ctrl+L` (sola hizalı), `Ctrl+E` (ortalı), `Ctrl+R` (sağa hizalı), `Ctrl+J` (iki yana yaslı) kısayolları (ek olarak `Ctrl+Alt+L/E/R/J` her zaman açık; UYAP'ın `Ctrl+G` ve `Ctrl+D` kısayolları korunur) ve `NVDA+F` için `TextAlign` enum + girinti desteği.
- **NVDA Ayarlar kategorisi (`NVDA > Tercihler > Ayarlar > UYAP Doküman Editörü`):** Paragraf dolaşımı, Word hizalama kısayolları ve metrik ölçü seçimleri için açıklamalı onay kutuları.

## Test Edilecekler
- `Tab` ve `Shift+Tab` sonrası yalnızca sol kenardan santimetre uzaklığının okunması (`NVDA+Delete` ise sol ve üst).
- `NVDA+F` komutunun yazı tipi, punto, hizalama ve girinti bilgilerini okuması.
- Word hizalama kısayollarının (`Ctrl+L`, `Ctrl+E`, `Ctrl+R`, `Ctrl+J`) çalışması ve yeni hizalamayı seslendirmesi; `Ctrl+D` ve `Ctrl+G`'nin UYAP'ta çalışmaya devam etmesi.
- `NVDA > Tercihler > Ayarlar > UYAP Doküman Editörü` altındaki 3 onay kutusunun açılıp kapatılmasının UYAP üzerindeki etkileri (ör. metrik kapalıyken piksel/punto okuma, hizalama/paragraf dolaşımı kapalıyken varsayılan UYAP tuşlarının geçmesi).
- Biçimlendirme kısayollarının (`Ctrl+K`, `Ctrl+T`, `Ctrl+Shift+A`, `Ctrl+Shift+Yukarı/Aşağı`, `Shift+F3`, `Ctrl+Shift+Q/I/B`, `Ctrl+W`, `Ctrl+S`) canlı durum seslendirmeleri.

## İleride Yapılacaklar
- Numaralandırma ve liste gibi özel alt menülerde NVDA odak/hareket takılmasının incelenip çözülmesi.
- Ribbon görünümü ve öğelerinin JAB erişilebilirlik incelemesi.
- Kurulabilir `.nvda-addon` paketleme (`manifest.ini` ve sürümleme).
- İsteğe bağlı: `Ctrl+Shift+Yukarı/Aşağı` ile paragraf seçimi ve tamamen boş sayfada `NVDA+Delete` iyileştirmesi.
