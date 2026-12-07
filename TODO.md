# UYAP Doküman Editörü NVDA Eklentisi - Yapılacaklar ve Durum Takibi

## Tamamlananlar
- **Uygulama modülü eşleyici (`uyap_editor_mapper.py`):** Boşluk ve Türkçe karakter içeren `uyap doküman editörü` uygulama adının `uyap_editor` modülüne bağlanması.
- **Durum çubuğu okuma (`NVDA+End` / `NVDA+Shift+End`):** UYAP durum çubuğu panelinin bulunması ve canlı metinlerin okunması.
- **Üst menü sırası:** Nesne dolaşımında `MENUBAR` öğesinin en sonda değil ilk sırada görünmesi.
- **Bağlam menüsü (`Applications` / `Shift+F10`):** İmleç konumunda sağ tık bağlam menüsünün açılması.
- **Santimetre konum bildirimi (`Tab` ve `NVDA+Delete`):** İmlecin sayfanın sol ve üst kenarına uzaklığının Word standardında (`X,XX cm sayfanın sol kenarından, Y,YY cm sayfanın üst kenarından`) okunması.
- **Sayfa değişimi bildirimi:** İmleç başka sayfaya geçtiğinde NVDA'nın `Sayfa X` bilgisini otomatik seslendirmesi.
- **Paragraf dolaşımı (`Ctrl+Yukarı` / `Ctrl+Aşağı`):** Word'deki gibi paragraf başına / sonraki veya önceki paragrafa gidip paragrafı seslendirme.

## Test Edilecekler
- Çok sayfalı belgede sayfa geçişi sırasında `"sayfa 2"` vb. bildiriminin doğru zamanlama ve numarada okunması.
- `Ctrl+Yukarı` ve `Ctrl+Aşağı` ile paragraf paragraf dolaşım (paragraf içi başa dönme, boş paragraflar, belge başı/sonu ve farklı sayfalara geçiş dahil).

## İleride Yapılacaklar
- Numaralandırma ve liste gibi özel alt menülerde NVDA odak/hareket takılmasının incelenip çözülmesi.
- Ribbon görünümü ve öğelerinin JAB erişilebilirlik incelemesi.
- Kurulabilir `.nvda-addon` paketleme (`manifest.ini` ve sürümleme).
- İsteğe bağlı: `Ctrl+Shift+Yukarı/Aşağı` ile paragraf seçimi ve tamamen boş sayfada `NVDA+Delete` iyileştirmesi.
