"""Live snapshots use their own explicit format, without mutating VOD configuration."""
import hashlib
import json
from pathlib import Path
import tempfile

from data.live import read_live_catalogue
from data.minio_store import MinioStore, dataset_name, sha256

FORMAT = 'psm-live-jsonl'
FILES = ('catalogue.jsonl', 'schema.json')


class LiveStore(MinioStore):
    def publish_dataset(self, directory, dataset):
        directory = Path(directory)
        rows = read_live_catalogue(directory / 'catalogue.jsonl')
        name = dataset_name(dataset)
        prefix = f'datasets/{name}'
        if self._exists(prefix + '/manifest.json'):
            raise ValueError('Live dataset already published')
        files = {file: {'size': (directory / file).stat().st_size, 'sha256': sha256(directory / file)} for file in FILES}
        for file in FILES:
            self.client.fput_object(self.bucket, prefix + '/' + file, str(directory / file), content_type='application/json')
        self._put_json(prefix + '/manifest.json', dict(schema_version=1, dataset=name,
                       catalog_format=FORMAT, counts={p: len(v) for p, v in rows.items()}, files=files))

    def download_dataset(self, cache_root, dataset):
        name = dataset_name(dataset)
        prefix = f'datasets/{name}'
        cache_root = Path(cache_root)
        cache_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache_root) as temporary:
            temporary = Path(temporary)
            self.client.fget_object(self.bucket, prefix + '/manifest.json', str(temporary / 'manifest.json'))
            manifest = json.loads((temporary / 'manifest.json').read_text())
            if (manifest.get('schema_version') != 1 or manifest.get('dataset') != name
                    or manifest.get('catalog_format') != FORMAT or set(manifest.get('files', {})) != set(FILES)):
                raise ValueError('Invalid live dataset manifest')
            for file in FILES:
                self.client.fget_object(self.bucket, prefix + '/' + file, str(temporary / file))
                info = manifest['files'][file]
                if (temporary / file).stat().st_size != info['size'] or sha256(temporary / file) != info['sha256']:
                    raise ValueError('Live dataset checksum mismatch')
            rows = read_live_catalogue(temporary / 'catalogue.jsonl')
            if manifest.get('counts') != {p: len(v) for p, v in rows.items()}:
                raise ValueError('Live dataset counts mismatch')
            fingerprint = hashlib.sha256((temporary / 'manifest.json').read_bytes()).hexdigest()
            destination = cache_root / name / fingerprint
            destination.mkdir(parents=True, exist_ok=True)
            for file in (*FILES, 'manifest.json'):
                (temporary / file).replace(destination / file)
            return destination
