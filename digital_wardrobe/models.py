"""
Model modul Digital Wardrobe (Lemari Saya).

Isi file ini:
- ClothingItemQuerySet : helper query untuk SEKUMPULAN pakaian (dipasang ke ClothingItem.objects).
- ClothingItem         : SATU pakaian di lemari user (tabel utama, dipakai juga oleh modul lain).
- Outfit               : kombinasi 1–5 pakaian (relasi many-to-many ke ClothingItem).
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

# ClothingItemQuerySet bukan model, jadi dia tidak punya tabel sendiri. Dia kumpulan helper query untuk ClothingItem (active(),
# in_wardrobe(), remove_many(), dan seterusnya), yang dipasang lewat objects = ClothingItemQuerySet.as_manager(). Outfit tidak
# punya helper seperti ini; dia pakai objects bawaan Django. Method model untuk satu pakaian, QuerySet untuk sekumpulan pakaian,
# dan helper di QuerySet bisa disambung dengan .filter() atau .order_by()
class ClothingItemQuerySet(models.QuerySet):
    """Query bantu yang bisa dipakai juga oleh modul lain."""

    def active(self):
        """Pakaian yang belum dihapus dari lemari."""
        # deleted_at kosong = belum di-soft-delete
        return self.filter(deleted_at__isnull=True)

    def in_wardrobe(self, user):
        """Pakaian yang tampil di Lemari Saya: milik user, belum dihapus, dan tidak sedang ditawarkan di Items for Swap."""
        return self.active().filter(user=user, is_listed_for_swap=False)

    def available_for_swap(self, user):
        """Pakaian yang boleh dipilih untuk ditawarkan di Items for Swap (dipakai modul Items for Swap)."""
        # Sama dengan isi lemari; dibuat nama terpisah supaya maksudnya jelas saat dipakai modul lain.
        return self.in_wardrobe(user)

    def listed_for_swap(self, user):
        """Pakaian milik user yang sedang ditawarkan di Items for Swap."""
        return self.active().filter(user=user, is_listed_for_swap=True)

    def remove_many(self, user, ids):
        """
        Hapus banyak pakaian sekaligus (bulk delete) dengan aturan yang sama seperti
        ClothingItem.remove_from_wardrobe():
        - hanya pakaian di lemari milik `user` (id milik orang lain / tidak ada diabaikan);
        - pakaian yang dipakai swap request Pending/Awaiting dilewati;
        - sudah dipakai di outfit / Kalender Outfit / pernah ditawarkan: diarsipkan (soft-delete);
        - belum pernah dipakai: dihapus permanen beserta fotonya.
        Jumlah query tetap (tidak bertambah per pakaian) dan semuanya dalam satu transaksi.
        Mengembalikan dict berisi daftar pakaian: archived, deleted, skipped, dan jumlah not_found.
        """
        # Import di dalam method untuk mencegah circular import (swap_requests juga meng-import model ini).
        from swap_requests.models import SwapRequest

        ids = set(ids)  # buang id yang dobel

        # Subquery: swap request aktif (Pending/Awaiting) yang melibatkan pakaian ini,
        # baik sebagai pakaian yang diminta maupun yang ditawarkan.
        active_requests = SwapRequest.objects.filter(
            status__in=(SwapRequest.PENDING, SwapRequest.AWAITING),
        ).filter(Q(requested_item_id=OuterRef('pk')) | Q(offered_item_id=OuterRef('pk')))

        # Subquery "sudah pernah dipakai?": ada di outfit (lewat tabel penghubung many-to-many)...
        usage = {'in_outfit': Exists(Outfit.items.through.objects.filter(clothingitem_id=OuterRef('pk')))}
        # ...atau di relasi dari modul lain (Kalender Outfit, Items for Swap), sama seperti is_in_use().
        # Kalau relasinya tidak ada (modul tidak terpasang), dilewati tanpa error.
        for name in ('scheduled_entries', 'swap_listings'):
            try:
                related = self.model._meta.get_field(name)
            except FieldDoesNotExist:
                continue
            usage[f'in_{name}'] = Exists(related.related_model.objects.filter(**{related.field.name: OuterRef('pk')}))

        # SATU query: ambil pakaian yang dipilih (hanya dari lemari user ini) beserta
        # tanda swap_locked dan tanda pemakaian di atas (annotate = kolom tambahan hasil hitungan).
        items = list(self.in_wardrobe(user).filter(pk__in=ids)
                     .annotate(swap_locked=Exists(active_requests), **usage).order_by('name'))

        # Kelompokkan: dilewati (terkunci swap), diarsipkan (pernah dipakai), dihapus permanen (sisanya).
        skipped = [item for item in items if item.swap_locked]
        removable = [item for item in items if not item.swap_locked]
        archived = [item for item in removable if any(getattr(item, key) for key in usage)]
        deleted = [item for item in removable if item not in archived]

        # Semua perubahan dalam satu transaksi: kalau ada yang gagal, semuanya dibatalkan.
        with transaction.atomic():
            if archived:
                # Soft delete massal dengan satu query UPDATE
                now = timezone.now()
                self.filter(pk__in=[item.pk for item in archived]).update(
                    deleted_at=now, is_listed_for_swap=False, updated_at=now)
            if deleted:
                # Hapus permanen massal dengan satu query DELETE
                images = [item.image for item in deleted if item.image]
                self.filter(pk__in=[item.pk for item in deleted]).delete()
                # File foto baru dihapus setelah transaksi berhasil
                transaction.on_commit(lambda: [image.delete(save=False) for image in images])
        # not_found = id yang dikirim tapi tidak ada di lemari user (milik orang lain / sudah terhapus)
        return {'archived': archived, 'deleted': deleted, 'skipped': skipped,
                'not_found': len(ids) - len(items)}

    def refresh_idle(self, user):
        """
        Perbarui is_idle semua pakaian milik user (2 query UPDATE).
        Idle = tidak dipakai lebih dari IDLE_AFTER_DAYS hari. Pakaian yang belum
        pernah dipakai dihitung sejak ditambahkan ke lemari, jadi baju baru tidak langsung idle.
        """
        # Batas tanggal: hari ini dikurangi 90 hari
        cutoff = timezone.localdate() - timedelta(days=ClothingItem.IDLE_AFTER_DAYS)
        # Syarat idle: terakhir dipakai sebelum batas, ATAU belum pernah dipakai dan ditambahkan sebelum batas
        idle = Q(last_worn_date__lt=cutoff) | Q(last_worn_date__isnull=True, created_at__date__lt=cutoff)
        mine = self.active().filter(user=user)
        # Query 1: yang memenuhi syarat tapi belum ditandai -> tandai idle
        mine.filter(idle, is_idle=False).update(is_idle=True)
        # Query 2: yang ditandai idle tapi sudah tidak memenuhi syarat (baru dipakai lagi) -> hapus tanda
        mine.filter(is_idle=True).exclude(idle).update(is_idle=False)

    # def by_color(self, user, color_name):
    #     return self.in_wardrobe(user).filter(color=color_name).order_by('last_worn')

class ClothingItem(models.Model):
    """
    Satu pakaian di lemari digital milik seorang user.

    Tabel ini adalah sumber data pakaian bersama untuk semua modul
    (Outfit Calendar, Items for Swap, Swap Request hanya mereferensikan
    baris di tabel ini).
    """

    # ----- Daftar pilihan (choices): (nilai yang disimpan di database, teks yang ditampilkan) -----
    CATEGORY_CHOICES = [
        ('top', 'Atasan'),
        ('bottom', 'Bawahan'),
        ('outerwear', 'Luaran'),
        ('dress', 'Dress'),
        ('footwear', 'Sepatu'),
        ('accessory', 'Aksesori'),
    ]

    SIZE_CHOICES = [
        ('XS', 'XS'),
        ('S', 'S'),
        ('M', 'M'),
        ('L', 'L'),
        ('XL', 'XL'),
        ('XXL', 'XXL'),
        ('ALL', 'Satu ukuran'),
    ]

    GENDER_CHOICES = [
        ('men', 'Pria'),
        ('women', 'Wanita'),
        ('unisex', 'Unisex'),
    ]

    CONDITION_CHOICES = [
        ('brand_new', 'Brand New'),
        ('like_new', 'Like New'),
        ('good', 'Good'),
        ('fair', 'Fair'),
    ]

    # ----- Konstanta -----
    SHOE_SIZE_MIN = 20
    SHOE_SIZE_MAX = 50
    IDLE_AFTER_DAYS = 90  # pakaian dianggap "jarang dipakai" setelah 90 hari tidak dipakai

    COLOR_CHOICES = [
        ('neutral', 'Netral'),
        ('earth', 'Earth'),
        ('bright', 'Bright'),
        ('pastel', 'Pastel'),
    ]

    # ----- Field (kolom tabel) -----
    # Pemilik pakaian. CASCADE: kalau akun dihapus, pakaiannya ikut terhapus.
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='wardrobe_items')
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    # Ukuran pakaian (XS–XXL / Satu ukuran). Dikosongkan untuk sepatu.
    size = models.CharField(max_length=5, choices=SIZE_CHOICES, blank=True)
    # Ukuran sepatu (EU), hanya untuk kategori Sepatu.
    shoe_size = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(SHOE_SIZE_MIN), MaxValueValidator(SHOE_SIZE_MAX)],
    )
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES)
    condition = models.CharField(max_length=20, choices=CONDITION_CHOICES)
    color = models.CharField(max_length=20, choices=COLOR_CHOICES)
    description = models.TextField(blank=True)  # boleh kosong
    # Foto wajib; di PWS disimpan ke Cloudinary (lihat PROJECTS/storage.py)
    image = models.ImageField(upload_to='wardrobe/items/%Y/%m/')

    created_at = models.DateTimeField(auto_now_add=True)  # diisi sekali saat dibuat
    updated_at = models.DateTimeField(auto_now=True)      # diperbarui setiap save()

    # Diisi/diubah oleh modul lain (lihat panduan §7)
    last_worn_date = models.DateField(null=True, blank=True)        # Outfit Calendar
    is_idle = models.BooleanField(default=False)                    # penanda "jarang dipakai"
    is_listed_for_swap = models.BooleanField(default=False)         # Items for Swap
    # Diisi saat pakaian dihapus padahal sudah dipakai di outfit / Kalender Outfit:
    # pakaian hilang dari lemari, tapi tetap tampil di outfit & kalender dengan status.
    deleted_at = models.DateTimeField(null=True, blank=True)

    # Pasang helper query di atas: ClothingItem.objects.in_wardrobe(user), .active(), dst.
    objects = ClothingItemQuerySet.as_manager()

    class Meta:
        ordering = ['-created_at']        # urutan bawaan: terbaru dulu
        verbose_name = 'Pakaian'          # nama di Django Admin (tunggal)
        verbose_name_plural = 'Pakaian'   # nama di Django Admin (jamak)

    def __str__(self):
        """Teks saat objek dicetak (admin, dropdown), mis. 'Kemeja linen (Atasan)'."""
        return f"{self.name} ({self.get_category_display()})"

    @property
    def is_footwear(self):
        """True kalau kategori yang TERSIMPAN adalah sepatu."""
        return self.category == 'footwear'

    @property
    def size_label(self):
        """Ukuran siap tampil: 'EU 38' untuk sepatu, 'M' / 'Satu ukuran' untuk lainnya."""
        if self.is_footwear:
            # Jaga-jaga: data dari admin / data lama bisa saja tidak punya ukuran sepatu
            if self.shoe_size:
                return f'EU {self.shoe_size}'
            return '-'

        if self.size:
            return self.get_size_display()
        return '-'

    @property
    def is_deleted(self):
        """True kalau pakaian sudah dihapus (diarsipkan) dari lemari."""
        return self.deleted_at is not None

    def seen_by(self, owner_id):
        """Tandai pemilik outfit/jadwal tempat pakaian ini ditampilkan.
        Dipakai status_label untuk tahu apakah pakaian sudah berpindah lewat swap."""
        # Atribut sementara (tidak disimpan ke database)
        self.context_owner_id = owner_id
        return self  # dikembalikan supaya bisa dipakai langsung di list comprehension

    @property
    def is_swapped_away(self):
        """True kalau pakaian ini tampil di outfit/jadwal milik orang yang sudah
        tidak memilikinya lagi (sudah ditukar lewat Swap Request)."""
        owner_id = getattr(self, 'context_owner_id', None)
        # Pemilik outfit berbeda dengan pemilik pakaian sekarang = sudah di-swap
        return owner_id is not None and owner_id != self.user_id

    @property
    def status_label(self):
        """Label status untuk ditampilkan di outfit & Kalender Outfit ('' jika ada di lemari)."""
        # Urutan pengecekan penting: swap > dihapus > ditawarkan
        if self.is_swapped_away:
            return 'Pakaian tidak tersedia'
        if self.is_deleted:
            return 'Sudah dihapus dari lemari'
        return 'Sedang ditawarkan' if self.is_listed_for_swap else ''

    def is_in_use(self):
        """Sudah dipakai di outfit, jadwal Kalender Outfit, atau punya riwayat swap?
        Pakaian seperti ini hanya disembunyikan saat dihapus, supaya riwayatnya tetap ada."""
        # .exists() lebih cepat dari .count(): cukup cek ada minimal 1 baris
        if self.outfits.exists():
            return True
        # getattr(..., None): relasi dari modul teman; aman kalau modul itu tidak ada
        scheduled = getattr(self, 'scheduled_entries', None)  # dari modul Kalender Outfit
        if scheduled is not None and scheduled.exists():
            return True
        listings = getattr(self, 'swap_listings', None)  # dari modul Items for Swap
        return bool(listings is not None and listings.exists())

    def remove_from_wardrobe(self):
        """
        Hapus pakaian dari lemari.
        Pakaian yang masih dipakai request Pending/Awaiting harus dilepas dari request dulu.
        - Sudah dipakai di outfit/kalender: disembunyikan saja (deleted_at diisi), foto & data tetap.
        - Belum pernah dipakai: dihapus permanen beserta fotonya.
        Mengembalikan 'archived' atau 'deleted' (dipakai view untuk memilih pesan ke user).
        """
        # Import di dalam method untuk mencegah circular import (swap_requests juga meng-import model ini).
        from swap_requests.models import SwapRequest
        # 1) Pakaian sedang terlibat swap request yang masih berjalan (Pending/Awaiting):
        #    tidak boleh dihapus, supaya request-nya tidak rusak karena barangnya hilang.
        if SwapRequest.objects.has_active_request(self):
            raise ValidationError('Pakaian ini sedang dipakai dalam swap request. Batalkan request terlebih dahulu sebelum menghapusnya.')
        # 2) Sudah pernah dipakai di outfit, Kalender Outfit, atau pernah ditawarkan:
        #    SOFT DELETE (diarsipkan). Pakaian hilang dari lemari (in_wardrobe() melewatinya),
        #    tapi datanya tetap ada supaya outfit & kalender lama masih bisa menampilkannya
        #    dengan label "Sudah dihapus dari lemari".
        if self.is_in_use():
            self.deleted_at = timezone.now()   # tandai waktu dihapus
            self.is_listed_for_swap = False    # pastikan tidak lagi ditawarkan di Items for Swap
            # Simpan hanya kolom yang berubah (lebih efisien, tidak menimpa kolom lain)
            self.save(update_fields=['deleted_at', 'is_listed_for_swap', 'updated_at'])
            return 'archived'
        # 3) Belum pernah dipakai di mana pun: HAPUS PERMANEN.
        #    File fotonya dihapus dulu dari storage (Cloudinary) supaya tidak jadi sampah;
        #    save=False karena objeknya akan langsung dihapus, tidak perlu disimpan ulang.
        if self.image:
            self.image.delete(save=False)
        self.delete()
        return 'deleted'

    # Di dalam class ClothingItem (models.py), pada method clean() atau save():
    # def clean(self):
    #     super().clean()
    #     if self.condition == 'fair' and self.is_listed_for_swap:
    #         raise ValidationError('Pakaian dengan kondisi Fair tidak diizinkan untuk ditawarkan di Items for Swap.')
        
class Outfit(models.Model):
    """
    Kombinasi maksimal 5 pakaian dari lemari user yang sama.
    """

    MAX_ITEMS = 5  # batas pakaian per outfit

    # Pemilik outfit. CASCADE: kalau akun dihapus, outfitnya ikut terhapus.
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='outfits')
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    # Many-to-many: satu outfit berisi banyak pakaian, satu pakaian bisa ada di banyak outfit.
    # Django otomatis membuat tabel penghubung (outfit_id, clothingitem_id).
    # related_name='outfits' -> dari pakaian: item.outfits.all()
    items = models.ManyToManyField(ClothingItem, related_name='outfits')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']   # terbaru dulu
        verbose_name = 'Outfit'
        verbose_name_plural = 'Outfit'

    def __str__(self):
        return self.name

    @classmethod
    def validate_items(cls, user, items):
        """
        Helper validasi: pastikan 1–5 pakaian dan semuanya milik user yang sama.
        Catatan: OutfitForm memakai versinya sendiri (OutfitForm.clean_items) yang juga
        mengizinkan pakaian lama di outfit yang sudah berpindah pemilik lewat swap.
        """
        # @classmethod: dipanggil dari class (Outfit.validate_items(...)) karena outfit-nya belum ada.
        # cls = class Outfit, jadi cls.MAX_ITEMS = Outfit.MAX_ITEMS.
        
        # categories = [item.category for item in items]
        # if len(categories)!= len(set(categories)):
        #     raise ValidationError(f'Satu outfit tidak boleh memiliki 2 pakaian dengan kategori yang sama')
        # if 'top' not in categories:
        #     raise ValidationError(f'Outfit harus minimal memiliki 1 atasan')

        # if any(item.is_listed_for_swap for item in items):
        #     raise ValidationError(f'Item yang sedang ditawarkan untuk swap tidak bisa dimasukkan ke dalam outfit')
        
        items = list(items)
        if not items:
            raise ValidationError('Pilih minimal 1 pakaian.')
        if len(items) > cls.MAX_ITEMS:
            raise ValidationError(f'Satu outfit maksimal {cls.MAX_ITEMS} pakaian.')
        # any(): error kalau ada minimal satu pakaian milik orang lain
        if any(item.user_id != user.id for item in items):
            raise ValidationError('Outfit hanya boleh berisi pakaian dari lemarimu sendiri.')
