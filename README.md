# UYAP Doküman Editörü İyileştirmeleri (NVDA Eklentisi)

Java Access Bridge (JAB) tabanlı **UYAP Doküman Editörü** uygulaması için erişilebilirlik ve Word uyumlu düzenleme deneyimi sunan NVDA eklentisi.

- **Eklenti kimliği (`name`):** `uyapEditor`
- **Sürüm:** `1.2.0`
- **Geliştirici:** Av. Ferhat Bakıroğlu (`audivisplayer@gmail.com`)
- **Uyumluluk:** NVDA 2024.1 ve üzeri (NVDA 2026.3 üzerinde test edilmiştir)
- **Lisans:** GNU General Public License v2.0 veya üzeri (GPL v2+) ([LICENSE](LICENSE))

## Özellikler

- **Uygulama modülü eşleme (`uyap_editor_mapper.py`):** Boşluk ve Türkçe karakter içeren `uyap doküman editörü` uygulama adını otomatik olarak `uyap_editor` modülüne bağlar.
- **Durum çubuğu okuma (`NVDA+End` / `NVDA+Shift+End`):** UYAP durum çubuğu panelindeki güncel sayfa ve konum bilgilerini okur.
- **Üst menü sırası ve bağlam menüsü:** Nesne dolaşımında `MENUBAR` öğesinin ilk sırada görünmesini sağlar; `Applications` veya `Shift+F10` ile doğrudan imleç konumunda sağ tık bağlam menüsünü açar.
- **Bağlam menüsü kitaplık erişimi:** *Madde işaretleri* ve *Numaralandırma* alt penceresinin (`SunAwtDialog`) neden olduğu odak kilitlenmesini giderir; stillere klavyeyle girip gezme ve uygulama imkânı verir.
- **Santimetre (cm) konum ve sayfa bildirimleri:** `Tab` / `Shift+Tab` ile sol kenardan uzaklığı, `NVDA+Delete` ile sol ve üst kenardan uzaklığı santimetre olarak okur; sayfa değiştiğinde `sayfa X` bilgisini otomatik seslendirir.
- **Paragraf dolaşımı ve seçimi:** `Ctrl+Yukarı/Aşağı` ile paragraflar arasında gezinir ve okur; `Ctrl+Shift+Yukarı/Aşağı` ile paragraf paragraf seçim yapar (ikisi de NVDA Ayarları'ndan kapatılabilir).
- **Sayfa dolaşımı (`Ctrl+PageUp` / `Ctrl+PageDown`):** Word'deki gibi doğrudan önceki veya sonraki sayfanın başına gider, sayfa numarasını ve sayfanın ilk satırını okur.
- **Word uyumlu biçimlendirme, hizalama ve `NVDA+F`:** Kalın (`Ctrl+K`), italik (`Ctrl+T`), altı çizili (`Ctrl+Shift+A`), harf modu (`Shift+F3`), yazı boyutu (`Ctrl+Ü/Ğ`, `Ctrl+Shift+</<`, `Ctrl+]/[`, `Ctrl+Shift+./,`), hizalama (`Ctrl+L/E/R/J` ve her zaman açık `Ctrl+Alt+L/E/R/J`), girinti (`Ctrl+Shift+Q/I`), biçim kopyalama (`Ctrl+Shift+B`), boşluk işaretleri (`Ctrl+W`), kaydetme (`Ctrl+S`) bildirimleri ve `NVDA+F` için hizalama/girinti desteği.
- **Klasik Görünüm algılama ve `NVDA+Alt+K`:** Erişilemeyen Ribbon arayüzünde açılış algılandığında klasik menüye geçmeyi önerebilir; `NVDA+Alt+K` ile taşınabilir olarak `~/.uki/acilisDegerleri.xml` dosyasında `classicMenu` ayarını günceller (uygulamayı yeniden başlatınca etkinleşir).
- **Künye hizalama kontrolü (`NVDA+Alt+H`):** Seçili dilekçe künyesindeki başlıkların, ayraçların (`:`), devam satırlarının ve alt satıra taşan asılı girintilerin hizasını 3 mm toleransla kontrol eder; tek basışta sesli özet verir, hızlıca iki kez basıldığında ok tuşlarıyla okunabilir ayrıntılı rapor açar.
- **Tablo erişilebilirliği ve hücre gezinmesi (`Ctrl+Alt+Oklar`):** Çok sütunlu tablolarda satır okumasını yalnızca bulunulan hücreyle sınırlar, NVDA tablo/hücre konumunu bildirir, `Tab`/`Shift+Tab` sonrası yeni hücreyi okur ve `Ctrl+Alt+Oklar` ile hücreler arasında gezinmeyi sağlar.
- **`Ekle > Tablo Ekle` pencere erişilebilirliği:** 10×8 tablo seçici penceresinde yön tuşları, `Home`/`End`, `Enter`/`Boşluk` ve `Escape` ile boyut seçmeyi; `Tab` ile özel `Tablo Ekle` penceresine geçip çıkışta alttaki pencerenin otomatik kapatılmasını sağlar.
- **Modal mesaj pencereleri (`Uyarı`) ve `Alt+Harf` menü odak kurtarma:** `Alt+F4` çıkışındaki `Uyarı` gibi modal pencerelerde soru metnini okur ve `Tab`/oklar/`Enter`/`Boşluk`/`Escape` ile düğmeler arasında dolaşımı açar; `Alt+Harf` veya menüler arası geçişlerde odağın `SunAwtFrame` üzerinde takılı kalmasını önler.

## Kurulum

### Hazır `.nvda-addon` paketi ile (önerilen)
1. [Releases](https://github.com/ferhatbkr/uyap-editor-nvda/releases) sayfasından güncel `uyapEditor-<sürüm>.nvda-addon` dosyasını indirin (veya kaynak koddan kendiniz derleyin).
2. Dosyaya çift tıklayın ya da **NVDA > Araçlar > Eklenti Mağazası / Eklenti Yöneticisi** içinden yükleyin.
3. NVDA'yı yeniden başlatın.

> **Geliştiriciler için çakışma uyarısı:** Daha önce NVDA `scratchpad` klasörü (`%APPDATA%\nvda\scratchpad`) üzerinden test ediyorsanız, `.nvda-addon` paketini kurduktan sonra aynı dosyaların iki kez yüklenmemesi için `scratchpad` içindeki kopyaları kaldırın veya NVDA geliştirici scratchpad ayarını devre dışı bırakın.

## Kaynak Koddan Paketleme

Ek bir üçüncü parti bağımlılık olmadan yalnızca Python 3 kullanarak `.nvda-addon` paketi oluşturabilirsiniz:

```powershell
python build_addon.py
```

Bu komut `addon/manifest.ini` içindeki sürüm bilgisini doğrular, Python dosyalarını sözdizimi/derleme denetiminden geçirir ve `dist/uyapEditor-1.2.0.nvda-addon` paketini üretir. Paketleme yolunu değiştirmek için `--output` parametresini kullanabilirsiniz.

## NVDA Ayarları

**NVDA Menüsü > Tercihler > Ayarlar > UYAP Doküman Editörü** altından şu seçenekleri özelleştirebilirsiniz:

1. `Ctrl+Yukarı/Aşağı` ile paragraf dolaşımı
2. `Ctrl+Shift+Yukarı/Aşağı` ile paragraf paragraf metin seçimi
3. Microsoft Word hizalama kısayolları (`Ctrl+L/E/R/J`)
4. Metrik ölçüler (cm)
5. Ribbon görünümü algılandığında klasik menüye geçmeyi önerme

Ayrıntılı kısayol tablosu için eklenti içindeki Türkçe yardım belgesine ([`addon/doc/tr/readme.html`](addon/doc/tr/readme.html)) veya İngilizce sürüme ([`addon/doc/en/readme.html`](addon/doc/en/readme.html)) bakabilirsiniz.
