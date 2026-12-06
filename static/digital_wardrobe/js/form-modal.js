/* Modal tambah / edit pakaian & outfit (tanpa reload).
   Pemicu: tombol ber-atribut data-open-modal="<url form>" (HTML modal dari views.item_create, dst.).
   Simpan: form dikirim ke API DRF (serializer = satu-satunya kontrak tulis). Setelah berhasil,
   kartu yang dirender server diambil dari views.item_card / views.outfit_card lalu disisipkan
   atau diganti di grid, jadi halaman tidak dimuat ulang. */
import { getJson, sendForm } from './http.js';
import { toast, toastAfterReload } from './toast.js';

const MAX_SIZE = 5 * 1024 * 1024;   // sama dengan batas di forms.py
// Dicari ulang setiap dipakai: HTMX bisa mengganti isi <body> (tombol Back / riwayat)
const getRoot = () => document.getElementById('modal-root');
let lastTrigger = null;

function close() {
    const root = getRoot();
    if (!root?.innerHTML) return;
    root.innerHTML = '';
    document.body.classList.remove('wd-no-scroll');
    lastTrigger?.focus();
}

function show(html) {
    const root = getRoot();
    root.innerHTML = html;
    document.body.classList.add('wd-no-scroll');   // kunci scroll halaman di belakang modal
    bindForm(root.querySelector('[data-item-form]'));
    root.querySelector('input:not([type=hidden]):not(.wd-sr-only), select, textarea')?.focus();
}

export async function open(url) {
    try {
        const { data, denied } = await getJson(url);
        if (denied) return;   // pesan 401/403/429 sudah ditampilkan oleh http.js
        if (!data?.modal_html) {
            toast(data?.message || 'Gagal membuka form. Coba lagi.', true);
            return;
        }
        show(data.modal_html);
    } catch (error) {
        toast('Gagal membuka form. Coba lagi.', true);
    }
}

// ---------- Isi form ----------
function bindSizeFields(form) {
    // Form pakaian: sepatu pakai ukuran angka (EU), selain itu XS–XXL
    const category = form.querySelector('select[name=category]');
    const sizeField = form.querySelector('[data-size-field]');
    const shoeField = form.querySelector('[data-shoe-field]');
    if (!category || !sizeField || !shoeField) return;
    const sync = () => {
        const isShoe = category.value === 'footwear';
        sizeField.hidden = isShoe;
        shoeField.hidden = !isShoe;
    };
    category.addEventListener('change', sync);
    sync();
}

function bindOutfitPicks(form) {
    // Form outfit: batasi pilihan maksimal N pakaian
    const picks = form.querySelectorAll('[data-pick]');
    if (!picks.length) return;
    const max = parseInt(form.dataset.maxItems, 10) || 5;
    const counter = form.querySelector('[data-picked-count]');
    const refresh = () => {
        const checked = form.querySelectorAll('[data-pick]:checked').length;
        counter.textContent = checked;
        picks.forEach((cb) => { cb.disabled = !cb.checked && checked >= max; });
    };
    picks.forEach((cb) => cb.addEventListener('change', refresh));
    refresh();
}

function bindImagePreview(form) {
    const input = form.querySelector('input[type=file]');
    if (!input) return;
    const preview = form.querySelector('[data-image-preview]');
    const placeholder = form.querySelector('[data-image-placeholder]');
    const fileName = form.querySelector('[data-image-name]');
    input.addEventListener('change', () => {
        const file = input.files[0];
        if (!file) return;
        if (file.size > MAX_SIZE) {
            toast('Ukuran foto maksimal 5 MB.', true);
            input.value = '';
            return;
        }
        preview.src = URL.createObjectURL(file);
        preview.hidden = false;
        placeholder.hidden = true;
        fileName.textContent = file.name;
    });
}

// ---------- Hasil simpan ----------
function setTotals(data, kind) {
    const total = kind === 'outfit' ? data.total_outfits : data.total_items;
    if (total === undefined) return;
    document.querySelectorAll(kind === 'outfit' ? '[data-total-outfits]' : '[data-total-items]')
        .forEach((el) => { el.textContent = total; });
}

function savedMessage(kind, saved, editing) {
    if (kind === 'outfit') return editing ? 'Perubahan outfit tersimpan.' : `Outfit "${saved.name}" tersimpan.`;
    return editing ? 'Perubahan tersimpan.' : `"${saved.name}" masuk ke lemarimu.`;
}

/** Tampilkan hasil simpan tanpa reload (sama seperti alur sebelum API: kartu baru/ganti + toast). */
async function applySaved(kind, saved, editing) {
    const message = savedMessage(kind, saved, editing);
    const card = document.getElementById(`${kind}-${saved.id}`);
    const grid = document.getElementById(`${kind}-grid`);
    const template = getRoot()?.dataset[kind === 'outfit' ? 'outfitCardUrl' : 'itemCardUrl'];

    // Bukan di grid Lemari (mis. halaman detail): muat ulang supaya detail ikut berubah.
    if ((editing && !card) || (!editing && !grid) || !template) {
        toastAfterReload(message);
        if (!editing && !grid) {
            window.location.assign(`${getRoot()?.dataset.indexUrl || '/digital-wardrobe/'}${kind === 'outfit' ? '?tab=outfit' : ''}`);
        } else {
            window.location.reload();
        }
        return;
    }

    const { response, data } = await getJson(template.replace('/0/', `/${saved.id}/`));
    if (!response.ok || !data?.card_html) {
        toastAfterReload(message);
        window.location.reload();
        return;
    }
    if (editing) {
        card.outerHTML = data.card_html;
    } else {
        grid.insertAdjacentHTML('afterbegin', data.card_html);
        grid.hidden = false;
        document.getElementById(`${kind}-empty-state`)?.remove();
    }
    const fresh = document.getElementById(`${kind}-${saved.id}`);
    if (fresh) window.htmx?.process(fresh);
    setTotals(data, kind);
    toast(message);
}

function apiErrorMessage(data) {
    if (!data) return 'Gagal menyimpan. Coba lagi.';
    // Format error API standar: { ok:false, code, error, detail, errors:{field:[...]} }
    const fields = data.errors && typeof data.errors === 'object' ? data.errors : null;
    if (fields && Object.keys(fields).length) data = fields;
    else if (data.detail) return Array.isArray(data.detail) ? data.detail.join(' ') : data.detail;
    return Object.entries(data)
        .map(([field, errors]) => `${field}: ${(Array.isArray(errors) ? errors : [errors]).join(' ')}`)
        .join(' ') || 'Gagal menyimpan. Coba lagi.';
}

// Nama field API -> nama input di form (OutfitSerializer memakai item_ids, form memakai items).
const FIELD_ALIASES = { item_ids: 'items' };

/** Tempat pesan error untuk satu field, sama seperti template server ({% for error in field.errors %}). */
function errorAnchor(form, name) {
    const input = form.querySelector(`[name="${FIELD_ALIASES[name] || name}"]`);
    if (!input) return null;
    if (input.type === 'file') return input.closest('.wd-panel')?.querySelector('.wd-hint') || input;
    if (input.type === 'checkbox') return form.querySelector('.wd-pick__hint') || input;
    return input.closest('.wd-field')?.lastElementChild || input;
}

function clearApiErrors(form) {
    form.querySelectorAll('.wd-error, [data-api-errors]').forEach((el) => el.remove());
    form.querySelectorAll('[aria-invalid="true"]').forEach((el) => el.removeAttribute('aria-invalid'));
}

function showApiErrors(form, data) {
    clearApiErrors(form);
    const fields = data?.errors && typeof data.errors === 'object' ? data.errors : null;
    const leftover = {};
    let first = null;
    Object.entries(fields || {}).forEach(([name, errors]) => {
        const anchor = name === 'non_field_errors' ? null : errorAnchor(form, name);
        if (!anchor) {
            leftover[name] = errors;
            return;
        }
        (Array.isArray(errors) ? errors : [errors]).forEach((message) => {
            const p = document.createElement('p');
            p.className = 'wd-error';
            p.textContent = message;
            anchor.insertAdjacentElement('afterend', p);
            first ||= p;
        });
        form.querySelector(`[name="${FIELD_ALIASES[name] || name}"]`)?.setAttribute('aria-invalid', 'true');
    });

    // Error tanpa field (non_field_errors, detail, atau field yang tidak ada di form) -> kotak alert.
    const rest = Object.keys(leftover).length
        ? Object.values(leftover).flat().join(' ')
        : (first ? '' : apiErrorMessage(data));
    if (rest) {
        const alert = document.createElement('div');
        alert.className = 'wd-modal__alert';
        alert.dataset.apiErrors = '';
        alert.textContent = rest;
        form.querySelector('.wd-modal__head')?.insertAdjacentElement('afterend', alert);
        toast(rest, true);
    }
    (first || form.querySelector('[data-api-errors]'))?.scrollIntoView({ block: 'center', behavior: 'smooth' });
}

function apiFormData(form) {
    const data = new FormData(form);
    if (form.dataset.apiKind === 'outfit') {
        const selected = data.getAll('items');
        data.delete('items');
        selected.forEach((id) => data.append('item_ids', id));
    }
    return data;
}

function bindForm(form) {
    if (!form) return;
    bindSizeFields(form);
    bindOutfitPicks(form);
    bindImagePreview(form);
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const submit = form.querySelector('[data-submit]');
        submit.disabled = true;
        try {
            const { response, data, denied } = await sendForm(
                form.dataset.apiUrl || form.action,
                form.dataset.apiMethod || 'POST',
                apiFormData(form),
            );
            if (denied) return;   // form tetap terbuka supaya isian tidak hilang
            if (!response.ok) {
                showApiErrors(form, data);
                return;
            }
            close();
            await applySaved(
                form.dataset.apiKind === 'outfit' ? 'outfit' : 'item',
                data,
                (form.dataset.apiMethod || 'POST') === 'PATCH',
            );
        } catch (error) {
            toast('Gagal menyimpan. Periksa koneksi lalu coba lagi.', true);
        } finally {
            submit.disabled = false;
        }
    });
}

export function init() {
    if (!getRoot()) return;

    document.addEventListener('click', (event) => {
        const trigger = event.target.closest('[data-open-modal]');
        if (trigger) {
            lastTrigger = trigger;
            open(trigger.dataset.openModal);
            return;
        }
        if (event.target.closest('[data-close-modal]')) close();
    });
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') close();
    });

    // Buka modal otomatis dari ?add=1, ?edit=<id>, ?add_outfit=1, ?edit_outfit=<id>
    const autoOpen = document.querySelector('[data-auto-open]')?.dataset.autoOpen;
    if (autoOpen) open(autoOpen);
}
