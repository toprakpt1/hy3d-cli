# hy3d-cli

[English](README.md) | [**Türkçe**](README.tr.md)

[![CI](https://github.com/toprakpt1/hy3d-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/toprakpt1/hy3d-cli/actions/workflows/ci.yml)
[![Lisans: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Sürüm](https://img.shields.io/github/v/tag/toprakpt1/hy3d-cli?label=version)](https://github.com/toprakpt1/hy3d-cli/tags)
[![MCP](https://img.shields.io/badge/MCP-stdio-purple.svg)](https://modelcontextprotocol.io/)

[Tencent HY 3D Studio](https://hy3d.tencent.ai) için komut satırı (ve MCP)
istemcisi. Siteyi tıklayarak gezmez: **kendi giriş yaptığın oturumunu** gerçek
bir Chromium içinde (Playwright ile) sürer ve sayfanın kendisinin kullandığı
JSON uçlarına konuşur. Oturum, CLI'ye ait ayrı bir tarayıcı profilinde durur —
ana tarayıcı profilinden hiçbir şey kopyalanmaz; tek istisna, istersen
`import` için aldığın giriş çerezleridir (aşağıya bak).

> Resmî olmayan, topluluk aracı — Tencent ile bağlantısı yoktur. Kendi
> hesabınla ve kendi kotanla kullan; site otomatik erişimi kısıtlarsa risk
> senindir.
>
> Sitenin WAF'ı, User-Agent'ında `HeadlessChrome` geçen istekleri reddediyor
> (HTTP 567 "Access Restricted"). Bu yüzden CLI, headless çalışırken bile
> normal Chrome UA'sı gönderir. Gerçek bir pencereyle izlemek istersen
> `--headed` kullan.

**Kapsanan pipeline:** geometri (metin/görsel → 3D) → doku boyama → rigging
(kemik bağlama + skinning) → animasyon şablonları; ayrıca durum takibi,
indirme ve toplu (batch) koşular. Aynı pipeline, Claude Code, Cursor gibi
MCP istemcilerine ya da herhangi bir stdio MCP sunucusuna `hy3d-mcp` MCP
sunucusu olarak da sunulur.

## Özellikler

| Alan | Komutlar |
|---|---|
| Auth | `hy3d auth login` · `auth import` · `auth status` |
| Geometri | `hy3d geo` — metin→geometri, görsel→geometri (50k–1.5M yüz, isteğe bağlı A-pose) |
| Doku | `hy3d tex` — mevcut bir geometri işine doku basma |
| Rigging | `hy3d rig` — bitmiş bir karaktere kemik bağlama + skinning |
| Animasyon | `hy3d anim` + `hy3d motions` — riglenmiş bir karaktere sitenin hareket şablonlarından birini uygulama |
| Takip | `hy3d jobs` · `hy3d show` · `hy3d wait` · `hy3d download` |
| Batch | `hy3d batch props.json` — koca bir JSON listesini koşma, iş defteriyle kaldığı yerden devam |
| Paralel koşucu | `scripts/run_props.py` — birkaç işi uçuşta tutar, 429'da geri çekilir, durum dosyasıyla devam eder |
| MCP sunucusu | `hy3d-mcp` — stdio üzerinden 10 araç ([MCP](#mcp-model-context-protocol) bölümüne bak) |
| Tanılama | `hy3d doctor` — ortam + oturum kontrolü |

Her şey **varsayılan olarak dry-run**'dır: payload yazılır ve basılır ama
siteye hiçbir şey gönderilmez. Gerçekten kotadan harcamak için `--submit`
ekle.

## Gereksinimler

- Python **3.11+**
- Makinede kurulu Chromium veya Chrome (Playwright'ın gömülü Chromium'u da
  çalışır — aşağıdaki 3. adıma bak)
- Bir Tencent HY 3D Studio hesabı (girişi interaktif olarak sen yaparsın)

## Kurulum

```bash
git clone https://github.com/toprakpt1/hy3d-cli.git
cd hy3d-cli

python3 -m venv .venv
.venv/bin/pip install -e .
```

Sonra bir tarayıcının hazır olduğundan emin ol. Chromium/Chrome kuruluysa
(`chromium`, `chromium-browser`, `google-chrome` PATH'inde) CLI onu doğrudan
kullanır. Değilse Playwright'ın gömülü Chromium'unu kur:

```bash
.venv/bin/playwright install chromium
```

CLI'yi istediğin zaman belirli bir tarayıcı binary'sine şu değişkenle
yönlendirebilirsin: `HY3D_CHROMIUM=/path/to/chrome`.

Kurulumu doğrula:

```bash
.venv/bin/hy3d doctor
```

Geliştirme için (testler + linter):

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
```

## Giriş (bir kez)

```bash
hy3d auth login            # CLI'nin kendi profilini açar; e-posta koduyla giriş yaparsın
hy3d auth status           # userId + kalan hak
```

Alternatif: oturumu mevcut Chromium profilinden içe aktar. Tarayıcı açık
kalsa da olur — CLI yalnız çerez veritabanının tutarlı bir anlık kopyasını
okur ve profiline asla yazmaz:

```bash
hy3d auth import --source ~/.config/chromium
```

Konumlar (bkz. [Yapılandırma](#yapılandırma) bölümündeki ortam değişkenleri):

- Tarayıcı profili: `~/.local/share/hy3d-cli/profile`
- İş defteri: `~/.config/hy3d-cli/jobs.json`

## Kullanım

### Tüm pipeline

```bash
# 1. metin -> geometri (50k yüz, standartlaştırılmış A-pose), sonra bekle + indir
hy3d geo --prompt "a rusty metal bucket, single object, plain background" \
  --face-count 50k --apose --submit --wait --out raw/

# 2. görsel -> geometri (görselin önceden host ediliyor olması gerekir; önce sitede yükle)
hy3d geo --image "https://.../ref.png" --submit --out raw/

# 3. bitmiş geometriye doku bas
hy3d tex --from rusty_bucket --prompt "rusted galvanized steel, chipped paint" \
  --submit --wait --out raw/

# 4. bir karakteri rigle (kemik bağlama + skinning); standart A/T-pose insansı
hy3d rig --from hero --submit --wait --out raw/

# 5. animasyon şablonu uygula (4. adım gerekir)
hy3d motions                                   # şablonları listele: uid + isim
hy3d anim --from hero --motion "Roundhouse Kick" --submit --wait --out raw/
hy3d anim --from hero --motion 0a5a02efef6578e2115c3bc2592ec57e --submit
```

`<worksId>` alanları sitenin iş id'sini de, işe verdiğin defter `--name`'ini
de kabul eder.

### Takip ve indirme

```bash
hy3d jobs                  # son işler
hy3d jobs bucket           # isim/id alt dizesiyle filtrele
hy3d show <worksId>        # bir işin ham JSON'u
hy3d wait <worksId> --out raw/
hy3d download <worksId> --out raw/ --format fbx   # fbx, glb — sunucunun ürettiği neyse
```

Başarı her zaman sitenin `get_works_list` cevabıyla doğrulanır (`status=2`
**ve** bir dosya URL'i) — "istek gitti" asla bitmiş sayılmaz.

### Batch koşular

```bash
hy3d batch props.json              # dry-run: ne göndereceğini basar
hy3d batch props.json --submit --keep-going --out raw/
```

```json
{
  "items": [
    {
      "name": "rusty_bucket",
      "prompt": "a rusty metal bucket, single object, centered",
      "face_count": 50000,
      "texture_prompt": "rusted galvanized steel, chipped paint"
    },
    {
      "name": "old_radio",
      "prompt": "a broken 1970s radio, single object",
      "face_count": 50000
    }
  ]
}
```

- `--keep-going`: bir öğe patlarsa batch'in kalanı durmaz.
- `--limit N`: yalnız ilk N öğe.
- İş defteri çift gönderimi engeller: aynı `--name` asla iki kez
  gönderilmez ve yarım kalan iş `hy3d wait <name>` ile toparlanır.
- Öğede `image` alanı varsa metin→geometri yerine görsel→geometri ucuna
  gider.

Büyük prop listeleri için `scripts/run_props.py` daha ileriye gider: birkaç
üretimi uçuşta tutan küçük bir havuz çalıştırır (site, çok sayıda iş
uçuşta olunca HTTP 429 cevabı verir), hepsini tek isteklere yoklar,
geometri hazır olur olmaz doku aşamasını başlatır ve manifestin yanındaki
durum dosyasından devam eder:

```bash
python3 scripts/run_props.py --manifest props.json            # yalnız plan
python3 scripts/run_props.py --manifest props.json --submit --out raw/
```

### İndirme sonrası dönüşüm kancası

İndirme yapan her komut (`geo`, `tex`, `rig`, `anim`, `wait`, `download`,
`batch`) `--post-convert "<komut>"` kabul eder; komut indirilen her dosya
üzerinde koşar. `{name}`, `{file}` ve `{dir}` komutta yere konur ve aynı
değerler `HY3D_NAME`, `HY3D_FILE`, `HY3D_DIR` ortam değişkenlerinde de var:

```bash
hy3d download smoke_crate --out raw/ \
  --post-convert "python3 /path/to/your/convert.py --name {name} --file {file}"
```

### Komut referansı

Tüm flag listesi için `hy3d <komut> --help` koş. Üretim komutlarının ortak
kullandığı en faydalı flag'ler: `--submit` (gerçekten gönder; varsayılan
dry-run), `--wait` / `--no-wait`, `--timeout`, `--out DIR`, `--format`,
`--name`, `--headed`, `--profile`.

## MCP (Model Context Protocol)

`hy3d-mcp` aynı oturumu ve pipeline'ı stdio üzerinden MCP araçları olarak
sunar: `hy3d_status`, `hy3d_list_works`, `hy3d_get_work`, `hy3d_motions`,
`hy3d_generate_geometry`, `hy3d_texture`, `hy3d_rig`, `hy3d_animate`,
`hy3d_wait`, `hy3d_download`.

Bir MCP istemcisine eklemek için (çoğu istemcide yollar mutlak olmalı):

```json
{
  "mcpServers": {
    "hy3d": {
      "command": "/path/to/hy3d-cli/.venv/bin/hy3d-mcp"
    }
  }
}
```

Doğrudan da deneyebilirsin: `hy3d-mcp`'yi elle çalıştırmak stdin'de
JSON-RPC bekler.

## Yapılandırma

| Ortam değişkeni | Varsayılan | Amaç |
|---|---|---|
| `HY3D_PROFILE_DIR` | `~/.local/share/hy3d-cli/profile` | Chromium profili (oturum) dizini |
| `HY3D_CONFIG_DIR` | `~/.config/hy3d-cli` | İş defteri (`jobs.json`) dizini |
| `HY3D_CHROMIUM` | otomatik algılanır | Chromium/Chrome binary'sinin açık yolu |

Tek çalışmaya özel geçersiz kılma: her komutta `--profile PATH`.

## Sınırlamalar / notlar

- **Kota:** site hesap başına kabaca "günde 100 kez" izin veriyor; kalan
  hakkı `hy3d auth status` gösterir. Dry-run (varsayılan) hiçbir şeye mal
  olmaz.
- **Rigging** yalnız standart A/T-pose insansı karakterlerde çalışır; model
  500k yüzü geçemez ve iskelet, pipeline'da daha sonraki bir adımdan gelen
  (ör. dokusu basılmış) bir işten alınamaz.
- **Animasyon**, riglenmiş bir iş gerektirir (pipeline aşaması 7); her
  şablon bir karaktere yalnız bir kez uygulanabilir ve çıktı
  `motionRetargetRsp.historyFbxUrl[motionType]` altına düşer.
- `--format` yalnız sunucunun zaten ürettiği dosyalar arasından seçer
  (`fbx`, `glb`). Başka formatlar (obj, usdz) sitenin `resource/download`
  dönüştürücüsünü gerektirir; o henüz bağlı değil.
- Araç sitenin özel, belgelenmemiş JSON uçlarına konuşur — site arayüzü/API'si
  değişirse bazı parçalar kırılabilir. Bir şey bozulursa `hy3d doctor` ile
  başla.
- Hesap riski senin: site otomatik erişimi kısıtlarsa sonuçları giriş
  yaptığın hesap taşır.

## Geliştirme

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q     # birim testler (tarayıcı yok, ağ yok)
.venv/bin/ruff check .
```

CI, aynı test + lint koşusunu her push ve pull request'te çalıştırır.

## Lisans

[MIT](LICENSE) — `LICENSE` dosyasına bak.
