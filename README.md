# hy3d-cli

Tencent HY 3D Studio (3D Studio, role pipeline) için komut satırı istemcisi.
Sitede tıklama yapmaz; **senin kendi oturumunla**, sitenin kendi JSON uçlarına
konuşur. Oturum, CLI'ye ait ayrı bir Chromium profilinde durur.

Kapsam: **geo** (text→geometry, image→geometry), **tex** (text→texture),
**rig** (bone binding + skinning), **anim** (animasyon şablonları), durum
takibi, indirme ve toplu (batch) koşu. Ayrıca aynı hattı MCP aracı olarak sunan
`hy3d-mcp` sunucusu vardır.

> Site, User-Agent'ında `HeadlessChrome` gören istekleri WAF ile blokluyor
> (HTTP 567 "Access Restricted"). CLI bu yüzden headless çalışırken bile normal
> Chrome UA'sı gönderir; `--headed` ile gerçek pencere açabilirsin.

## Kurulum

```bash
cd ~/toprak/hy3d-cli
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/hy3d doctor
```

Chromium sistemde kurulu olmalı (`/usr/bin/chromium`). Değilse
`HY3D_CHROMIUM=/yol/chrome` ile yol verilebilir.

## Giriş (bir kez)

```bash
hy3d auth login            # kendi profilini açar, e-posta koduyla giriş yaparsın
hy3d auth status           # userId + kalan hak
```

Alternatif: mevcut Chromium profilindeki oturumu aktar. Chromium açık olsa da
olur — CLI yalnız çerez veritabanının anlık kopyasını okur, senin profiline yazmaz:

```bash
hy3d auth import --source ~/.config/chromium
```

Profil yeri: `~/.local/share/hy3d-cli/profile`
İş defteri: `~/.config/hy3d-cli/jobs.json`
İkisi de `HY3D_PROFILE_DIR` / `HY3D_CONFIG_DIR` ile değiştirilebilir.

## Kullanım

Varsayılan **dry-run**: payload yazılır, sunucuya gitmez. Gerçek üretim için `--submit`.

```bash
# text -> geometry (50k yüz, A-pose)
hy3d geo --prompt "a rusty metal bucket, single object, plain background" --face-count 50k --apose --submit --out raw/

# image -> geometry (önce görseli sitenin upload ucuna yüklemiş olman gerekir)
hy3d geo --image "https://.../ref.png" --submit --out raw/

# mevcut bir geo işine doku bas
hy3d tex --from rusty_bucket --prompt "rusted galvanized steel, chipped paint" --submit --out raw/

# iskelet bağla (bone binding + skinning); std A/T-pose insansı karakter
hy3d rig --from hero --submit --wait --out raw/

# animasyon şablonu uygula (önce rig gerekir)
hy3d motions                                   # 47 şablon: uid + isim
hy3d anim --from hero --motion "Roundhouse Kick" --submit --wait --out raw/
hy3d anim --from hero --motion 0a5a02efef6578e2115c3bc2592ec57e --submit

# durum
hy3d jobs                  # son işler
hy3d jobs bucket           # isim/id filtresi
hy3d show <worksId>        # ham JSON
hy3d wait <worksId> --out raw/
hy3d download <worksId> --out raw/ --format fbx
```

`<worksId>` yerine defterdeki isim de kullanılabilir (`--name` ile verdiğin isim).

### İndirme sonrası dönüştürme (PSX hattı)

```bash
hy3d download smoke_crate --out raw/ \
  --post-convert "cd ~/toprak/psx-horror-vol1 && python3 scripts/batch_convert.py --name {name} --file {file}"
```

`{name}`, `{file}`, `{dir}` yerine konur; aynı değerler `HY3D_NAME`, `HY3D_FILE`,
`HY3D_DIR` ortam değişkenlerinde de var. `batch` içinde de kullanılabilir.

### Batch

```bash
hy3d batch props.json              # ne göndereceğini yazar (dry-run)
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

- `--keep-going`: bir iş patlarsa kalanlar devam eder.
- Defter sayesinde aynı isim ikinci kez **gönderilmez**; yarım kalan iş `wait` ile toparlanır.
- `image` alanı verilirse text yerine image2geometry ucuna gider.

## MCP (Model Context Protocol)

`hy3d-mcp` aynı oturumu ve hattı MCP araçları olarak sunar (stdio). Araçlar:
`hy3d_status`, `hy3d_list_works`, `hy3d_get_work`, `hy3d_motions`,
`hy3d_generate_geometry`, `hy3d_texture`, `hy3d_rig`, `hy3d_animate`,
`hy3d_wait`, `hy3d_download`.

Bir MCP istemcisine eklemek için:

```json
{
  "mcpServers": {
    "hy3d": {
      "command": "/home/toprak/toprak/hy3d-cli/.venv/bin/hy3d-mcp"
    }
  }
}
```

Doğrudan denemek için: `hy3d-mcp` (stdio; elle çalıştırınca JSON-RPC bekler).

## Notlar / sınırlar

- Kota: sitede "100 times/day". `auth status` kalan hakkı gösterir.
- **rig**: yalnızca standart A/T-pose insansı karakterler; model 500k yüzü geçemez
  ve doku gibi sonraki (post-node) adımlardan gelen bir işten iskelet çıkarılamaz.
- **anim**: `rig` çıktısı (7. pipeline) gerekir; aynı şablona ikinci kez izin
  verilmez. Çıktı `motionRetargetRsp.historyFbxUrl[motionType]` altındadır.
- `--format` yalnızca sunucunun zaten ürettiği dosyalardan seçer (`fbx`, `glb`).
  Başka format (obj/usdz) için sitenin `resource/download` dönüştürücüsü gerekir; henüz bağlı değil.
- Başarı **her zaman** `get_works_list` cevabındaki `status=2` + dosya URL'i ile doğrulanır;
  "istek gitti" başarı sayılmaz.
- Site arayüzü/uçları değişirse kırılabilir. Oturum veya uç hatasında `hy3d doctor` ile başla.
- Hesap riski kullanıcıda: site otomatik erişimi kısıtlarsa sorumluluk sende.
