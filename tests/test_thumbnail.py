"""PNG thumbnail projection, depth ordering and bounded cache behavior."""
import struct
import unittest
from unittest.mock import Mock, patch
import zlib

import numpy as np

from lego_engine.preview import PreviewUnavailable
from lego_engine.thumbnail import (BACKGROUND, WIDTH, HEIGHT, ThumbnailCache,
                                   rasterize, png)


def read_png(data):
    assert data.startswith(b'\x89PNG\r\n\x1a\n')
    offset, payload = 8, []
    while offset < len(data):
        size, kind = struct.unpack_from('>I4s', data, offset)
        body = data[offset+8:offset+8+size]
        assert zlib.crc32(kind+body) == struct.unpack_from('>I', data, offset+8+size)[0]
        if kind == b'IHDR':
            width, height, bits, color, *_ = struct.unpack('>2I5B', body)
            assert (bits, color) == (8, 2)
        elif kind == b'IDAT':
            payload.append(body)
        offset += size+12
    raw = np.frombuffer(zlib.decompress(b''.join(payload)), dtype=np.uint8).reshape(height, width*3+1)
    assert np.all(raw[:, 0] == 0)
    return raw[:, 1:].reshape(height, width, 3)


class ThumbnailTest(unittest.TestCase):
    def test_depth_and_png(self):
        front = [[10, 10, 5], [50, 10, 5], [10, 50, 5]]
        back = [[10, 10, -5], [50, 10, -5], [10, 50, -5]]
        triangles = np.array([front, back], dtype=np.float32)
        colors = np.array([[255, 0, 0], [0, 0, 255]], dtype=np.uint8)
        image = rasterize(triangles, colors)
        np.testing.assert_array_equal(image, rasterize(triangles[::-1], colors[::-1]))
        np.testing.assert_array_equal(image[20, 20], colors[0])
        np.testing.assert_array_equal(image[0, 0], BACKGROUND)
        self.assertEqual(image.shape, (HEIGHT, WIDTH, 3))
        np.testing.assert_array_equal(read_png(png(image)), image)
        with patch('lego_engine.thumbnail.MAX_PIXEL_TESTS', 1):
            with self.assertRaises(PreviewUnavailable):
                rasterize(triangles, colors)

    def test_cache_hit_and_revision_authorization(self):
        engine = Mock()
        engine.inspect_model.return_value = {'revision': 1}
        cache = ThumbnailCache()
        with patch('lego_engine.thumbnail.preview_snapshot', return_value=b'mesh') as mesh, \
             patch('lego_engine.thumbnail.thumbnail_from_mesh', return_value=b'png') as render, \
             patch('lego_engine.thumbnail.CACHE_SIZE', 1):
            self.assertEqual(cache.get(engine, 'model', 1, 'alice'), b'png')
            self.assertEqual(cache.get(engine, 'model', 1, 'alice'), b'png')
            self.assertEqual(render.call_count, 1)
            self.assertEqual(engine.inspect_model.call_count, 2)
            engine.inspect_model.side_effect = ValueError('Unknown model')
            with self.assertRaisesRegex(ValueError, 'Unknown model'):
                cache.get(engine, 'model', 1, 'bob')
            engine.inspect_model.side_effect = None
            engine.inspect_model.return_value = {'revision': 2}
            with self.assertRaisesRegex(ValueError, 'Stale revision'):
                cache.get(engine, 'model', 1, 'alice')
            cache.get(engine, 'model', 2, 'alice')
            self.assertEqual(mesh.call_count, 2)
            self.assertEqual(len(cache.items), 1)
