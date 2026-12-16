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
- **Ribbon görünümü incelemesi, `NVDA+Alt+K` klasik görünüm geçişi ve açılış uyarısı:** Ribbon şeridinin (`top=29..180`) JAB ağaç yürüyüşünde yer almadığı doğrulandı. `NVDA+Alt+K` ve açılış uyarısı (`promptClassicViewOnRibbon`), taşınabilir olarak `~/.uki/acilisDegerleri.xml` dosyasındaki `classicMenu` ayarını güncelleyip (`terminate` sırasında UYAP'ın üstüne yazmasına karşı koruyarak) yeniden başlatma bilgisi verir.
- **Kurulabilir `.nvda-addon` paketleme (`v1.1.0`):** `addon/manifest.ini`, `addon/doc/tr/readme.html`, `addon/doc/en/readme.html`, `README.md` ve sıfır bağımlılıklı `build_addon.py` paketleyici eklendi (`dist/uyapEditor-1.1.0.nvda-addon`).
- **Word uyumlu sayfa dolaşımı (`Ctrl+PageUp` / `Ctrl+PageDown`):** Önceki/sonraki sayfanın başına ikili arama ile atlama, sayfa numarası ile ilk satırı seslendirme ve uzun belgelerde negatif kaydırma Y koordinatı düzeltmesi eklendi.
- **Künye ayraç (`:`) ve asılı girinti hizalama kontrolü (`NVDA+Alt+H`):** Seçili dilekçe künyesinde başlık, ayraç (`:`), devam satırı ve asılı girinti (hanging) hizalarını 3 mm toleransla karşılaştırıp tek basışta özet okur, çift basışta ayrıntılı rapor penceresi açar.
- **Tablo erişilebilirliği ve hücre gezinmesi:** Çok sütunlu tablolarda satır okumasının yalnızca aktif hücreye kırpılması (`_getLineOffsets`), NVDA `TABLE`/`TABLECELL` alan bildirimi (`satır/sütun`, `"tablo dışı"`), `Tab`/`Shift+Tab` hücre okuma ve `Ctrl+Alt+Oklar` ile hücreler arası gezinme.
- **`Ekle > Tablo Ekle` açılır pencere erişilebilirliği (`UyapInsertTableDialog`):** İsimsiz `SunAwtDialog` içindeki 10×8 boyut seçici ızgarasının satır/sütun yön tuşları, `Home`/`End`, `Enter`/`Boşluk` ile ekleme, `Tab`/aşağı ok ile özel `Tablo Ekle` düğmesine geçiş, `Escape` ile iptal, ilk açılışta odak kurtarma ve özel pencereden çıkınca arkada kalan açılır pencerenin otomatik kapatılması.
- **Modal mesaj ve ayar pencereleri (`UyapMessageDialog` ve odak kurtarma):** `Alt+F4` çıkışındaki `Uyarı` gibi yalnızca mesaj + düğmeler içeren modal `SunAwtDialog` pencerelerinde salt-okunur mesaj metninin otomatik okunması, `Tab`/`Shift+Tab`/oklarla `Evet`/`Hayır`/`Vazgeç` düğmelerinin gezilip `Enter`/`Boşluk` ile basılması (`Escape` ile iptal) ve özel `Tablo Ekle` penceresinde odağın ilk etkileşimli alana taşınması.
- **`Alt+Harf` ve üst menü çubuğu odak kurtarma (`_recoverOpenMenuFocus`):** `Alt+D`/`Alt+E` vb. kısayollar veya menüler arası geçiş sırasında açılan üst menü (`CHECKED` durumlu `MENU`) odağı ana `SunAwtFrame` çerçevesinde ya da üst başlıkta takılı kaldığında odağın otomatik olarak açılan menünün ilk görünür öğesine taşınması.

## Test Edilecekler
- Çok satırlı ve çok sütunlu bir UYAP tablosunda `Yukarı`/`Aşağı` oklarla yalnızca bulunulan hücrenin okunması, `Tab`/`Shift+Tab` ve `Ctrl+Alt+Oklar` ile hücreler arası geçişlerin doğrulanması.
- İlk açılışta `Ekle > Tablo Ekle` penceresine doğrudan odaklanılması, özel `Tablo Ekle` penceresinden çıkılınca alttaki açılır pencerenin kapanması ve `Alt+F4` `Uyarı` penceresinde `Tab`/oklarla `Evet`/`Hayır`/`Vazgeç` düğmelerinin gezilebilmesi.
- `Alt+D`, `Alt+E`, `Alt+Z`, `Alt+G`, `Alt+B`, `Alt+A`, `Alt+R` kısayollarıyla açılan menülerde takılma olmadan doğrudan gezinilebilmesi.

## İleride Yapılacaklar
- İsteğe bağlı: Tamamen boş sayfada `NVDA+Delete` iyileştirmesi.
