"""
Form modul Digital Wardrobe: validasi input dilakukan di server (di sini), bukan cuma di browser.

- ClothingItemForm : tambah / edit pakaian (termasuk upload foto).
- OutfitForm       : tambah / edit outfit (1–5 pakaian dari lemari sendiri).
"""
from django import forms
from django.db.models import Q

from .models import ClothingItem, Outfit

# Aturan upload foto
MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_TYPES = ('image/jpeg', 'image/png')
ALLOWED_IMAGE_EXTS = ('.jpg', '.jpeg', '.png')

# Class CSS untuk input form; style-nya ada di static/digital_wardrobe/css/wardrobe.css
INPUT_CLASS = 'wd-input'
TEXTAREA_CLASS = 'wd-textarea'


class ClothingItemForm(forms.ModelForm):
    """
    Form tambah / edit pakaian.
    ModelForm: field dibuat otomatis dari model ClothingItem.
    Field `user` sengaja TIDAK ada di form; pemilik diisi di view dari request.user,
    jadi user tidak bisa mengaku sebagai pemilik lain.
    """

    class Meta:
        model = ClothingItem
        # Field yang tampil di form (urutan = urutan tampil)
        fields = ['image', 'name', 'category', 'size', 'shoe_size', 'gender', 'condition', 'color', 'description']
        # Label (teks di atas input) dalam bahasa Indonesia; diisi untuk semua field
        labels = {
            'image': 'Foto pakaian',
            'name': 'Nama pakaian',
            'category': 'Kategori',
            'size': 'Ukuran',
            'shoe_size': 'Ukuran sepatu (EU)',
            'gender': 'Gender pakaian',
            'condition': 'Kondisi',
            'color': 'Warna',
            'description': 'Deskripsi',
        }
        # Jenis input HTML + atributnya, hanya untuk field yang butuh pengaturan khusus.
        # Dropdown (category, size, gender, condition, color) memakai widget bawaan (Select)
        # dan diatur di __init__.
        widgets = {
            # accept: browser hanya menawarkan file JPG/PNG; input asli disembunyikan (diganti tampilan custom)
            'image': forms.FileInput(attrs={'accept': 'image/jpeg,image/png', 'class': 'wd-sr-only'}),
            'name': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'Contoh: Kemeja linen krem'}),
            'shoe_size': forms.NumberInput(attrs={
                'class': INPUT_CLASS,
                'placeholder': 'Contoh: 38',
                'min': ClothingItem.SHOE_SIZE_MIN,
                'max': ClothingItem.SHOE_SIZE_MAX,
                'inputmode': 'numeric',   # keyboard angka di HP
            }),
            'description': forms.Textarea(attrs={
                'class': TEXTAREA_CLASS,
                'rows': 4,
                'placeholder': 'Ceritakan catatan, bahan, ukuran detail, dan tanda pemakaian...',
            }),
        }

    # Pilihan pertama dropdown. <select> tidak punya atribut placeholder,
    # jadi placeholder dibuat sebagai pilihan bernilai kosong ('') di __init__.
    PLACEHOLDERS = {
        'category': 'Pilih kategori',
        'size': 'Pilih ukuran',
        'gender': 'Pilih gender',
        'condition': 'Pilih kondisi',
        'color': 'Pilih warna',
    }

    def __init__(self, *args, **kwargs):
        """Jalan setiap form dibuat: atur pesan error dan placeholder dropdown."""
        # 1) Django membuat semua field dari Meta.fields (harus paling atas)
        super().__init__(*args, **kwargs)
        # 2) Pesan error umum dalam bahasa Indonesia untuk semua field
        for field in self.fields.values():
            field.error_messages['required'] = 'Wajib diisi.'
            field.error_messages['invalid_choice'] = 'Pilihan tidak valid.'
        # 3) Pesan error khusus (ditulis setelah langkah 2 supaya menimpa pesan umum)
        self.fields['shoe_size'].error_messages.update({
            'min_value': f'Ukuran sepatu minimal {ClothingItem.SHOE_SIZE_MIN}.',
            'max_value': f'Ukuran sepatu maksimal {ClothingItem.SHOE_SIZE_MAX}.',
            'invalid': 'Ukuran sepatu harus berupa angka.',
        })
        self.fields['image'].error_messages.update({
            'required': 'Foto pakaian wajib diunggah.',
            'invalid_image': 'File harus berupa foto JPG atau PNG.',
        })
        # 4) Placeholder dropdown + class CSS
        for name, placeholder in self.PLACEHOLDERS.items():
            field = self.fields[name]
            choices = [c for c in field.choices if c[0] != '']   # buang pilihan kosong bawaan "---------"
            field.choices = [('', placeholder)] + choices        # placeholder bernilai '' -> tidak dipilih = "Wajib diisi."
            field.widget.attrs['class'] = INPUT_CLASS

    @property
    def is_footwear(self):
        """True kalau kategori yang SEDANG ADA DI FORM adalah sepatu (data kiriman user / pakaian yang diedit).
        Dipakai template item_form_modal.html untuk menampilkan input ukuran yang sesuai,
        termasuk saat modal dikirim ulang karena error."""
        return self['category'].value() == 'footwear'

    def clean(self):
        """Validasi antar-field: ukuran yang wajib diisi tergantung kategori."""
        # Data yang sudah lolos validasi per field (field yang gagal tidak ada di sini, makanya pakai .get())
        cleaned = super().clean()
        # Sepatu pakai ukuran angka (EU), pakaian lain pakai XS–XXL.
        if cleaned.get('category') == 'footwear':
            if not cleaned.get('shoe_size'):
                # add_error: error ditempel tepat di bawah input ukuran sepatu
                self.add_error('shoe_size', 'Wajib diisi untuk sepatu.')
            cleaned['size'] = ''          # kosongkan ukuran baju supaya data konsisten
        elif cleaned.get('category'):     # bukan else: kalau kategori kosong, errornya sudah ada
            if not cleaned.get('size'):
                self.add_error('size', 'Wajib diisi.')
            cleaned['shoe_size'] = None   # kosongkan ukuran sepatu
        return cleaned

    def clean_image(self):
        """Validasi foto: maksimal 5 MB dan harus JPG/PNG (dicek tipe file DAN ekstensinya)."""
        image = self.cleaned_data.get('image')
        # File baru saja yang dicek; saat edit tanpa ganti foto, foto lama dipakai.
        # (file baru hasil upload punya atribut content_type, foto lama tidak)
        if image and hasattr(image, 'content_type'):
            if image.size > MAX_IMAGE_SIZE:
                raise forms.ValidationError('Ukuran foto maksimal 5 MB.')
            name = image.name.lower()
            if image.content_type not in ALLOWED_IMAGE_TYPES or not name.endswith(ALLOWED_IMAGE_EXTS):
                raise forms.ValidationError('Format foto harus JPG atau PNG.')
        return image

    
class OutfitForm(forms.ModelForm):
    """
    Form outfit: nama, deskripsi, dan 1-5 pakaian dari lemari user sendiri.
    """

    # Kotak centang untuk memilih banyak pakaian.
    # queryset awalnya KOSONG (none()) karena user belum diketahui; daftar aslinya diisi di __init__.
    # Kalau lupa diisi, tidak ada pakaian yang bisa dipilih (aman), bukan semua pakaian semua orang.
    items = forms.ModelMultipleChoiceField(
        queryset=ClothingItem.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        label='Pilih pakaian',
        error_messages={
            'required': 'Pilih minimal 1 pakaian.',
            'invalid_choice': 'Pakaian yang dipilih tidak valid.',   # id di luar daftar (mis. pakaian orang lain)
            'invalid_pk_value': 'Pakaian yang dipilih tidak valid.',  # id bukan angka
        },
    )

    class Meta:
        model = Outfit
        fields = ['name', 'description', 'items']
        labels = {
            'name': 'Nama outfit',
            'description': 'Deskripsi',
        }
        widgets = {
            'name': forms.TextInput(attrs={'class': INPUT_CLASS, 'placeholder': 'Contoh: Casual Kampus'}),
            'description': forms.Textarea(attrs={
                'class': TEXTAREA_CLASS,
                'rows': 3,
                'placeholder': 'Cocok dipakai ke mana? Ceritakan sedikit tentang outfit ini...',
            }),
        }

    def __init__(self, *args, user=None, **kwargs):
        """Terima `user` (dari view: OutfitForm(..., user=request.user)) untuk menentukan
        pakaian mana yang boleh dicentang."""
        super().__init__(*args, **kwargs)
        self.user = user
        # self.instance.pk terisi = sedang EDIT outfit lama; kosong = outfit BARU.
        # Yang bisa dipilih: pakaian di lemari, ditambah pakaian yang sudah ada di outfit ini
        # (meski sedang ditawarkan / sudah dihapus) supaya tidak hilang saat outfit diedit.
        allowed = Q(is_listed_for_swap=False, deleted_at__isnull=True)   # isi lemari
        if self.instance.pk:
            allowed |= Q(pk__in=self.instance.items.values('pk'))        # ATAU sudah ada di outfit ini
        eligible = ClothingItem.objects.filter(user=user).filter(allowed)  # ...dan milik user ini
        if self.instance.pk:
            # Outfit tetap dapat mempertahankan dan melepas pakaian lama yang
            # sudah berpindah ke pengguna lain setelah swap.
            eligible = eligible | ClothingItem.objects.filter(pk__in=self.instance.items.values('pk'))
        # Daftar kotak centang, diurutkan per kategori lalu terbaru
        self.fields['items'].queryset = eligible.order_by('category', '-created_at')
        self.fields['name'].error_messages['required'] = 'Wajib diisi.'

    def clean_items(self):
        """Validasi pakaian terpilih: 1–5 pakaian, dan pakaian BARU harus dari lemari sendiri."""
        items = self.cleaned_data.get('items')
        items = list(items)
        if not items:
            raise forms.ValidationError('Pilih minimal 1 pakaian.')
        if len(items) > Outfit.MAX_ITEMS:
            raise forms.ValidationError(f'Satu outfit maksimal {Outfit.MAX_ITEMS} pakaian.')
        # Pakaian yang sudah ada di outfit sebelum diedit (boleh tetap ada walau sudah milik orang lain)
        existing_ids = set(self.instance.items.values_list('pk', flat=True)) if self.instance.pk else set()
        # Tolak pakaian milik orang lain yang BARU dicentang sekarang
        if any(item.user_id != self.user.id and item.pk not in existing_ids for item in items):
            raise forms.ValidationError('Pakaian baru harus berasal dari lemarimu sendiri.')
        return items
