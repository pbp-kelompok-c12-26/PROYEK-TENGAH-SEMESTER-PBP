"""
View modul Digital Wardrobe (Lemari Saya).

Alur setiap request: urls.py -> decorator keamanan (security.py) -> view -> form/model -> balasan.
Satu view bisa membalas 3 macam:
- halaman HTML biasa / redirect (tanpa JavaScript, fallback),
- JSON (request AJAX dari modal tambah/edit, lihat static/digital_wardrobe/js/),
- potongan HTML untuk HTMX (filter, tab, load more, hapus tanpa reload).

Pakaian: index & item_detail (Read), item_create (Create), item_update (Update),
         item_delete & item_bulk_delete (Delete).
Outfit : outfit_detail (Read), outfit_create (Create), outfit_update (Update), outfit_delete (Delete).
"""
import json

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_POST

from .forms import ClothingItemForm, OutfitForm
from .models import ClothingItem, Outfit
from .security import owner_required, rate_limit, wardrobe_login_required

PAGE_SIZE = 12   # jumlah kartu pakaian per "halaman" (ditambah 12 tiap klik "Muat lebih banyak")
# Batas request yang mengubah data (decorator @rate_limit, lihat security.py)
WRITE_LIMIT = 30      # tambah / edit / hapus per user per menit
BULK_LIMIT = 10       # hapus banyak per user per menit
BULK_DELETE_LIMIT = 50  # maksimal pakaian per sekali hapus banyak

# Pilihan urutan: kunci di URL (?sort=...) -> (field untuk order_by, teks tampilan)
SORT_OPTIONS = {
    'newest': ('-created_at', 'Terbaru'),
    'oldest': ('created_at', 'Terlama'),
    'name': ('name', 'Nama A–Z'),
}

BULAN = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli',
         'Agustus', 'September', 'Oktober', 'November', 'Desember']


def format_tanggal(value):
    """Format tanggal ke bahasa Indonesia, mis. '15 Oktober 2026'."""
    if not value:
        return ''
    if hasattr(value, 'astimezone'):
        value = timezone.localtime(value)
    return f'{value.day} {BULAN[value.month - 1]} {value.year}'


def is_ajax(request):
    """True kalau request dikirim lewat fetch/AJAX (modal), bukan buka halaman biasa."""
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


# ---------- HTMX (filter, tab, & hapus tanpa reload; lihat static/digital_wardrobe/js/htmx-events.js) ----------
# id elemen target (header HX-Target) -> potongan template yang dikirim balik
HX_PARTIALS = {
    'wardrobe-content': 'digital_wardrobe/partials/wardrobe_content.html',   # tab + isi tab
    'wardrobe-results': 'digital_wardrobe/partials/item_results.html',       # grid pakaian + footer
}

# Dengan fungsi ini, satu view di Django bisa bersikap fleksibel: kalau diakses biasa lewat browser, 
# dia akan merender satu halaman penuh (full HTML), tapi kalau diakses lewat HTMX, dia hanya akan 
# mengembalikan potongan halaman (partials) yang diperlukan saja tanpa me-reload seluruh halaman.
def is_htmx(request):
    """True kalau request dikirim oleh HTMX (HTMX selalu menambah header HX-Request: true)."""
    return request.headers.get('HX-Request') == 'true'


def hx_response(content='', event=None, **detail):
    """Respons untuk HTMX + event di header HX-Trigger (ditangkap JavaScript untuk toast & angka total)."""
    response = HttpResponse(content)
    if event:
        response['HX-Trigger'] = json.dumps({event: detail})
    return response


def _auto_open_url(request):
    """
    Modal yang dibuka otomatis lewat query string (fallback tanpa JS / dari halaman lain):
    ?add=1, ?edit=<id>, ?add_outfit=1 (opsional &item=<id>), ?edit_outfit=<id>
    Mengembalikan URL modal yang harus dibuka, atau '' kalau tidak ada.
    id hanya diterima kalau angka DAN milik user ini (pakaian/outfit orang lain diabaikan).
    """
    if request.GET.get('add') == '1':
        return reverse('digital_wardrobe:item_create')
    edit_pk = request.GET.get('edit', '')
    if edit_pk.isdigit() and ClothingItem.objects.in_wardrobe(request.user).filter(pk=edit_pk).exists():
        return reverse('digital_wardrobe:item_update', args=[int(edit_pk)])
    if request.GET.get('add_outfit') == '1':
        url = reverse('digital_wardrobe:outfit_create')
        item_pk = request.GET.get('item', '')
        return f'{url}?item={item_pk}' if item_pk.isdigit() else url
    outfit_pk = request.GET.get('edit_outfit', '')
    if outfit_pk.isdigit() and Outfit.objects.filter(pk=outfit_pk, user=request.user).exists():
        return reverse('digital_wardrobe:outfit_update', args=[int(outfit_pk)])
    return ''


# R -> Read: halaman Lemari Digital (daftar pakaian + filter)
@wardrobe_login_required
def index(request):
    """
    Halaman Lemari Saya: tab Pakaian (grid + filter/cari/urutkan/load more) dan tab Outfit.
    Parameter URL: ?tab=pakaian|outfit, ?show=all|idle, ?category=..., ?q=..., ?sort=..., ?limit=...
    """
    ClothingItem.objects.refresh_idle(request.user)  # is_idle selalu terbaru tiap lemari dibuka
    user_items = ClothingItem.objects.in_wardrobe(request.user)   # hanya isi lemari milik user ini

    # Baca parameter filter dari URL (nilai tidak dikenal -> pakai default)
    tab = request.GET.get('tab', 'pakaian')
    show = request.GET.get('show', 'all')
    category = request.GET.get('category', '')
    query = request.GET.get('q', '').strip()
    sort = request.GET.get('sort', 'newest')
    if sort not in SORT_OPTIONS:
        sort = 'newest'
    # limit = berapa kartu ditampilkan (minimal 12); bukan angka -> 12
    try:
        limit = max(PAGE_SIZE, int(request.GET.get('limit', PAGE_SIZE)))
    except ValueError:
        limit = PAGE_SIZE

    # Rangkai filter satu per satu (query baru benar-benar jalan saat datanya dipakai)
    items = user_items
    if show == 'idle':
        items = items.filter(is_idle=True)
    if category in dict(ClothingItem.CATEGORY_CHOICES):
        items = items.filter(category=category)
    if query:
        # Cari di nama ATAU deskripsi, tidak peka huruf besar/kecil
        items = items.filter(Q(name__icontains=query) | Q(description__icontains=query))
    
    # Tandai pakaian yang sedang terlibat swap request aktif (tombol edit/hapus dikunci di kartu)
    from swap_requests.models import SwapRequest
    active_requests = SwapRequest.objects.filter(
        status__in=(SwapRequest.PENDING, SwapRequest.AWAITING),
    ).filter(Q(requested_item_id=OuterRef('pk')) | Q(offered_item_id=OuterRef('pk')))
    # annotate: hitung jumlah outfit & status kunci untuk SEMUA kartu dalam satu query (bukan per kartu)
    items = items.annotate(
        outfit_total=Count('outfits'),
        swap_request_locked=Exists(active_requests),
    ).order_by(SORT_OPTIONS[sort][0])

    filtered_total = items.count()
    # URL tombol "Muat lebih banyak": filter yang sama, limit ditambah 12
    params = request.GET.copy()
    params['limit'] = limit + PAGE_SIZE

    # Data tab Outfit hanya diambil kalau tab itu yang dibuka
    outfits = []
    if tab == 'outfit':
        today = timezone.localdate()
    
        # 1. Ambil query databasenya terlebih dahulu dan simpan ke variabel
        queryset = Outfit.objects.filter(user=request.user).prefetch_related('items').annotate(
            upcoming_total=Count('schedules', filter=Q(schedules__date__gt=today), distinct=True),
            history_total=Count('schedules', filter=Q(schedules__date__lte=today), distinct=True),
        )
    
        # 2. Lakukan perulangan (loop) biasa untuk memproses setiap item
        for o in queryset:
            processed_outfit = with_tiles(o)
            outfits.append(processed_outfit)

    # Data yang dikirim ke template
    context = {
        'tab': tab,
        'outfits': outfits,
        'show': show,
        'category': category,
        'query': query,
        'sort': sort,
        'items': items[:limit],                      # [:limit] = LIMIT di SQL, bukan ambil semua
        'filtered_total': filtered_total,
        'shown_count': min(limit, filtered_total),
        'has_more': filtered_total > limit,
        'more_url': f'?{params.urlencode()}',
        'is_filtered': bool(query or category or show == 'idle'),
        'category_choices': ClothingItem.CATEGORY_CHOICES,
        'sort_choices': [(key, label) for key, (_, label) in SORT_OPTIONS.items()],
        'total_items': user_items.count(),
        'total_outfits': Outfit.objects.filter(user=request.user).count(),
        'total_for_swap': ClothingItem.objects.listed_for_swap(request.user).count(),
        'auto_open_url': _auto_open_url(request),
    }
    template = 'digital_wardrobe/index.html'
    # Request HTMX (filter / cari / urutkan / muat lebih banyak / pindah tab): kirim potongannya saja.
    # Saat tombol Back memulihkan riwayat (HX-History-Restore-Request), kirim halaman penuh.
    if is_htmx(request) and not request.headers.get('HX-History-Restore-Request'):
        template = HX_PARTIALS.get(request.headers.get('HX-Target'), template)
    response = render(request, template, context)
    patch_vary_headers(response, ['HX-Request', 'HX-Target'])   # cache browser membedakan halaman penuh & potongan
    return response


LISTED_MESSAGE = '"{name}" sedang ditawarkan di Items for Swap. Kelola dari Item Swap Saya, atau kembalikan dulu ke lemari.'


def _listed_response(request, item):
    """Pakaian yang sedang ditawarkan tidak dikelola dari wardrobe.
    AJAX -> JSON status 409 (Conflict); biasa -> pesan + kembali ke lemari."""
    message = LISTED_MESSAGE.format(name=item.name)
    if is_ajax(request):
        return JsonResponse({'ok': False, 'message': message}, status=409)
    messages.info(request, message)
    return redirect('digital_wardrobe:index')


# Alamat lama daftar pakaian diarahkan ke halaman Lemari Digital
@wardrobe_login_required
def item_list(request):
    return redirect('digital_wardrobe:index')


# R -> Read: detail 1 pakaian
@wardrobe_login_required
@owner_required(ClothingItem, 'pakaian')
def item_detail(request, pk):
    """Halaman detail satu pakaian (info, ukuran, terakhir dipakai, outfit yang memakainya)."""
    # Filter user=request.user: pakaian orang lain tidak akan pernah ditemukan (404)
    item = get_object_or_404(ClothingItem, pk=pk, user=request.user)
    # Pakaian yang sudah diarsipkan / sedang ditawarkan tidak punya halaman detail di lemari
    if item.is_deleted:
        messages.info(request, f'"{item.name}" sudah dihapus dari lemarimu.')
        return redirect('digital_wardrobe:index')
    if item.is_listed_for_swap:
        return _listed_response(request, item)
    from swap_requests.models import SwapRequest
    return render(request, 'digital_wardrobe/item_detail.html', {
        'item': item,
        'swap_request_locked': SwapRequest.objects.has_active_request(item),
        'added_label': format_tanggal(item.created_at),
        'last_worn_label': format_tanggal(item.last_worn_date),
        'outfit_count': item.outfits.count(),
        'item_outfits': item.outfits.all()[:6],   # tampilkan maksimal 6 outfit
    })


def _form_modal(request, form, item=None):
    """HTML modal form pakaian (dikirim lewat JSON). item=None -> modal tambah, ada item -> modal edit."""
    return render_to_string('digital_wardrobe/partials/item_form_modal.html', {
        'form': form,
        'item': item,
        'action_url': reverse('digital_wardrobe:item_update', args=[item.pk]) if item
        else reverse('digital_wardrobe:item_create'),
    }, request=request)


def _card(request, item):
    """HTML satu kartu pakaian, untuk disisipkan/diganti di grid tanpa reload."""
    # Isi atribut yang di index dihitung lewat annotate, supaya template kartu sama
    item.outfit_total = item.outfits.count()
    from swap_requests.models import SwapRequest
    item.swap_request_locked = SwapRequest.objects.has_active_request(item)
    return render_to_string('digital_wardrobe/partials/item_card.html', {'item': item}, request=request)


# C -> Create: menambahkan pakaian baru (modal, tanpa reload)
@wardrobe_login_required
@rate_limit('wardrobe-write', WRITE_LIMIT)
def item_create(request):
    """
    Tambah pakaian.
    GET  -> kirim HTML modal form kosong.
    POST -> validasi form; valid: simpan & kirim kartu baru, tidak valid: kirim modal + pesan error.
    Tanpa AJAX (fallback) selalu diarahkan ke halaman lemari dengan ?add=1.
    """
    if request.method == 'POST':
        # request.FILES wajib disertakan karena ada upload foto
        form = ClothingItemForm(request.POST, request.FILES)
        if form.is_valid():
            item = form.save(commit=False)   # buat objek, BELUM disimpan ke database
            item.user = request.user         # pemilik diisi dari user yang login (tidak dari form)
            item.save()                      # baru disimpan
            if is_ajax(request):
                # Kartu baru + total terbaru, supaya kartu langsung muncul tanpa reload
                return JsonResponse({
                    'ok': True,
                    'card_html': _card(request, item),
                    'total_items': ClothingItem.objects.in_wardrobe(request.user).count(),
                    'message': f'"{item.name}" masuk ke lemarimu.',
                })
            messages.success(request, f'"{item.name}" masuk ke lemarimu.')
            return redirect('digital_wardrobe:index')
        # Form tidak valid: status 400 + modal berisi pesan error di bawah tiap input
        if is_ajax(request):
            return JsonResponse({'ok': False, 'modal_html': _form_modal(request, form)}, status=400)
        return redirect(f"{reverse('digital_wardrobe:index')}?add=1")

    # GET: buka modal tambah pakaian
    if is_ajax(request):
        return JsonResponse({'ok': True, 'modal_html': _form_modal(request, ClothingItemForm())})
    return redirect(f"{reverse('digital_wardrobe:index')}?add=1")


# U -> Update: mengubah informasi pakaian (modal)
@wardrobe_login_required
@rate_limit('wardrobe-write', WRITE_LIMIT)
@owner_required(ClothingItem, 'pakaian')
def item_update(request, pk):
    """
    Edit pakaian. Alurnya sama dengan item_create, bedanya form memakai instance=item
    sehingga yang diubah baris yang sudah ada (bukan membuat baru).
    Ditolak (409) kalau pakaian sedang ditawarkan atau sedang dipakai swap request.
    """
    # Hanya pakaian aktif milik user ini
    item = get_object_or_404(ClothingItem.objects.active(), pk=pk, user=request.user)
    if item.is_listed_for_swap:
        return _listed_response(request, item)
    from swap_requests.models import SwapRequest
    # Pakaian yang sedang dalam proses tukar tidak boleh diubah (data request bisa jadi tidak cocok)
    if SwapRequest.objects.has_active_request(item):
        message = (f'"{item.name}" sedang dipakai dalam swap request, jadi belum bisa diedit. '
                   'Batalkan request terlebih dahulu.')
        if is_ajax(request):
            return JsonResponse({'ok': False, 'message': message}, status=409)
        messages.error(request, message)
        return redirect('digital_wardrobe:item_detail', pk=item.pk)
    if request.method == 'POST':
        # instance=item -> form mengisi & mengubah pakaian ini
        form = ClothingItemForm(request.POST, request.FILES, instance=item)
        if form.is_valid():
            item = form.save()   # langsung simpan (pemilik tidak berubah, jadi tidak perlu commit=False)
            if is_ajax(request):
                # Kartu versi terbaru untuk menggantikan kartu lama di grid
                return JsonResponse({
                    'ok': True,
                    'pk': item.pk,
                    'card_html': _card(request, item),
                    'message': 'Perubahan tersimpan.',
                })
            messages.success(request, 'Perubahan tersimpan.')
            return redirect('digital_wardrobe:item_detail', pk=item.pk)
        if is_ajax(request):
            return JsonResponse({'ok': False, 'modal_html': _form_modal(request, form, item)}, status=400)
        return redirect(f"{reverse('digital_wardrobe:index')}?edit={item.pk}")

    # GET: modal edit yang sudah terisi data pakaian
    if is_ajax(request):
        return JsonResponse({'ok': True, 'modal_html': _form_modal(request, ClothingItemForm(instance=item), item)})
    return redirect(f"{reverse('digital_wardrobe:index')}?edit={item.pk}")


# D -> Delete: menghapus pakaian dari wardrobe
@wardrobe_login_required
@require_POST
@rate_limit('wardrobe-write', WRITE_LIMIT)
@owner_required(ClothingItem, 'pakaian')
def item_delete(request, pk):
    """
    Hapus satu pakaian (hanya POST, dilindungi CSRF).
    Aturan arsip / hapus permanen ada di ClothingItem.remove_from_wardrobe().
    HTMX: balasan kosong = kartu hilang dari grid; event di header HX-Trigger memunculkan toast.
    """
    item = get_object_or_404(ClothingItem.objects.active(), pk=pk, user=request.user)

    # Cegah data yatim di modul Items for Swap / Swap Request (panduan §2.3)
    if item.is_listed_for_swap:
        message = LISTED_MESSAGE.format(name=item.name)
        if is_htmx(request):   # kartu dihapus dari grid (memang tidak lagi ada di lemari)
            return hx_response('', 'wardrobe:delete-failed', message=message)
        messages.error(request, message)
        return redirect('digital_wardrobe:index')
    from swap_requests.models import SwapRequest
    if SwapRequest.objects.has_active_request(item):
        message = f'"{item.name}" sedang dipakai dalam swap request. Batalkan request terlebih dahulu sebelum menghapusnya.'
        if is_htmx(request):   # kartu dikembalikan (dengan status terkunci terbaru)
            return hx_response(_card(request, item), 'wardrobe:delete-failed', message=message)
        messages.error(request, message)
        return redirect('digital_wardrobe:item_detail', pk=item.pk)

    name = item.name   # disimpan dulu, karena setelah dihapus permanen objeknya sudah tidak ada di database
    try:
        result = item.remove_from_wardrobe()   # 'archived' atau 'deleted'
    except ValidationError as error:
        # Jaga-jaga: swap request baru masuk di antara pengecekan di atas dan penghapusan
        message = ' '.join(error.messages)
        if is_htmx(request):
            return hx_response(_card(request, item), 'wardrobe:delete-failed', message=message)
        messages.error(request, message)
        return redirect('digital_wardrobe:item_detail', pk=item.pk)
    # Pesan berbeda: kalau diarsipkan, user diberi tahu pakaian masih tampil di outfit & kalender
    if result == 'archived':
        message = (f'"{name}" sudah dihapus dari lemarimu. '
                   'Di outfit & Kalender Outfit, pakaian ini tetap tampil dengan status "Sudah dihapus dari lemari".')
    else:
        message = f'"{name}" sudah dihapus dari lemarimu.'
    if is_htmx(request):   # HTMX mengganti kartu dengan respons kosong = kartu hilang
        return hx_response('', 'wardrobe:deleted', kind='item', message=message,
                           total=ClothingItem.objects.in_wardrobe(request.user).count())
    messages.success(request, message)
    return redirect('digital_wardrobe:index')


# D -> Delete banyak sekaligus (bulk delete) dari mode "Pilih" di Lemari Saya
@wardrobe_login_required
@require_POST
@rate_limit('wardrobe-bulk', BULK_LIMIT)
def item_bulk_delete(request):
    """
    Hapus banyak pakaian sekaligus (mode "Pilih" di Lemari Saya).
    Validasi jumlah di sini; aturan hapus per pakaian ada di ClothingItemQuerySet.remove_many().
    """
    # Ambil id yang dicentang; buang yang bukan angka; set = otomatis buang yang dobel
    ids = {int(value) for value in request.POST.getlist('items') if value.isdigit()}
    if not ids:
        error = 'Pilih minimal 1 pakaian yang ingin dihapus.'
    elif len(ids) > BULK_DELETE_LIMIT:
        error = f'Maksimal {BULK_DELETE_LIMIT} pakaian sekali hapus.'
    else:
        error = ''
    if error:
        if is_ajax(request):
            return JsonResponse({'ok': False, 'message': error}, status=400)
        messages.error(request, error)
        return redirect('digital_wardrobe:index')

    # remove_many hanya menyentuh pakaian di lemari user ini (id milik orang lain dihitung not_found)
    result = ClothingItem.objects.remove_many(request.user, ids)
    removed = result['archived'] + result['deleted']
    # Susun pesan ringkasan: berapa dihapus, berapa dilewati, berapa tidak ditemukan
    parts = [f'{len(removed)} pakaian dihapus dari lemarimu.' if removed else 'Tidak ada pakaian yang dihapus.']
    if result['skipped']:
        names = ', '.join(f'"{item.name}"' for item in result['skipped'])
        parts.append(f'{len(result["skipped"])} dilewati karena sedang dipakai dalam swap request: {names}.')
    if result['not_found']:
        parts.append(f'{result["not_found"]} pakaian tidak ditemukan di lemarimu.')
    message = ' '.join(parts)

    if is_ajax(request):
        # JavaScript memakai daftar id ini untuk menghapus kartu dari grid
        return JsonResponse({
            'ok': True,
            'removed': [item.pk for item in removed],
            'skipped': [item.pk for item in result['skipped']],
            'total_items': ClothingItem.objects.in_wardrobe(request.user).count(),
            'message': message,
        })
    (messages.success if removed else messages.info)(request, message)
    return redirect('digital_wardrobe:index')


# ======================================================================
# KOLEKSI OUTFIT
# ======================================================================

def outfit_items_for(outfit):
    """Pakaian di outfit, ditandai pemilik outfit-nya supaya status swap terbaca benar."""
    return [item.seen_by(outfit.user_id) for item in outfit.items.all()]


def schedule_counts(outfit):
    """(jadwal mendatang, riwayat jadwal) outfit ini di Kalender Outfit."""
    if hasattr(outfit, 'upcoming_total'):
        return outfit.upcoming_total, outfit.history_total
    today = timezone.localdate()
    schedules = outfit.schedules.all()
    return schedules.filter(date__gt=today).count(), schedules.filter(date__lte=today).count()


def with_tiles(outfit):
    """Tambahkan atribut `tiles` (maks. 5 pakaian) untuk kolase kartu outfit.
    Susunan kolase diatur CSS lewat class .wd-collage--<jumlah pakaian>."""
    items = outfit_items_for(outfit)[:Outfit.MAX_ITEMS]
    outfit.tiles = [{'item': item} for item in items]
    outfit.item_total = len(items)
    outfit.unavailable_total = sum(1 for item in items if item.is_swapped_away)
    outfit.listed_total = sum(1 for item in items
                              if item.is_listed_for_swap and not item.is_deleted and not item.is_swapped_away)
    outfit.deleted_total = sum(1 for item in items if item.is_deleted and not item.is_swapped_away)
    outfit.upcoming_total, outfit.history_total = schedule_counts(outfit)
    return outfit


def _outfit_card(request, outfit):
    """HTML satu kartu outfit, untuk disisipkan/diganti tanpa reload."""
    return render_to_string('digital_wardrobe/partials/outfit_card.html',
                            {'outfit': with_tiles(outfit)}, request=request)


# Kartu HTML untuk UI tanpa reload: data ditulis lewat API DRF (serializer = satu-satunya
# kontrak tulis), lalu JS mengambil kartu yang dirender server di sini dan menyisipkannya ke grid.
@wardrobe_login_required
@owner_required(ClothingItem, 'pakaian')
def item_card(request, pk):
    item = get_object_or_404(ClothingItem.objects.active(), pk=pk, user=request.user)
    return JsonResponse({
        'ok': True,
        'card_html': _card(request, item),
        'total_items': ClothingItem.objects.in_wardrobe(request.user).count(),
    })


@wardrobe_login_required
@owner_required(Outfit, 'outfit')
def outfit_card(request, pk):
    outfit = get_object_or_404(Outfit.objects.prefetch_related('items'), pk=pk, user=request.user)
    return JsonResponse({
        'ok': True,
        'card_html': _outfit_card(request, outfit),
        'total_outfits': Outfit.objects.filter(user=request.user).count(),
    })


def _outfit_modal(request, form, outfit=None):
    """HTML modal form outfit. outfit=None -> modal tambah, ada outfit -> modal edit."""
    # id pakaian yang sedang dicentang (supaya centangnya tetap ada saat modal dikirim ulang karena error)
    value = form['items'].value() or []
    selected = {int(pk) for pk in value if str(pk).isdigit()}
    return render_to_string('digital_wardrobe/partials/outfit_form_modal.html', {
        'form': form,
        'outfit': outfit,
        'wardrobe_items': [item.seen_by(outfit.user_id if outfit else request.user.pk)
                           for item in form.fields['items'].queryset],
        'selected_ids': selected,
        'max_items': Outfit.MAX_ITEMS,
        'action_url': reverse('digital_wardrobe:outfit_update', args=[outfit.pk]) if outfit
        else reverse('digital_wardrobe:outfit_create'),
    }, request=request)


# C -> Create: membuat outfit dari maksimal 5 pakaian
@wardrobe_login_required
@rate_limit('wardrobe-write', WRITE_LIMIT)
def outfit_create(request):
    """
    Buat outfit. Alurnya sama dengan item_create (GET = modal, POST = validasi & simpan).
    OutfitForm menerima user supaya pilihan pakaian dibatasi ke lemari user ini.
    """
    if request.method == 'POST':
        form = OutfitForm(request.POST, user=request.user)
        if form.is_valid():
            outfit = form.save(commit=False)   # belum disimpan
            outfit.user = request.user         # pemilik dari user yang login
            outfit.save()                      # simpan dulu supaya outfit punya id
            form.save_m2m()                    # baru simpan relasi many-to-many (pakaian yang dicentang)
            if is_ajax(request):
                return JsonResponse({
                    'ok': True,
                    'kind': 'outfit',
                    'card_html': _outfit_card(request, outfit),
                    'total_outfits': Outfit.objects.filter(user=request.user).count(),
                    'redirect': f"{reverse('digital_wardrobe:index')}?tab=outfit",
                    'message': f'Outfit "{outfit.name}" tersimpan.',
                })
            messages.success(request, f'Outfit "{outfit.name}" tersimpan.')
            return redirect(f"{reverse('digital_wardrobe:index')}?tab=outfit")
        if is_ajax(request):
            return JsonResponse({'ok': False, 'modal_html': _outfit_modal(request, form)}, status=400)
        return redirect(f"{reverse('digital_wardrobe:index')}?tab=outfit&add_outfit=1")

    # Pakaian yang langsung terpilih, mis. dari tombol "Pakai untuk Outfit" di detail pakaian
    # (hanya kalau id-nya angka dan pakaian itu ada di lemari user ini)
    initial = {}
    item_pk = request.GET.get('item', '')
    if item_pk.isdigit() and ClothingItem.objects.in_wardrobe(request.user).filter(pk=item_pk).exists():
        initial['items'] = [int(item_pk)]
    form = OutfitForm(initial=initial, user=request.user)

    if is_ajax(request):
        return JsonResponse({'ok': True, 'modal_html': _outfit_modal(request, form)})
    query = f'&item={item_pk}' if item_pk.isdigit() else ''
    return redirect(f"{reverse('digital_wardrobe:index')}?tab=outfit&add_outfit=1{query}")


# R -> Read: detail outfit
@wardrobe_login_required
@owner_required(Outfit, 'outfit')
def outfit_detail(request, pk):
    """Halaman detail outfit: daftar pakaian beserta statusnya dan jumlah jadwal di Kalender Outfit."""
    outfit = get_object_or_404(Outfit.objects.prefetch_related('items'), pk=pk, user=request.user)
    outfit_items = outfit_items_for(outfit)
    upcoming_total, history_total = schedule_counts(outfit)
    # has_*: untuk menampilkan catatan di halaman kalau ada pakaian yang ditawarkan/dihapus/sudah di-swap
    return render(request, 'digital_wardrobe/outfit_detail.html', {
        'outfit': outfit,
        'outfit_items': outfit_items,
        'has_listed': any(item.status_label == 'Sedang ditawarkan' for item in outfit_items),
        'has_deleted': any(item.status_label == 'Sudah dihapus dari lemari' for item in outfit_items),
        'has_unavailable': any(item.is_swapped_away for item in outfit_items),
        'added_label': format_tanggal(outfit.created_at),
        'upcoming_total': upcoming_total,
        'history_total': history_total,
    })


# U -> Update: mengubah informasi / susunan outfit
@wardrobe_login_required
@rate_limit('wardrobe-write', WRITE_LIMIT)
@owner_required(Outfit, 'outfit')
def outfit_update(request, pk):
    """Edit outfit (nama, deskripsi, susunan pakaian). Alurnya sama dengan item_update."""
    outfit = get_object_or_404(Outfit, pk=pk, user=request.user)
    if request.method == 'POST':
        form = OutfitForm(request.POST, instance=outfit, user=request.user)
        if form.is_valid():
            outfit = form.save()   # save() tanpa commit=False sudah sekaligus menyimpan relasi many-to-many
            if is_ajax(request):
                return JsonResponse({
                    'ok': True,
                    'kind': 'outfit',
                    'pk': outfit.pk,
                    'card_html': _outfit_card(request, outfit),
                    'message': 'Perubahan outfit tersimpan.',
                })
            messages.success(request, 'Perubahan outfit tersimpan.')
            return redirect('digital_wardrobe:outfit_detail', pk=outfit.pk)
        if is_ajax(request):
            return JsonResponse({'ok': False, 'modal_html': _outfit_modal(request, form, outfit)}, status=400)
        return redirect(f"{reverse('digital_wardrobe:index')}?tab=outfit&edit_outfit={outfit.pk}")

    if is_ajax(request):
        form = OutfitForm(instance=outfit, user=request.user)
        return JsonResponse({'ok': True, 'modal_html': _outfit_modal(request, form, outfit)})
    return redirect(f"{reverse('digital_wardrobe:index')}?tab=outfit&edit_outfit={outfit.pk}")


# D -> Delete: menghapus outfit (pakaian di dalamnya tetap ada di lemari)
@wardrobe_login_required
@require_POST
@rate_limit('wardrobe-write', WRITE_LIMIT)
@owner_required(Outfit, 'outfit')
def outfit_delete(request, pk):
    """Hapus outfit (hanya POST). Pakaiannya TIDAK ikut terhapus, hanya hubungannya yang hilang."""
    outfit = get_object_or_404(Outfit, pk=pk, user=request.user)
    name = outfit.name
    # Jadwal mendatang ikut dihapus; riwayat (hari ini & sebelumnya) tetap ada di Kalender Outfit.
    upcoming = outfit.schedules.filter(date__gt=timezone.localdate())
    removed = upcoming.count()
    upcoming.delete()
    outfit.delete()
    note = f' {removed} jadwal mendatang di Kalender Outfit ikut dihapus.' if removed else ''
    message = f'Outfit "{name}" sudah dihapus. Pakaiannya tetap ada di lemarimu.{note}'
    if is_htmx(request):
        return hx_response('', 'wardrobe:deleted', kind='outfit', message=message,
                           total=Outfit.objects.filter(user=request.user).count())
    messages.success(request, message)
    return redirect(f"{reverse('digital_wardrobe:index')}?tab=outfit")
