# Haber Özetleyici

[English](README.md)

macOS ve Windows için bir masaüstü RSS okuyucu. Yalnızca seçtiğin konulara uyan haberleri gösterir
ve bunları kendi bilgisayarında çalışan bir modelle Türkçe ya da İngilizce özetler.

**Durum: geliştirmenin başında.** Henüz kurulum dosyası yok; kaynak koddan çalıştırılır.

## Çalışan özellikler

- Site ya da akış adresi ekleme; RSS akışını uygulama bulur
- Anahtar ve hariç kelimelerle konular; Türkçe harf ve büyük/küçük harf farkı aranmaz
- **Bugün**: önem puanına göre en fazla 7 haber. **Akış**, **Sonra oku**, arama
- **Elenenler**: filtrenin son 7 günde elediği haberler, sebebi ve geri getirme
- [Ollama](https://ollama.com/download) ile yerelde yazılan kısa özet ve detaylı anlatım
- Özetteki cümleye tıklayınca kaynaktaki karşılığı açılır. Kaynakta olmayan sayı, sürüm ve CVE
  numaraları işaretlenir
- Türkçe ve İngilizce arayüz, açık ve koyu tema, klavye kısayolları

Henüz yok: kurulum dosyaları, Ollama yerine Anthropic/OpenAI/Gemini, site simgeleri, anlam
benzerliğiyle filtreleme, aynı haberi birleştirme, haftalık özet ve OPML.

## Çalıştırma

[uv](https://docs.astral.sh/uv/) ve özetler için [Ollama](https://ollama.com/download) gerekir.

```sh
uv sync
uv run python -m app.main
```

Pencere yerine varsayılan tarayıcıyı kullanmak için `--browser` ekle. Linux'ta pencere desteği
olmadığı için `--browser` şarttır.

## Gizlilik

- Telemetri, analitik ve hesap yok.
- Uygulama internete yalnızca akışları ve haber sayfalarını indirmek için bağlanır. Modeli Ollama
  indirir. Haberlerdeki uzak resimler hiç yüklenmez.
- Haber metinleri yalnızca ayarlardaki Ollama adresine gider; varsayılan olarak bu bilgisayardır.
- Her şey tek bir SQLite dosyasında durur; yeri **Ayarlar > Genel**'de yazar, oradan silinebilir.

## Lisans

[MIT](LICENSE). Paketle gelenler: Schibsted Grotesk (OFL 1.1) ve htmx (0BSD).
