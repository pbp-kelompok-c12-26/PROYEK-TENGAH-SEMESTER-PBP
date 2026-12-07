/* Pop-up konfirmasi hapus 1 pakaian / 1 outfit.
   Pemicu: tombol ber-atribut data-delete-url (+ data-delete-name, data-delete-kind, ...).
   Markup: templates/digital_wardrobe/partials/delete_modal.html

   Penghapusan lewat API DRF (DELETE data-delete-api-url), tanpa reload di grid Lemari:
   - optimistic UI: kartu langsung memudar (class is-removing) begitu "Ya, hapus" diklik;
   - berhasil -> event wardrobe:deleted { kind, message, total }: kartu dihapus dengan animasi,
     toast & angka total diurus htmx-events.js;
   - gagal (mis. 409 sedang dipakai swap request) -> kartu kembali seperti semula + toast error.
   Di halaman detail (tanpa kartu) pindah ke Lemari dan pesannya tampil setelah halaman terbuka. */

import { sendForm } from './http.js';
import { removeCard } from './cards.js';
import { toast, toastAfterReload } from './toast.js';

// Elemen dicari ulang setiap dipakai: HTMX bisa mengganti isi <body> (tombol Back / riwayat)
const getModal = () => document.getElementById('delete-modal');
let lastTrigger = null;
let pendingCardId = '';
let pendingApiUrl = '';
let pendingKind = 'item';

function setText(modal, selector, value) {
    const el = modal.querySelector(selector);
    if (el) el.textContent = value;
}

function open(trigger) {
    const modal = getModal();
    if (!modal) return;
    const { deleteUrl, deleteApiUrl = '', deleteName, deleteKind = 'item', deleteCard = '' } = trigger.dataset;
    pendingCardId = deleteCard;
    pendingApiUrl = deleteApiUrl;
    pendingKind = deleteKind;
    const outfitCount = parseInt(trigger.dataset.deleteOutfits, 10) || 0;
    const upcoming = parseInt(trigger.dataset.deleteUpcoming, 10) || 0;
    const history = parseInt(trigger.dataset.deleteHistory, 10) || 0;

    modal.querySelector('[data-delete-form]').action = deleteUrl;
    setText(modal, '[data-delete-name]', deleteName);
    setText(modal, '[data-delete-title]', deleteKind === 'outfit' ? 'Yakin hapus outfit ini?' : 'Yakin hapus pakaian ini?');
    modal.querySelectorAll('[data-delete-desc]').forEach((el) => { el.hidden = el.dataset.deleteDesc !== deleteKind; });

    setText(modal, '[data-delete-outfits]', outfitCount);
    modal.querySelector('[data-delete-outfit-note]').hidden = !(deleteKind === 'item' && outfitCount > 0);

    // Peringatan jadwal Kalender Outfit saat menghapus outfit
    const scheduleNote = modal.querySelector('[data-delete-schedule-note]');
    if (scheduleNote) {
        setText(modal, '[data-delete-upcoming]', upcoming);
        setText(modal, '[data-delete-history]', history);
        scheduleNote.querySelector('[data-delete-upcoming-text]').hidden = upcoming === 0;
        scheduleNote.querySelector('[data-delete-history-text]').hidden = history === 0;
        scheduleNote.hidden = !(deleteKind === 'outfit' && (upcoming > 0 || history > 0));
    }
    modal.hidden = false;
    modal.querySelector('[data-close-delete]').focus();
}

function close() {
    const modal = getModal();
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    lastTrigger?.focus();
}

export function init() {

    document.addEventListener('click', (event) => {
        const trigger = event.target.closest('[data-delete-url]');
        if (trigger) {
            lastTrigger = trigger;
            open(trigger);
            return;
        }
        if (event.target.closest('[data-close-delete]')) close();
    });
    document.addEventListener('submit', async (event) => {
        if (!event.target.matches('[data-delete-form]') || !pendingApiUrl) return;
        event.preventDefault();
        getModal().hidden = true;
        const form = event.target;
        const card = pendingCardId && document.getElementById(pendingCardId);
        card?.classList.add('is-removing');
        const kind = pendingKind;
        try {
            const { response, data, denied } = await sendForm(pendingApiUrl, 'DELETE', new FormData(form));
            if (denied) {
                card?.classList.remove('is-removing');
                return;
            }
            if (!response.ok) throw new Error(data?.detail || 'Gagal menghapus data.');
            const total = kind === 'outfit' ? data?.total_outfits : data?.total_items;
            if (!card) {
                // Halaman detail: kembali ke Lemari, pesan ditampilkan di sana.
                toastAfterReload(data?.message);
                const index = document.getElementById('modal-root')?.dataset.indexUrl || '/digital-wardrobe/';
                window.location.assign(kind === 'outfit' ? `${index}?tab=outfit` : index);
                return;
            }
            removeCard(card);
            document.dispatchEvent(new CustomEvent('wardrobe:deleted', {
                detail: { kind, message: data?.message, total },
            }));
        } catch (error) {
            card?.classList.remove('is-removing');
            toast(error.message || 'Gagal menghapus data.', true);
        }
    });
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') close();
    });
}
