"""Testlauf-Schritte zu Teil L9: Kartenansicht beim Start und während der Suche.

Beide Schritte arbeiten mit erzeugten Treffern im vorhandenen Fenster und
stellen Treffer, Ansicht und Ladezustand danach wieder her. Es geht keine
Anfrage an die NAS.
"""
import os
from time import monotonic


def synthetic_hits(prefix, centers, per_group=3):
    from .search.models import SearchHit

    hits = []
    for group, (lat, lon) in enumerate(centers):
        for index in range(per_group):
            name = f'{prefix} {group + 1}-{index + 1}.jpg'
            hits.append(SearchHit(name, f'/Testlauf/Karte/{name}', '', False, 'jpg',
                                  doc_id=f'karte-{prefix}-{group}-{index}',
                                  photo_coordinates=(lat + index * .001, lon + index * .001)))
    return hits


class MapScenario:
    """Gemeinsamer Rahmen: Zustand sichern, erzeugte Pakete laden, wiederherstellen."""

    def __init__(self, runner):
        self.runner = runner
        self.window = window = runner.window
        self.notice = window.connection_notice
        self.progress = window._search_progress
        self.saved = dict(mode=window.tiles.mode, rows=window.model.rows[:], filters=window.filters.values(),
                          initial=self.notice.initial, loading=self.notice.loading,
                          message=self.notice.empty_message, progress=self.progress.loading,
                          preview=window.preview_button.isChecked())
        self.position = None

    def start_loading(self, *, initial=False):
        window = self.window
        window.model.clear()
        self.progress.loading = True
        self.notice.present('', initial=initial, loading=not initial)

    def add(self, hits):
        self.window.model.append_rows((hit, None) for hit in hits)
        self.window.commit_filters()

    def page(self):
        return self.notice.body_stack.currentWidget()

    def restore(self):
        window = self.window
        view = getattr(window.tiles, 'photo_map', None)
        if view is not None:
            if view.detached is not None:
                view.detached.close()
            if self.position is not None:
                view.set_position(self.position, save=False)
            view.clear_group()
        window.table.selectionModel().clearSelection()
        window.model.clear()
        window.model.append_rows(self.saved['rows'])
        window.filters.restore(self.saved['filters'])
        window.commit_filters()
        self.progress.loading = self.saved['progress']
        self.notice.present(self.saved['message'], initial=self.saved['initial'], loading=self.saved['loading'])
        window.set_result_view(self.saved['mode'], save=False)
        window.preview_button.setChecked(self.saved['preview'])


def map_start_step(runner, *, verify_webview=True):
    """Start in der Kartenansicht: Karte entsteht erst mit der Trefferseite."""
    window = runner.window
    scenario = MapScenario(runner)
    try:
        if getattr(window.tiles, 'photo_map', None) is not None and window.tiles.photo_map.detached is not None:
            window.tiles.photo_map.detached.close()
        window.set_result_view('compact', save=False)
        scenario.start_loading(initial=True)
        fresh = getattr(window.tiles, 'photo_map', None) is None
        window.set_result_view('map', save=False)
        view = window.tiles.photo_map
        scenario.position = view.position
        view.set_position('right', save=False)
        if scenario.page() is window.tiles.stack:
            raise AssertionError('Ohne Treffer muss die Startseite vor der Karte stehen.')
        if fresh and (view.webview is not None or not view.start_pending):
            raise AssertionError('Die Karte darf hinter der Startseite noch kein WebView2 starten.')
        scenario.start_loading()
        hits = synthetic_hits('Start', ((48.0, 11.0), (52.0, 13.0)))
        scenario.add(hits)
        if scenario.page() is not window.tiles.stack or not view.isVisible():
            raise AssertionError('Nach dem ersten Paket muss die Karte statt „Suche läuft“ erscheinen.')
        listing = view.result_list()
        # Teil M10: die eingestellte Liste (Details oder Kacheln) neben der Karte.
        if view.splitter.indexOf(listing) < 0 or not listing.isVisible():
            raise AssertionError('Die eingestellte Trefferliste neben der Karte fehlt.')
        if view.start_pending:
            raise AssertionError('Die sichtbare Karte wurde nicht gestartet.')
        view.update_points()
        if len(view.points) != len(hits) or window.proxy.inner.rowCount() != len(hits):
            raise AssertionError('Karte und Liste zeigen nicht alle Treffer des ersten Pakets.')
        runner.extra.update(karte_neu=fresh, kartenpunkte=len(view.points), listenzeilen=window.proxy.inner.rowCount(),
                            seite='karte', liste=view.list_mode,
                            kartenbreite=view.surface.width(), kartenanteil=round(view.splitter.sizes()[1] / max(1, sum(view.splitter.sizes())), 2))
        if view.position == 'right' and view.surface.width() < min(320, view.splitter.width()):
            raise AssertionError('Die Karte ist schmaler als 320 px (Teil M6).')
    except Exception:
        scenario.restore()
        raise
    if not verify_webview or os.name != 'nt':
        reason = 'Die QML-Probe enthält kein WebView2.' if not verify_webview else 'WebView2 benötigt Windows.'
        runner.extra['webview2_uebersprungen'] = reason
        scenario.restore()
        return
    deadline = monotonic() + 20
    asked = [False]

    def ready():
        try:
            if monotonic() >= deadline or not view.ready and not view.load_timer.isActive():
                raise AssertionError('Die beim Start gewählte Karte meldet keine Markierungen.')
            if not view.ready:
                return False
            data = view.acceptance_result
            if not asked[0] or not data:
                view.acceptance_result = None
                view.update_points()
                view.run('photoMap.status()', 'acceptance')
                asked[0] = True
                return False
            if data.get('markers', 0) <= 0:
                asked[0] = False
                return False
            runner.extra['markierungen'] = data.get('markers')
        except Exception:
            scenario.restore()
            raise
        scenario.restore()
        return True

    runner.wait_for(ready, 25)


def map_during_search_step(runner):
    """Treffer anklicken und Kartengruppen wählen, solange die Suche noch lädt."""
    from PySide6.QtCore import QItemSelectionModel, Qt
    from PySide6.QtTest import QTest

    window = runner.window
    scenario = MapScenario(runner)
    centers = ((48.0, 11.0), (52.0, 13.0), (51.0, 7.0), (53.0, 10.0), (47.0, 8.0), (45.0, 12.0))  # erfundene Punkte auf ganzen Graden
    batches = [synthetic_hits(f'Paket {number + 1}', centers[number * 2:number * 2 + 2]) for number in range(3)]
    proxy = window.proxy
    table = window.table

    def row_of(hit):
        return next((proxy.index(row, 0) for row in range(proxy.rowCount())
                     if proxy.index(row, 0).data(Qt.ItemDataRole.UserRole) == hit), None)

    def selected():
        return [index.data(Qt.ItemDataRole.UserRole) for index in table.selectionModel().selectedRows(0)]

    state = dict(phase='list', chosen=batches[0][1], deadline=monotonic() + 15)
    try:
        if getattr(window.tiles, 'photo_map', None) is not None and window.tiles.photo_map.detached is not None:
            window.tiles.photo_map.detached.close()
        window.set_result_view('compact', save=False)
        window.preview_button.setChecked(True)
        scenario.start_loading()
        scenario.add(batches[0])
        if scenario.page() is not window.tiles.stack:
            raise AssertionError('Nach dem ersten Paket steht noch die Ladeseite.')
        index = row_of(state['chosen'])
        table.scrollTo(index)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         table.visualRect(index).center())
        if selected() != [state['chosen']]:
            raise AssertionError('Der Klick in die Liste wählt während der Suche keinen Treffer.')
    except Exception:
        scenario.restore()
        raise

    def step():
        chosen = state['chosen']
        if state['phase'] == 'list':
            title = window.preview.title.text()
            if chosen.name not in title:
                if monotonic() >= state['deadline']:
                    raise AssertionError('Die Vorschau zeigt den gewählten Treffer nicht.')
                return False
            if not (window._search_progress.loading and window.connection_notice.loading):
                raise AssertionError('Die Suche muss beim Prüfen noch laden.')
            runner.extra.update(auswahl_waehrend_suche=True, vorschau=True)
            window.set_result_view('map', save=False)
            view = window.tiles.photo_map
            scenario.position = view.position
            view.set_position('right', save=False)
            view.update_points()
            first = len(view.points)
            if first != len(batches[0]) or scenario.page() is not window.tiles.stack:
                raise AssertionError('Die Karte zeigt die Gruppen des ersten Pakets nicht.')
            group = [view.token(hit) for hit in batches[0][:3]]
            view.reply('events', [{'type': 'group', 'ids': group}])
            window.commit_filters()
            if window.filters.current.map_group != tuple(group) or proxy.inner.rowCount() != 3:
                raise AssertionError('Eine Kartengruppe lässt sich während der Suche nicht wählen.')
            row = row_of(chosen)
            if row is None:
                raise AssertionError('Der gewählte Treffer fehlt in der Kartengruppe.')
            table.selectionModel().setCurrentIndex(
                row, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
            view.clear_group()
            window.commit_filters()
            for batch in batches[1:]:
                scenario.add(batch)
            view.update_points()
            if selected() != [chosen]:
                raise AssertionError('Nach weiteren Paketen ist die Auswahl verloren.')
            if len(view.points) <= first:
                raise AssertionError('Die Karte zeigt nach weiteren Paketen nicht mehr Gruppen.')
            runner.extra.update(kartenpunkte_erstes_paket=first, kartenpunkte_ende=len(view.points),
                                gruppe_gewaehlt=True, auswahl_erhalten=True,
                                laedt_noch=bool(window._search_progress.loading))
            return True
        return True

    def ready():
        try:
            done = step()
        except Exception:
            scenario.restore()
            raise
        if done:
            scenario.restore()
        return done

    runner.wait_for(ready, 20)
