import httpx

from backend.storage import Originals


def test_private_cloud_storage_paths_and_headers(monkeypatch):
    """Record requests locally. This verifies the adapter contract, not Supabase uptime."""
    monkeypatch.setenv('SUPABASE_URL', 'https://storage.example.test')
    monkeypatch.setenv('SUPABASE_SERVICE_KEY', 'sb_secret_synthetic_example')
    captured = []

    def supabase(request):
        captured.append(request)
        return httpx.Response(200, content=b'contents' if request.method == 'GET' else b'')

    original_client = httpx.Client

    def local_client(*args, **kwargs):
        return original_client(*args, transport=httpx.MockTransport(supabase), **kwargs)

    monkeypatch.setattr(httpx, 'Client', local_client)
    store = Originals()
    key = 'firm/client/hash'
    try:
        assert store.store(key, b'contents', 'application/pdf') == (None, key)
        assert store.load(None, key) == b'contents'
        assert captured[0].url.path == '/storage/v1/object/practice-originals/firm/client/hash'
        assert captured[1].url.path == '/storage/v1/object/authenticated/practice-originals/firm/client/hash'
        assert 'authorization' not in captured[0].headers
        assert captured[0].headers['apikey'] == 'sb_secret_synthetic_example'
        assert captured[0].headers['x-upsert'] == 'true'
    finally:
        store.close()
