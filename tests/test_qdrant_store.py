import unittest
from retrieval.qdrant_store import point_id, validate_vectors


class QdrantBoundaryTest(unittest.TestCase):
    def test_stable_scoped_ids(self):
        row = {'id': 'same', 'source_psm': 'ard', 'content_scope': 'vod'}
        self.assertEqual(point_id(row), point_id(dict(row)))
        self.assertNotEqual(point_id(row), point_id(dict(row, source_psm='3cat')))
        with self.assertRaises(ValueError):
            point_id(dict(row, content_scope='live'))

    def test_bad_vectors(self):
        for vectors in ([[float('nan')]], [[0.0]], [[True]], [[1.0], [1.0, 2.0]], []):
            with self.assertRaises(ValueError):
                validate_vectors(vectors, 2 if len(vectors) == 2 else 1)
        self.assertEqual(validate_vectors([[1.0, 2.0]], 1), 2)
