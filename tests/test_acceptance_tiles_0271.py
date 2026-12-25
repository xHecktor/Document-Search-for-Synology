"""Warm-cache network budget, split pools and bounded local prefetch."""
from dataclasses import replace
from collections import Counter
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from tests import test_tiles as fixture
from tests.test_thumbnails import image_bytes
from document_search.thumbnails.cache import decode_image
from document_search.drive.paths import ResolvedPath
from document_search import observations


class AcceptanceTiles(unittest.TestCase):
    setUpClass=classmethod(fixture.TileTests.setUpClass.__func__)
    setUp=fixture.TileTests.setUp
    tearDown=fixture.TileTests.tearDown
    wait=fixture.TileTests.wait
    rows=fixture.TileTests.rows
    tile_state=fixture.TileTests.tile_state

    def settle(self):
        tiles = self.window.tiles
        self.wait(lambda: not tiles.jobs and not tiles.timer.isActive(), state=self.tile_state)

    def traverse(self):
        w=self.window;bar=w.tiles.view.verticalScrollBar();page=max(1,bar.pageStep())
        for position in list(range(0,bar.maximum()+1,page))+[bar.maximum(),0]:
            bar.setValue(position);w.tiles.refresh();self.settle()

    def test_300_warm_ids_across_both_sizes_have_zero_repeat_network_calls(self):
        self.rows(300);loaded=[];metrics=[];image=decode_image(image_bytes())
        self.load.side_effect=lambda service,hit,path,stage,event:(loaded.append(hit.doc_id),image)[1]
        observations.set_sink(lambda kind,key:metrics.append((kind,key)))
        try:
            self.window.set_result_view('tiles_medium');self.app.processEvents();self.traverse()
            self.assertEqual(len(set(loaded)),300)
            initial=len(loaded)
            self.traverse();self.window.set_result_view('tiles_large');self.app.processEvents();self.traverse()
            self.assertEqual(len(loaded),initial)
            self.assertEqual(max(Counter(loaded).values()),1)
            self.assertNotIn('image_cleared_before_replacement',[kind for kind,key in metrics])
        finally:observations.set_sink(None)

    def test_local_200_prefetch_eight_local_four_network_without_hydration(self):
        self.rows(300);w=self.window
        for index,(hit,path) in enumerate(w.model.rows):
            if index>=100:w.model.rows[index]=(hit,ResolvedPath(r'X:\Drive\Beispiel.jpg',True))
        entered=Counter();maximum=Counter();active=Counter();lock=threading.Lock();release=threading.Event()
        image=decode_image(image_bytes())
        def load(service,hit,path,stage,event):
            kind='local' if path and path.content_available else 'network'
            with lock:
                entered[kind]+=1;active[kind]+=1;maximum[kind]=max(maximum[kind],active[kind])
            try:
                release.wait()
                return image
            finally:
                with lock:active[kind]-=1
        self.load.side_effect=load
        cache = w.tiles.cache
        # Keep the real memory cache and workers. The separate warm-cache test
        # exercises disk caching, including the filesystem-specific trim cost.
        with patch.object(cache, 'get', cache.memory_get), patch.object(cache, 'put', cache.remember):
            try:
                w.set_result_view('tiles_medium')
                self.wait(lambda:entered['local']==8 and entered['network']==4)
                self.assertEqual(w.tiles.local_pool.maxThreadCount(),8)
                self.assertEqual(w.tiles.pool.maxThreadCount(),4)
            finally:
                release.set()
            self.settle()
        self.assertGreaterEqual(entered['local'],200)
        self.assertLess(entered['network'],100)
        self.assertLessEqual(maximum['network'],4)
        self.assertLessEqual(maximum['local'],8)
        self.assertLessEqual(w.tiles.cache.bytes,w.tiles.cache.memory_limit)
