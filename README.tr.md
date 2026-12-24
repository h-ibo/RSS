# Haber Özetleyici

[English](README.md)

macOS ve Windows için bir masaüstü RSS okuyucu. Yalnızca seçtiğin konulara uyan haberleri gösterir
ve bunları kendi bilgisayarında çalışan bir modelle Türkçe ya da İngilizce özetler.

**Durum: geliştirmenin başında.** Henüz yayımlanmış sürüm yok; kaynak koddan çalıştırılır. Deneme
kurulum dosyaları [build iş akışının](https://github.com/h-ibo/RSS/actions/workflows/build.yml)
çalışmalarına eklidir (indirmek için GitHub hesabı gerekir).

## Çalışan özellikler

- Site ya da akış adresi ekleme; RSS akışını uygulama bulur
- Anahtar ve hariç kelimelerle konular; Türkçe harf ve büyük/küçük harf farkı aranmaz
- **Bugün**: önem puanına göre en fazla 7 haber. **Akış**, **Sonra oku**, arama
- **Elenenler**: filtrenin son 7 günde elediği haberler, sebebi ve geri getirme
- [Ollama](https://ollama.com/download) ile yerelde yazılan kısa özet ve detaylı anlatım
- Özetteki cümleye tıklayınca kaynaktaki karşılığı açılır. Kaynakta olmayan sayı, sürüm ve CVE
  numaraları işaretlenir
- Türkçe ve İngilizce arayüz, açık ve koyu tema, klavye kısayolları

- Ollama yerine kendi Anthropic, OpenAI ya da Google Gemini API anahtarın; anahtar işletim
  sisteminin anahtar deposunda durur

Henüz yok: yayımlanmış bir sürüm, anlam benzerliğiyle filtreleme, aynı haberi birleştirme, haftalık
özet ve OPML.

## Çalıştırma

[uv](https://docs.astral.sh/uv/) ve özetler için [Ollama](https://ollama.com/download) gerekir.

```sh
uv sync
uv run python -m app.main
```

Pencere yerine varsayılan tarayıcıyı kullanmak için `--browser` ekle. Linux'ta pencere desteği
olmadığı için `--browser` şarttır.

## Kurulum dosyasını ilk açış

Kurulum dosyaları henüz imzalı değil, bu yüzden sistem uyarı verir.

- **macOS** (Apple Silicon): uygulamayı bir kez aç ve uyarıyı kapat. Sonra Sistem Ayarları >
  Gizlilik ve Güvenlik'te en alttaki **Yine de Aç**'a bas.
- **Windows**: SmartScreen penceresinde **Ek bilgi**, sonra **Yine de çalıştır**.
- **Virüs uyarısı alırsam?** PyInstaller ile paketlenen imzasız uygulamalar sık sık yanlışlıkla
  işaretlenir. Dosyayı sürümdeki `SHA256SUMS.txt` ile karşılaştırabilir ya da uygulamayı kaynak
  koddan çalıştırabilirsin.

## Gizlilik

- Telemetri, analitik ve hesap yok.
- Uygulama internete akışları, haber sayfalarını ve site simgelerini indirmek ve açılışta GitHub'da
  yeni sürüm olup olmadığına bakmak için bağlanır. Modeli Ollama indirir. Haberlerdeki uzak resimler
  hiç yüklenmez.
- Ollama ile haber metinleri yalnızca ayarlardaki Ollama adresine gider; varsayılan olarak bu
  bilgisayardır. API sağlayıcısı seçersen özetlenen haberlerin metni ona gönderilir.
- Her şey tek bir SQLite dosyasında durur; yeri **Ayarlar > Genel**'de yazar, oradan silinebilir.

## Lisans

[MIT](LICENSE). Paketle gelenler: Schibsted Grotesk (OFL 1.1) ve htmx (0BSD).
