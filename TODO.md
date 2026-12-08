# UYAP Doküman Editörü NVDA Eklentisi - Yapılacaklar ve Durum Takibi

## Tamamlananlar
- **Uygulama modülü eşleyici (`uyap_editor_mapper.py`):** Boşluk ve Türkçe karakter içeren `uyap doküman editörü` uygulama adının `uyap_editor` modülüne bağlanması.
- **Durum çubuğu okuma (`NVDA+End` / `NVDA+Shift+End`):** UYAP durum çubuğu panelinin bulunması ve canlı metinlerin okunması.
- **Üst menü sırası:** Nesne dolaşımında `MENUBAR` öğesinin en sonda değil ilk sırada görünmesi.
- **Bağlam menüsü (`Applications` / `Shift+F10`):** İmleç konumunda sağ tık bağlam menüsünün açılması.
- **Santimetre konum bildirimi (`Tab`, `Shift+Tab` ve `NVDA+Delete`):** `Tab` ve `Shift+Tab` ile yalnızca sayfanın sol kenarından uzaklığın (`X,XX cm sayfanın sol kenarından`), `NVDA+Delete` ile sol ve üst kenar uzaklıklarının (`X,XX cm sayfanın sol kenarından, Y,YY cm sayfanın üst kenarından`) okunması.
- **Sayfa değişimi bildirimi:** İmleç başka sayfaya geçtiğinde NVDA'nın `sayfa X` bilgisini otomatik seslendirmesi.
- **Paragraf dolaşımı (`Ctrl+Yukarı` / `Ctrl+Aşağı`):** Word'deki gibi paragraf başına / sonraki veya önceki paragrafa gidip paragrafı seslendirme (Ayarlar'dan açılıp kapatılabilir).
- **Paragraf seçimi (`Ctrl+Shift+Yukarı` / `Ctrl+Shift+Aşağı`):** Word'deki gibi paragraf paragraf metin seçimi ve seçim değişikliğinin seslendirilmesi (Ayarlar'dan açılıp kapatılabilir).
- **Biçimlendirme ve kısayol seslendirmeleri:** `Ctrl+K` (kalın), `Ctrl+T` (italik), `Ctrl+Shift+A` (altı çizili), Word uyumlu yazı boyutu kısayolları (`Ctrl+Ü` / `Ctrl+Ğ`, `Ctrl+Shift+<` / `Ctrl+<`, `Ctrl+]` / `Ctrl+[`, `Ctrl+Shift+.` / `Ctrl+Shift+,`), `Shift+F3` (büyük/küçük/baş harfler büyük), `Ctrl+Shift+Q` / `Ctrl+Shift+I` (girintiler), `Ctrl+Shift+B` (biçim kopyalama), `Ctrl+W` (boşluk işaretleri) ve `Ctrl+S` (kaydedildi).
- **Microsoft Word hizalama kısayolları ve `NVDA+F` düzeltmesi:** `Ctrl+L` (sola hizalı), `Ctrl+E` (ortalı), `Ctrl+R` (sağa hizalı), `Ctrl+J` (iki yana yaslı) kısayolları (ek olarak `Ctrl+Alt+L/E/R/J` her zaman açık; UYAP'ın `Ctrl+G` ve `Ctrl+D` kısayolları korunur) ve `NVDA+F` için `TextAlign` enum + girinti desteği.
- **NVDA Ayarlar kategorisi (`NVDA > Tercihler > Ayarlar > UYAP Doküman Editörü`):** Paragraf dolaşımı, paragraf seçimi, Word hizalama kısayolları, metrik ölçü ve Ribbon açılışında klasik menü önerisi için açıklamalı onay kutuları.
- **Bağlam menüsü alt menü takılma düzeltmesi ve kitaplık klavye erişimi (`Madde işaretleri` / `Numaralandırma`):** Bağlam menüsünde bu öğelerin otomatik açtığı isimsiz `SunAwtDialog` (*Madde İşareti Kitaplığı* / *Numaralandırma Kitaplığı*) penceresindeki odak kilitlenmesinin giderilmesi; yukarı/aşağı ile menüde devam edebilme, `Sağ ok` / `Enter` / `Tab` ile kitaplık galerisine girip stilleri gezme/uygulama ve `Escape` ile menüyü temizce kapatma.
- **Menü onay kutusu gezinmesi (`Biçim` / `Görünüm`):** Java Swing tarafından ok tuşlarında atlanan menü içi onay kutularının (`Otomatik Büyük Harf`, `Baş Harfler Büyük`, `Kelime Denetimi`, `Uygulama İkonu görünsün`, `Görev çubuğu görünsün`, `Klasik görünüme geç`) Yukarı/Aşağı oklarla gezilebilmesi ve `Boşluk`/`Enter` ile işaretlenip kaldırılabilmesi.
- **Ribbon görünümü incelemesi, `NVDA+Alt+K` klasik görünüm geçişi ve açılış uyarısı:** Ribbon şeridinin (`top=29..180`) JAB erişilebilirlik ağacında yer almadığı, buna karşın arka plandaki 7 menülü `MENUBAR` yapısının canlı kaldığı doğrulandı. `NVDA+Alt+K` ile klasik görünüm geçişi ve Ribbon modunda açılışta klasik menüye geçmeyi öneren (Ayarlar'dan kapatılabilir) diyalog eklendi.

## Test Edilecekler
- `Biçim` (`Otomatik Büyük Harf`, `Baş Harfler Büyük`, `Kelime Denetimi`) ve `Görünüm` (`Uygulama İkonu görünsün`, `Görev çubuğu görünsün`, `Klasik görünüme geç`) menülerinde `Yukarı` / `Aşağı` oklarla onay kutularının atlanmadan gezilebilmesi, ortadan geri dönülebilmesi, `Boşluk`/`Enter` ile durumunun değiştirilip seslendirilmesi ve `Sol`/`Sağ`/`Escape` ile menüye çıkılabilmesi.
- **`NVDA+Alt+K`** kısayolunun Ribbon görünümü ile Klasik menü görünümü arasında geçiş yapabilmesi.
- UYAP Ribbon görünümünde açıldığında ilk odaklanmada klasik menüye geçmeyi öneren Evet/Hayır uyarısının çıkması ve Ayarlar panelindeki *"Ribbon görünümü algılandığında klasik menüye geçmeyi öner"* onay kutusunun çalışması.

## İleride Yapılacaklar
- Kurulabilir `.nvda-addon` paketleme (`manifest.ini` ve sürümleme).
- İsteğe bağlı: Tamamen boş sayfada `NVDA+Delete` iyileştirmesi.
