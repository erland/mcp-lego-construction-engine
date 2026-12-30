"""PNG thumbnail projection, depth ordering and bounded cache behavior."""
import struct
import unittest
from unittest.mock import Mock, patch
import zlib

import numpy as np

from lego_engine.preview import PreviewUnavailable, HEADER, VERTEX, mesh_bounds, combine_meshes
from lego_engine.thumbnail import (BACKGROUND, WIDTH, HEIGHT, ThumbnailCache,
                                   rasterize, png, thumbnail_pixels)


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


class Kept:
    """A storage that keeps pictures as the database does."""
    def __init__(self):
        self.rows = {}

    def load_thumbnail(self, model_id, owner, revision, renderer):
        return self.rows.get((model_id, owner, revision, renderer))

    def save_thumbnail(self, model_id, owner, revision, renderer, data, message=None):
        self.rows[model_id, owner, revision, renderer] = data, message


class ModelCardTest(unittest.TestCase):
    def test_a_kept_picture_is_not_drawn_again_even_after_a_restart(self):
        engine = Mock(storage=Kept())
        with patch.object(ThumbnailCache, 'get', return_value=b'picture') as draw:
            for cache in (ThumbnailCache(), ThumbnailCache()):
                self.assertEqual(cache.card(engine, 'm', 3, 'alice'), b'picture')
            self.assertEqual(draw.call_count, 1)
            cache.card(engine, 'm', 4, 'alice')
            self.assertEqual(draw.call_count, 2)

    def test_a_model_too_complex_to_draw_is_tried_once(self):
        engine = Mock(storage=Kept())
        with patch.object(ThumbnailCache, 'get', side_effect=PreviewUnavailable('too much')) as draw:
            for _ in range(2):
                with self.assertRaisesRegex(PreviewUnavailable, 'too much'):
                    ThumbnailCache().card(engine, 'm', 3, 'alice')
        self.assertEqual(draw.call_count, 1)


class ThumbnailTest(unittest.TestCase):
    def test_part_preview_missing_connector_metadata(self):
        from lego_engine.part_preview import part_comparison
        engine = Mock()
        mechanics = engine.mechanics
        mechanics.capabilities.return_value = []
        mechanics.info.return_value.connectors = []
        with patch('lego_engine.part_preview.preview_snapshot',
                   return_value=HEADER.pack(b'LEGO', 0, 0,0,0, 20,20,20)), \
             patch('lego_engine.part_preview.thumbnail_pixels',
                   return_value=np.zeros((300,360,3), dtype=np.uint8)) as render:
            for found, status in [(False, 'unavailable'), (True, 'not_identified')]:
                mechanics.info.return_value.found = found
                meta, images = part_comparison(engine, 'part', 16, [0], ['top'], show_connectors=True)
                self.assertEqual(meta['connector_metadata'], status)
                self.assertEqual(meta['connector_count'], 0)
                self.assertEqual(meta['connector_markers_shown'], 0)
                self.assertEqual(render.call_args.kwargs['markers_scene'], [])
                self.assertEqual(read_png(images['top']).shape, (324,480,3))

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

    def test_shared_camera_keeps_base_pixels_fixed(self):
        def mesh(points, color):
            vertices = np.zeros(3, dtype=VERTEX)
            vertices['position'] = points
            vertices['normal'] = [0,1,0]
            vertices['color'] = [*color,255]
            return HEADER.pack(b'LEGO', 3, *vertices['position'].min(axis=0),
                               *vertices['position'].max(axis=0)) + vertices.tobytes()
        base = mesh([[0,0,0], [20,0,0], [0,0,20]], (120,120,120))
        left = mesh([[-40,0,0], [-20,0,0], [-40,0,20]], (255,0,0))
        right = mesh([[40,0,0], [60,0,0], [40,0,20]], (255,0,0))
        frame = mesh_bounds([base,left,right])
        first = thumbnail_pixels(combine_meshes(base,left), 'top', frame_bounds=frame)
        second = thumbnail_pixels(combine_meshes(base,right), 'top', frame_bounds=frame)
        # Shared camera means the identical neutral triangle occupies exactly
        # the same screen pixels despite candidates extending to opposite sides.
        neutral = lambda a: np.all(a[:,:,0:1] == a, axis=2)
        self.assertGreater(np.count_nonzero(neutral(first)), 20)
        np.testing.assert_array_equal(neutral(first), neutral(second))
        self.assertFalse(np.array_equal(first, second))

    def test_depth_edges_reveal_same_color_steps(self):
        triangles = np.array([[[0,0,0], [100,0,0], [0,100,0]],
                              [[10,10,5], [50,10,5], [10,50,5]]], dtype=np.float32)
        colors = np.array([[200,0,0], [200,0,0]], dtype=np.uint8)
        plain = rasterize(triangles, colors)
        marked = rasterize(triangles, colors, depth_edge_threshold=1)
        np.testing.assert_array_equal(plain[10,20], [200,0,0])
        np.testing.assert_array_equal(marked[10,20], [130,0,0])
        np.testing.assert_array_equal(marked[20,20], [200,0,0])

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

    def test_detailed_size_fallback_and_view_cache(self):
        engine = Mock()
        engine.inspect_model.return_value = {'revision': 1}
        cache = ThumbnailCache()
        with patch('lego_engine.thumbnail.preview_snapshot', return_value=b'mesh'), \
             patch('lego_engine.thumbnail.thumbnail_from_mesh',
                   side_effect=[PreviewUnavailable('complex'), b'small', b'top']) as render:
            self.assertEqual(cache.get(engine, 'model', 1, 'alice', detailed=True), b'small')
            self.assertEqual(cache.get(engine, 'model', 1, 'alice', detailed=True), b'small')
            self.assertEqual(cache.get(engine, 'model', 1, 'alice', 'top', detailed=True), b'top')
            self.assertEqual(render.call_count, 3)
            self.assertEqual(render.call_args_list[0].args, (b'mesh', 'isometric', 640, 400))
            self.assertEqual(render.call_args_list[1].args, (b'mesh', 'isometric'))
