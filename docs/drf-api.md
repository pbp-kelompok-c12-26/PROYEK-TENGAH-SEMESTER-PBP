# API Django REST Framework — SwapDrobe

Semua endpoint API berada di bawah `/api/` dan menggunakan JSON. Unggahan foto
tetap menggunakan `multipart/form-data`. Tidak ada perubahan model atau migrasi
untuk API ini.

Setiap endpoint adalah class `APIView` DRF yang langsung didaftarkan di
`api_urls.py` lewat `SomeAPIView.as_view()` (tanpa function wrapper).

## Autentikasi dan CSRF

Mengikuti Tutorial 10, `DEFAULT_AUTHENTICATION_CLASSES` berisi:

1. `TokenAuthentication` untuk aplikasi mobile. Login lewat `POST /auth/login/`
   (atau `POST /auth/token/`, view bawaan `obtain_auth_token`), lalu kirim header
   `Authorization: Token <key>` di setiap request. `POST /auth/logout/` menghapus
   token (204). Request tanpa token/token salah mendapat `401`.
2. `SessionAuthentication` untuk JavaScript halaman web, yang memakai sesi login
   yang sama dengan halaman SwapDrobe.

View tidak menulis `authentication_classes` sendiri supaya setting global ini
berlaku. Endpoint katalog listing dapat dibaca tanpa login; semua endpoint
wardrobe, outfit, kalender, dan swap request memerlukan login.

Untuk `POST`, `PUT`, `PATCH`, dan `DELETE` dari browser, kirim cookie sesi dan
header `X-CSRFToken` dari token `{% csrf_token %}`/cookie CSRF. Request dengan
token tidak memerlukan CSRF. Jangan gunakan `csrf_exempt`.

## Dokumentasi interaktif (OpenAPI)

Skema OpenAPI 3 dibuat otomatis oleh `drf-spectacular` dari serializer dan
anotasi di `PROJECTS/api_schema.py`:

| URL | Isi |
| --- | --- |
| `/api/docs/` | Swagger UI (bisa mencoba request langsung setelah login) |
| `/api/redoc/` | Dokumentasi ReDoc |
| `/api/schema/` | File skema OpenAPI (YAML; `?format=json` untuk JSON) |

Periksa skema dengan `manage.py spectacular --validate --file NUL` (harus tanpa
error dan warning).

## Format error standar

Semua error di bawah `/api/` memakai format yang sama
(`PROJECTS/api_errors.py`):

```json
{
  "ok": false,
  "code": 400,
  "error": "validation_error",
  "detail": "Periksa kembali isian yang ditandai.",
  "errors": {"shoe_size": ["Wajib diisi untuk sepatu."]}
}
```

- `error`: `validation_error`, `not_authenticated`, `permission_denied`,
  `not_found`, `method_not_allowed`, `conflict`, `throttled`, `server_error`.
- `detail`: pesan yang bisa langsung ditampilkan; `errors`: error per field
  (kosong kalau bukan error validasi).
- Dipasang lewat `EXCEPTION_HANDLER` DRF (exception validasi/401/403/404/429 dan
  exception tak terduga → 500 JSON, tercatat di log) dan `ApiErrorMiddleware`
  (respons error yang dikembalikan langsung oleh view, mis. 409).

## Rate limit

DRF throttling (`PROJECTS/throttles.py`), batas bisa diubah lewat env:

| Scope | Default | Env |
| --- | --- | --- |
| Tamu (per IP) | 60/menit | `API_RATE_ANON` |
| User login (semua request) | 300/menit | `API_RATE_USER` |
| User login, request tulis (POST/PUT/PATCH/DELETE) | 30/menit | `API_RATE_USER_WRITE` |

Melebihi batas → `429` dengan header `Retry-After` dan `error: "throttled"`.

## Endpoint

| Method | Endpoint | Fungsi |
| --- | --- | --- |
| GET, POST | `/api/digital-wardrobe/items/` | Daftar/tambah pakaian milik sendiri |
| GET, PUT, PATCH, DELETE | `/api/digital-wardrobe/items/<id>/` | Detail dan CRUD pakaian sendiri |
| GET, POST | `/api/digital-wardrobe/outfits/` | Daftar/buat outfit sendiri |
| GET, PUT, PATCH, DELETE | `/api/digital-wardrobe/outfits/<id>/` | CRUD outfit sendiri |
| GET, POST | `/api/items-for-swap/` | Katalog publik / tawarkan pakaian sendiri |
| GET | `/api/items-for-swap/mine/` | Semua listing milik sendiri |
| GET, PUT, PATCH, DELETE | `/api/items-for-swap/<id>/` | Detail publik atau kelola listing sendiri |
| GET, POST | `/api/swap-requests/` | Daftar request yang terlihat / ajukan request |
| GET, PUT, PATCH, DELETE | `/api/swap-requests/<id>/` | Detail, edit pengirim, atau hapus sesuai peran/status |
| POST | `/api/swap-requests/<id>/respond/` | Pemilik menerima/menolak: `{"action":"accept"}` atau `reject` |
| POST | `/api/swap-requests/<id>/confirm/` | Pihak swap memilih `{"choice":"done"}` atau `cancel` |
| GET, POST | `/api/outfit-calendar/schedules/` | Daftar/buat jadwal sendiri |
| GET, PUT, PATCH, DELETE | `/api/outfit-calendar/schedules/<id>/` | CRUD jadwal sendiri |
| GET | `/api/home/catalog/` | Katalog Jelajahi (filter, urutan, 12 per halaman) |
| GET | `/api/home/liked/` | Pakaian yang disukai |
| POST | `/api/home/items-for-swap/<id>/like/` | Suka / batal suka listing |

Endpoint autentikasi (`/auth/login/`, `/auth/token/`, `/auth/register/`,
`/auth/logout/`, `/auth/profile/`) ada di `accounts/auth_views.py`, sedangkan
endpoint akun mobile (`/auth/profile/edit/`, `/auth/profile/listings/`,
`/auth/password/`, `/auth/delete/`, `/auth/u/<username>/`) ada di
`accounts/account_api.py`. Semuanya class `APIView` DRF dan memakai format error
yang sama.

Field server-managed—pemilik pakaian/listing, status dan waktu swap, status
listing, catatan kepemilikan, serta snapshot jadwal—bersifat read-only. Serializer
memakai kembali aturan model/form yang sudah ada: pakaian harus milik user,
listing harus aktif, request hanya boleh diproses oleh pihak yang tepat, dan
transisi `pending → awaiting_exchange → completed/rejected` tetap melalui method
model yang sudah digunakan halaman web.

## Menjalankan dan menguji

```powershell
.\env\Scripts\python.exe -m pip install -r requirements.txt
.\env\Scripts\python.exe manage.py check
.\env\Scripts\python.exe manage.py test PROJECTS.test_api PROJECTS.tests_api_infra
.\env\Scripts\python.exe manage.py spectacular --validate --file NUL
```

`PROJECTS.test_api` memakai `APIClient` dan meliputi CRUD (termasuk PUT dan
bulk-delete wardrobe), validasi, pengguna anonim, kepemilikan/peran, transisi
swap, calculated/read-only fields, serta CSRF sesi.

Interaksi modal wardrobe yang sebelumnya memakai `fetch`/HTMX untuk operasi
tulis sekarang mengirim `FormData` ke endpoint DRF. Response serializer error
ditampilkan sebagai toast; response sukses memuat ulang halaman sehingga
komponen kartu dan kolase lama tetap memakai markup/CSS yang sama.
