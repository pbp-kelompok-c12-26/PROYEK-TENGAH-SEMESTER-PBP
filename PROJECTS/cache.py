"""
Cache berbasis file yang aman dipakai di Windows.

Di Windows, file cache yang sedang dibuka request lain tidak bisa dihapus atau
ditimpa (PermissionError / WinError 32). FileBasedCache bawaan Django meneruskan
error itu, sehingga request API yang kebetulan bersamaan (mis. throttle DRF
membaca kuota) gagal dengan 500. Di sini kondisi itu diperlakukan sebagai cache
miss: data cache tidak penting untuk kebenaran, jadi request tetap jalan.
Di Linux (PWS) error ini tidak terjadi, perilakunya sama dengan bawaan Django.
"""
from django.core.cache.backends.filebased import FileBasedCache


class SafeFileBasedCache(FileBasedCache):
    def _delete(self, fname):
        try:
            return super()._delete(fname)
        except PermissionError:
            return False

    def get(self, key, default=None, version=None):
        try:
            return super().get(key, default, version)
        except PermissionError:
            return default

    def set(self, key, value, timeout=None, version=None):
        try:
            super().set(key, value, timeout, version)
        except PermissionError:
            pass

    def add(self, key, value, timeout=None, version=None):
        try:
            return super().add(key, value, timeout, version)
        except PermissionError:
            return False
