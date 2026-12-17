import os
from urllib.parse import quote

import httpx


class Originals:
    def __init__(self):
        self.url = os.getenv('SUPABASE_URL', '').rstrip('/')
        self.bucket = os.getenv('SUPABASE_STORAGE_BUCKET', 'practice-originals')
        secret = os.getenv('SUPABASE_SERVICE_KEY', '')
        if bool(self.url) != bool(secret):
            raise ValueError('Set both SUPABASE_URL and SUPABASE_SERVICE_KEY for private object storage.')
        headers = {'apikey': secret}
        if secret.startswith('eyJ'):
            headers['Authorization'] = f'Bearer {secret}'
        self.client = httpx.Client(timeout=httpx.Timeout(15, connect=4), headers=headers) if self.url else None

    def store(self, key, data, mime):
        if not self.client:
            return data, None
        self.client.post(
            self.path(key), content=data, headers={'Content-Type': mime, 'x-upsert': 'true'},
        ).raise_for_status()
        return None, key

    def path(self, key, *, authenticated=False):
        prefix = 'object/authenticated' if authenticated else 'object'
        return f'{self.url}/storage/v1/{prefix}/{quote(self.bucket, safe="")}/{quote(key, safe="/")}'

    def load(self, source, key):
        if source is not None:
            return bytes(source)
        if not self.client:
            raise RuntimeError('Private object storage is not configured.')
        response = self.client.get(self.path(key, authenticated=True))
        response.raise_for_status()
        return response.content

    def close(self):
        if self.client:
            self.client.close()
