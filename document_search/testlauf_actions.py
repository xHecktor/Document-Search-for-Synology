"""Read-only acceptance actions using production controls and measured events."""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
from .ui.latency import testlauf_work
import time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPainter
from PySide6.QtTest import QTest
from .errors import ConfigurationError
from .testlauf_kit_surface import KitSurfaceSteps
from .testlauf_widgets import rect_data


class InspectionActions(KitSurfaceSteps):
    def inspection_action(self, step):
        action=step['aktion'];w=self.window
        if action in ('sprachpruefung', 'textvergleich', 'sprachneustart'):
            from .testlauf_44_43_a import restart_step, window_step

            (restart_step if action == 'sprachneustart' else window_step)(self, step)
        elif action in ('einstellungen_hoehe', 'trefferfilter_5000', 'handbuch', 'ocr_reaktion'):
            from . import testlauf_0421

            if action == 'einstellungen_hoehe':
                testlauf_0421.settings_height_step(self, step['seite'])
            elif action == 'trefferfilter_5000':
                testlauf_0421.result_filter_step(self)
            elif action == 'handbuch':
                testlauf_0421.handbook_step(self)
            else:
                testlauf_0421.overlay_step(self)
        elif action == 'konten_bestand':
            from .testlauf_0440 import account_data_step
            self.extra.update(account_data_step())
        elif action == 'konten_sitzungen':
            from .testlauf_0440 import account_sessions_step
            self.extra.update(account_sessions_step())
        elif action == 'konten_bindungen':
            from .testlauf_0440 import account_bindings_step
            from .ui.latency import testlauf_work
            with testlauf_work():
                self.extra.update(account_bindings_step())
        elif action == 'konten_oeffnungswege':
            from .testlauf_0440 import account_routes_step
            self.extra.update(account_routes_step())
        elif action == 'konten_browserprofile':
            from .testlauf_0440 import account_browser_step
            self.extra.update(account_browser_step())
        elif action == 'konten_wechsel':
            from .testlauf_0440 import account_switch_step
            account_switch_step(self)
        elif action == 'konten_suche':
            from .testlauf_0440 import account_live_search_step, account_search_step
            from .ui.latency import testlauf_work
            with testlauf_work():
                self.extra['synthetisch'] = account_search_step()
                account_live_search_step(self, step.get('suchtext', ''))
        elif action == 'konten_berichte':
            from .testlauf_0440 import account_report_step
            self.extra.update(account_report_step())
        elif action == 'photos_zuordnung':
            from .testlauf_photos import photo_live_mapping_step, photo_mapping_step
            self.extra['synthetisch'] = photo_mapping_step()
            photo_live_mapping_step(self, step.get('dateipfad', ''))
        elif action == 'photos_dateiinformationen':
            from .testlauf_photos import photo_details_step, photo_live_details_step
            self.extra['synthetisch'] = photo_details_step()
            photo_live_details_step(self, step.get('dateipfad', ''))
        elif action == 'photos_fehlerfaelle':
            from .testlauf_photos import photo_failure_step
            self.extra.update(photo_failure_step())
        elif action in ('karten_kacheln', 'karten_ansicht', 'karten_auskoppeln_beim_laden', 'karten_album'):
            from .testlauf_photo_map import live_map_step, map_detach_loading_step, map_step, tiles_step
            if action == 'karten_kacheln':
                self.extra.update(tiles_step())
            elif action == 'karten_ansicht':
                map_step(self)
            elif action == 'karten_auskoppeln_beim_laden':
                map_detach_loading_step(self)
            else:
                live_map_step(self, step.get('album', ''))
        elif action in ('karten_start', 'karten_waehrend_suche'):
            from .testlauf_karte_start import map_during_search_step, map_start_step
            if action == 'karten_start':
                map_start_step(self)
            else:
                map_during_search_step(self)
        elif action == 'photos_seitenleiste':
            from .testlauf_nachtrag_l import photo_sidebar_step
            self.extra.update(photo_sidebar_step())
        elif action == 'netzwerkfreigabe_konto':
            from .testlauf_nachtrag_l import share_account_step
            self.extra.update(share_account_step())
        elif action == 'vorschlaege_alle_korrekturen':
            from .testlauf_nachtrag_l import suggestion_rows_step
            self.extra.update(suggestion_rows_step(self.window))
        elif action == 'suchwoerter':
            from .testlauf_nachtrag_l import search_words_step
            self.extra.update(search_words_step())
        elif action == 'speicherorte_kontowechsel':
            from .testlauf_nachtrag_l import storage_switch_step
            self.extra.update(storage_switch_step())
        elif action == 'speicherorte_seite':
            from .testlauf_nachtrag_l import storage_page_step
            self.extra.update(storage_page_step())
        elif action == 'speicherort_dialog':
            from .testlauf_nachtrag_l import mapping_dialog_step
            self.extra.update(mapping_dialog_step())
        elif action == 'netzwerkfreigaben_werkzeug':
            from .testlauf_nachtrag_l import shares_tool_step
            self.extra.update(shares_tool_step())
        elif action == 'photos_konten':
            from .testlauf_nachtrag_l import photos_accounts_step
            self.extra.update(photos_accounts_step())
        elif action == 'suchwoerter_begrenzt':
            from .testlauf_nachtrag_p import search_words_limits_step
            self.extra.update(search_words_limits_step())
        elif action == 'karte_trefferfilter':
            from .testlauf_nachtrag_p import map_filters_step
            self.extra.update(map_filters_step(self))
        elif action == 'suchknopf_breite':
            from .testlauf_nachtrag_p import search_button_width_step
            self.extra.update(search_button_width_step())
        elif action == 'tippliste_korrektur':
            from .testlauf_nachtrag_p import typing_list_correction_step
            self.extra.update(typing_list_correction_step(self))
        elif action == 'echt_suchwoerter':
            from .testlauf_echter_weg import search_words_step
            self.extra.update(search_words_step(self, step))
        elif action in ('operatoren_funktion', 'echt_operatoren_funktion'):
            from .testlauf_44_o1 import action as operator_step
            operator_step(self, step)
        elif action in ('operatoren_hilfe', 'operatoren_argument', 'operatoren_fehler', 'operatoren_formel',
                        'operatoren_umbruch', 'operatoren_paar', 'operatoren_platzhalter'):
            from .testlauf_44_o2 import action as operator_ui_step
            operator_ui_step(self, step)
        elif action in ('operatoren_namensliste', 'operatoren_kontextmenue', 'operatoren_umfang', 'begriffe_filter'):
            # Auftrag 44 Nacharbeit (9): echter Weg mit Tasten, Messwerte aus dem Widget-Baum.
            from .testlauf_44_v import action as rework_44_step
            rework_44_step(self, step)
        elif action in ('operatoren_begriffe', 'operatoren_begriffe_menue', 'echt_operatoren_begriffe'):
            from .testlauf_44_o3 import action as operator_term_step
            operator_term_step(self, step)
        elif action == 'echt_netzwerk':
            from .testlauf_echter_weg import network_step
            self.extra.update(network_step(self, step))
        elif action in WIE_GETIPPT_STEPS:
            # Teil S-c (Plan 0481): „Wie getippt nehmen“; echt_* mit Proben an die NAS (nur lesend).
            from . import testlauf_wie_getippt as wie_getippt
            self.extra.update(getattr(wie_getippt, WIE_GETIPPT_STEPS[action])(self, step))
        elif action in SCHREIBWEISEN_STEPS:
            # Abnahme S-d (Plan 0490): Schreibweisen im Dateinamen; echt_* an die NAS (nur lesend).
            from . import testlauf_schreibweisen as schreibweisen
            self.extra.update(getattr(schreibweisen, SCHREIBWEISEN_STEPS[action])(self, step))
        elif action in LADEN_STEPS:
            # Abnahme L (Plan 0530): Laden und Speicher; echt_* an die NAS (nur lesend).
            from . import testlauf_laden as laden
            self.extra.update(getattr(laden, LADEN_STEPS[action])(self, step))
        elif action in SCHREIBWEISEN_INHALT_STEPS:
            # Abnahme S-e (Plan 0520): Schreibweisen im Inhalt; echt_* an die NAS (nur lesend).
            from . import testlauf_schreibweisen_inhalt as schreibweisen_inhalt
            self.extra.update(getattr(schreibweisen_inhalt, SCHREIBWEISEN_INHALT_STEPS[action])(self, step))
        elif action in ('fundstelle', 'echt_fundstelle'):
            from . import testlauf_fundstelle

            measure = testlauf_fundstelle.fixture_step if action == 'fundstelle' else testlauf_fundstelle.real_step
            self.extra.update(measure(self, step))
        elif action in SUCHWOERTER_STEPS:
            # Teil S-b (Plan 0480): erzeugtes Wörterbuch, gestellter Suchdienst, keine Spuren.
            from . import testlauf_suchwoerter as suchwoerter
            self.extra.update(getattr(suchwoerter, SUCHWOERTER_STEPS[action])(self, step))
        elif action == 'rechtschreibung_aufbau':
            from .testlauf_rechtschreibung import setup_step
            self.extra.update(setup_step(self, step))
        elif action == 'rechtschreibung_faelle':
            from .testlauf_rechtschreibung import cases_step
            self.extra.update(cases_step(self, step))
        elif action == 'rechtschreibung_sprachen':
            from .testlauf_echter_weg import spelling_languages_step
            self.extra.update(spelling_languages_step(self, step))
        elif action in ('wortzeile_leer', 'verlauf_beim_tippen', 'wortmenue_vor_suche', 'netzwerk_neustart',
                        'speicherorte_anmeldungen', 'netzwerk_programmstart', 'suchknopf_laufende_suche'):
            # Runde nach 0460g, Punkte 1 bis 3 und 5.
            from . import testlauf_runde_0460g as runde
            step_function = {'wortzeile_leer': runde.word_line_empty_step,
                             'verlauf_beim_tippen': runde.history_typing_step,
                             'wortmenue_vor_suche': runde.word_menu_before_search_step,
                             'netzwerk_neustart': runde.network_restart_step,
                             'speicherorte_anmeldungen': runde.storage_logins_step,
                             'netzwerk_programmstart': runde.autoconnect_step,
                             'suchknopf_laufende_suche': runde.search_button_running_step}[action]
            self.extra.update(step_function(self))
        elif action == 'echt_karte':
            from .testlauf_echter_weg import map_step
            self.extra.update(map_step(self, step))
        elif action == 'schliessen_unterprozess':
            from .testlauf_schliessen import subprocess_close_step
            subprocess_close_step(self, step)
        elif action in ('haenger_art', 'echt_haenger', 'sortieren_last', 'tls_kontext', 'netzlage'):
            from .testlauf_haenger import (
                echt_haenger_step, haenger_art_step, network_location_step, sort_load_step, tls_context_step,
            )
            measure = {'haenger_art': haenger_art_step, 'echt_haenger': echt_haenger_step,
                       'sortieren_last': sort_load_step, 'tls_kontext': tls_context_step,
                       'netzlage': network_location_step}
            measure[action](self, step)
        elif action in ('startbild', 'echt_start'):
            # Teil Q-c (Plan 0500c): Startbild und Startmessung über eigene Prozesse.
            from .testlauf_startbild import echt_start_step, startbild_step
            (startbild_step if action == 'startbild' else echt_start_step)(self, step)
        elif action == 'diagnose_teilen':
            from .testlauf_45_p import share_diagnosis_step  # Auftrag 45 P5
            share_diagnosis_step(self)
        elif action == 'begriffe_unveraendert':
            from .testlauf_nachtrag_p import terms_unchanged_step
            self.extra.update(terms_unchanged_step(self))
        elif action == 'netzwerkfreigaben_konten':
            from .testlauf_nachtrag_p import network_shares_accounts_step
            self.extra.update(network_shares_accounts_step())
        elif action == 'verbinden_ohne_kennwort':
            from .testlauf_nachtrag_p import connect_without_password_step
            self.extra.update(connect_without_password_step())
        elif action in ('k_abbruch_leer', 'k_dritter_klick', 'k_hinweis_zuordnung', 'k_leerer_abschnitt'):
            from .testlauf_44_k import run_step  # Auftrag 44 K, Plan 0620
            self.extra.update(run_step(self, action))
        elif action in ('b_begriffe_gruppen', 'b_begriffe_echt'):
            from .testlauf_44_b import run_step  # Auftrag 44 B, Plan 0610
            self.extra.update(run_step(self, action, step))
        elif action == 'photos_zwei_suchen':
            from .testlauf_nachtrag_n import photos_two_searches_step
            self.extra.update(photos_two_searches_step(self))
        elif action == 'universal_ausfall':
            from .testlauf_nachtrag_n import universal_failure_step
            self.extra.update(universal_failure_step(self))
        elif action == 'smb_abweichungen':
            from .testlauf_nachtrag_n import smb_deviations_step
            self.extra.update(smb_deviations_step())
        elif action == 'smb_besitzer':
            from .testlauf_nachtrag_l import smb_owner_step
            self.extra.update(smb_owner_step())
        elif action == 'zuordnung_trennen':
            from .testlauf_nachtrag_l import mapping_disconnect_step
            self.extra.update(mapping_disconnect_step())
        elif action == 'rechtschreibung_start':
            from .testlauf_nachtrag_l import spelling_start_step
            self.extra.update(spelling_start_step())
        elif action == 'nas_verwalten':
            from .testlauf_0441 import nas_management_step
            self.extra.update(nas_management_step())
        elif action == 'rechtschreibung_einstellungen':
            from .testlauf_0441 import spelling_settings_step
            self.extra.update(spelling_settings_step())
        elif action == 'rechtschreibhinweis':
            from .testlauf_0441 import spelling_notice_step
            self.extra.update(spelling_notice_step())
        elif action == 'trefferfilter_seitenleiste':
            from .testlauf_0441 import result_filter_sidebar_step
            from .ui.latency import testlauf_work
            with testlauf_work():
                self.extra.update(result_filter_sidebar_step())
        elif action == 'konten_ansicht':
            from .testlauf_0441 import account_layout_step
            account_layout_step(self)
        elif action == 'einrichtung_uebersicht':
            from .testlauf_0441 import setup_overview_step
            setup_overview_step(self)
        elif action == 'konto_hinzufuegen':
            from .testlauf_0441 import add_account_step
            add_account_step(self)
        elif action == 'konten_start':
            from .testlauf_0441 import startup_accounts_step
            self.extra.update(startup_accounts_step())
        elif action == 'vorschauen_gefiltert':
            from .testlauf_0441 import filtered_preview_batch_step
            filtered_preview_batch_step(self)
        elif action == 'konten_speicherorte':
            from .testlauf_0441 import storage_accounts_step
            self.extra.update(storage_accounts_step())
        elif action == 'nas_verbindung':
            from .testlauf_0441 import nas_settings_step
            self.extra.update(nas_settings_step())
        elif action == 'begriffe_echt':
            from .testlauf_vocabulary import installed_vocabulary_step
            installed_vocabulary_step(self)
        elif action == 'wikdict_neu_einlesen':
            from .testlauf_0430_evening import wikdict_reimport_step
            self.extra.update(wikdict_reimport_step())
        elif action == 'protokollwechsel_sperre':
            from .testlauf_0440 import diagnostic_rollover_step
            self.extra.update(diagnostic_rollover_step())
        elif action == 'photos_bewertung':
            from .testlauf_photos import photo_rating_step
            self.extra.update(photo_rating_step())
        elif action == 'photos_verzeichnis':
            from .testlauf_photos import photo_inventory_step
            self.extra.update(photo_inventory_step())
        elif action == 'photos_alben':
            from .testlauf_photos import photo_album_step
            self.extra.update(photo_album_step())
        elif action == 'photos_diff':
            from .testlauf_photos import photo_diff_step
            self.extra.update(photo_diff_step())
        elif action == 'photos_miniatur':
            from .testlauf_photos import photo_thumbnail_step
            self.extra.update(photo_thumbnail_step())
        elif action == 'photos_rechte':
            from .testlauf_photos import photo_permissions_step
            self.extra.update(photo_permissions_step())
        elif action == 'photos_parallel':
            from .testlauf_photos import photo_parallel_step
            photo_parallel_step(self)
        elif action == 'photos_dateipaar':
            from .testlauf_photos import photo_pair_step
            self.extra.update(photo_pair_step())
        elif action == 'photos_suche':
            from .testlauf_photos import photo_live_search_step, photo_search_step
            self.extra['synthetisch'] = photo_search_step()
            photo_live_search_step(self, step.get('tag', ''))
        elif action == 'start_eingabe':
            from .testlauf_startup import check_startup_typing
            check_startup_typing(self)
        elif action in ('suchfeld_tippen', 'bedeutungsgruppen'):
            from . import testlauf_0430_evening
            if action == 'suchfeld_tippen':
                testlauf_0430_evening.typing_step(self)
            else:
                testlauf_0430_evening.meaning_step(self)
        elif action == 'rechtschreibkorrektur':
            from .testlauf_0430 import spelling_step
            spelling_step(self)
        elif action in {'openthesaurus_synonyme', 'treffer_nachladen_3000', 'woerterbuch_programme'}:
            from . import testlauf_0430
            if action == 'openthesaurus_synonyme':
                testlauf_0430.open_thesaurus_step(self)
            elif action == 'treffer_nachladen_3000':
                testlauf_0430.append_results_step(self, step)
            else:
                testlauf_0430.dictionary_programs_step(self)
        elif action in {'ocr_automatisch', 'ocr_zeichenzuordnung', 'libreoffice_thesauri', 'woerterbuch_vorschlaege'}:
            from . import testlauf_0430

            if action == 'ocr_automatisch':
                testlauf_0430.ocr_policy_step(self)
            elif action == 'ocr_zeichenzuordnung':
                testlauf_0430.repair_step(self)
            elif action == 'libreoffice_thesauri':
                testlauf_0430.thesauri_step(self)
            else:
                testlauf_0430.vocabulary_step(self)
        elif action == 'wortformen_ohne_woerterbuch':
            from .search.related_terms import word_forms

            expected = {
                'Lehrerin': 'Lehrerinnen', 'Pianistin': 'Pianistinnen',
                'Demonstrantin': 'Demonstrantinnen', 'Studentin': 'Studentinnen',
                'Lohn': 'Löhne', 'Arzt': 'Ärzte', 'Flug': 'Flüge', 'Zug': 'Züge',
                'Gast': 'Gäste', 'Rat': 'Räte', 'Platz': 'Plätze', 'Saft': 'Säfte',
                'Topf': 'Töpfe', 'Termin': None, 'Benzin': None, 'Magazin': None,
                'Kamin': None, 'Flaum': None, 'Tee': None,
            }
            started = time.perf_counter()
            forms = {word: word_forms(word) for word in expected}
            self.extra.update(wortformen=forms, dauer_ms=(time.perf_counter() - started) * 1000)
            for word, first in expected.items():
                if next(iter(forms[word]), None) != first:
                    raise AssertionError(f'Unerwartete Wortformen für {word}: {forms[word]}')
        elif action=='trefferfilter':self.result_filter_step(step)
        elif action=='suche_abbrechen':self.cancel_search_step(step)
        elif action=='suchhilfe':
            if step['zustand']=='schliessen':
                if w._help_popup is not None: w._help_popup.hide()
                self.extra['sichtbar']=False
            else:
                if w._help_popup is not None: w._help_popup.hide()
                w.search_input.help_action.trigger()
                def ready():
                    popup=w._help_popup
                    self.extra.update(sichtbar=popup.isVisible(),inhaltshoehe=popup.content_height(),
                        scrollbalken=popup.scroll.verticalScrollBar().isVisible(),bild=self.surface_picture(popup,'suchhilfe'),
                        search_help_geometry=[r for r in self.diagnostic_events[self.diagnostic_cursor:] if r['event']=='search_help_geometry'])
                    return popup.isVisible()
                self.wait_for(ready)
        elif action=='dialog':self.dialog_step(step)
        elif action=='trennleiste_ziehen':self.drag_step(step)
        elif action=='vorschau_layout':
            w.preview_button.setChecked(True);w.set_preview_position({'rechts':'right','unten':'bottom'}[step['wert']])
            pane=w.preview
            old=(pane.minimumWidth(),pane.maximumWidth(),pane.information_mode)
            if 'breite' in step:pane.setFixedWidth(step['breite'])
            if 'informationen' in step:
                pane.details_button.setChecked(True)
                pane.set_information_mode(step['informationen'],save=False)
            if 'reiter' in step:
                pane.set_information_mode('tabs',save=False)
                w.preview.details_button.setChecked(True)
                w.preview.tabs.setCurrentWidget(w.preview.details if step['reiter']=='informationen' else w.preview.preview_frame)
            def ready():
                pane=w.preview
                try:
                    pane.set_layout(pane.preview_layout)
                    self.extra.update(dokument_sichtbar=pane.preview_frame.isVisible(),informationen_sichtbar=pane.details.isVisible(),
                        reiter=pane.tabs.currentIndex(),bild=self.surface_picture(w,'vorschau-layout'))
                    if 'informationen' in step:
                        tabs=[pane.tabs.tabText(i) for i in range(pane.tabs.count())] if pane.tabs.isVisible() else []
                        content=pane.notice if pane.notice.isVisible() else pane.tabs if pane.tabs.isVisible() else pane.splitter
                        gap=content.mapTo(pane,QPoint()).y()-(pane.toolbar.mapTo(pane,QPoint()).y()+pane.toolbar.height())
                        self.extra.update(reiter=tabs,abstand_oben=gap,vorschaubreite=pane.width(),informationen=step['informationen'])
                        tabbed = step['informationen'] == 'tabs' or step['informationen'] == 'auto' and pane.width() < 720
                        expected = [pane.preview_frame, pane.details] if tabbed else []
                        pages = [pane.tabs.widget(i) for i in range(pane.tabs.count())] if pane.tabs.isVisible() else []
                        if pages != expected:
                            raise AssertionError('Unerwartete Reiter in der Vorschau.')
                        if gap>8:raise AssertionError(f'Abstand über dem Vorschauinhalt: {gap} px, höchstens 8 px.')
                finally:
                    if 'breite' in step:pane.setMinimumWidth(old[0]);pane.setMaximumWidth(old[1])
                    if 'informationen' in step or 'reiter' in step:pane.set_information_mode(old[2],save=False)
                return True
            self.wait_for(ready)
        elif action=='office_folge':self.office_sequence(step)
        elif action=='beenden':
            self.reset_test_filters()
            self.extra['close_step']=[];self.extra['close_timeout']=[]
            self.close_requested_by_runner = True
            self.window.close()
            def ready():
                if self.extra['close_timeout']:raise TimeoutError('close_timeout')
                return any(r.get('step')=='destroy_window' for r in self.extra['close_step'])
            self.wait_for(ready,8)
        else:return False
        return True

    def cancel_search_step(self,step):
        """Start and immediately cancel through the real search button."""
        w=self.window;state={}
        def ready():
            if not self.idle():return False
            if 'rows' not in state:
                started=time.perf_counter()
                if not w.search_button.isEnabled():raise ConfigurationError('Die Oberfläche erlaubt diesen Suchentwurf nicht.')
                w.search_button.click();self.wire_tasks()
                self.extra['knopf_laufend']=w.search_button.text()
                if w.search_bar.search_button_mode() != 'cancel':raise AssertionError('Die Suchschaltfläche bietet keinen Abbruch an.')
                w.search_button.click()
                self.extra.update(abgebrochen=w.search_aborted,knopf_danach=w.search_button.text(),status=w.status.text(),
                    dauer_ms=round((time.perf_counter()-started)*1000,2))
                if not w.search_aborted or w.search_bar.search_button_mode() == 'cancel':raise AssertionError('Suchabbruch wurde nicht übernommen.')
                state['rows']=tuple(w.model.rows)
                return False
            self.extra['verspaetete_treffer_verworfen']=tuple(w.model.rows)==state['rows']
            if not self.extra['verspaetete_treffer_verworfen']:raise AssertionError('Abgebrochene Suche hat nachträglich Treffer ergänzt.')
            return True
        self.wait_for(ready,step.get('timeout_s',60))

    def result_filter_step(self,step):
        w=self.window;panel=w.filters;values=step['werte'];area=step['abschnitt']
        if step.get('zuruecksetzen'):panel.reset_button.click()
        if area=='dateityp':
            allowed=set(panel.categories.checkboxes)|set(panel.extension_choices.checkboxes)
            if set(values)-allowed:raise ConfigurationError('Unbekannter Dateityp in geladenen Treffern.')
            from dataclasses import replace
            endings=set(v for v in values if v not in panel.categories.checkboxes)
            for value in values:
                if value in panel.categories.checkboxes:endings.update(panel.group_members(value))
            panel.restore(replace(panel.values(),extensions=', '.join(sorted(endings)),categories=tuple(v for v in values if v in panel.categories.checkboxes and not panel.group_members(v))))
        elif area=='nas_ordner':
            if any(v not in panel.shares.checkboxes and v not in panel.shares.folder_counts for v in values):raise ConfigurationError('Unbekannter NAS-Ordner in geladenen Treffern.')
            panel.shares.selected_shares={v for v in values if v in panel.shares.checkboxes}
            panel.shares.selected_folders={v for v in values if v in panel.shares.folder_counts}
            panel.shares.excluded_folders.clear();panel.shares.update_states();panel.notify()
        elif area=='verfuegbarkeit':panel.availability.set_values(values);panel.notify()
        else:
            panel.set_match_sources(tuple(key for key in values if key != 'all'))
            panel.notify()
        ending = step.get('endung_eingeben')
        if ending is not None:
            panel.extra.set_expanded(True)
            QTest.keyClicks(panel.extensions, ending)
        def ready():
            if panel.extension_timer.isActive() or w.filter_timer.isActive():return False
            if ending is not None:
                self.extra['eingegebene_endung'] = panel.extensions.text()
                self.extra['wirksame_endungen'] = w.proxy.filters.extensions
                if panel.extensions.text() != ending or w.proxy.filters.extensions != ending.casefold():
                    raise AssertionError('Die eingegebene Endung wurde aufgeteilt oder nicht übernommen.')
            from .testlauf_surface import result_filter_geometry
            self.extra.update(result_filter_geometry(panel),sichtbare_treffer=w.proxy.visible_hits,
                chips=[panel.chips.itemAt(i).widget().label.text() for i in range(panel.chips.count())],
                satz=panel.scope.text(),bild=self.surface_picture(panel,'trefferfilter'))
            if step.get('chips_leer') and self.extra['chips']:raise AssertionError('Trefferfilter enthält unerwartet aktive Chips.')
            return True
        self.wait_for(ready)

    def dialog_step(self,step):
        w=self.window;started=time.perf_counter();name=step['name']
        settings=w.prepare_settings('storage');self.surface_dialogs.add(settings);settings.show()
        from .ui.mapping_dialog import MappingDialog
        from .ui.network_shares_dialog import NetworkSharesDialog
        prefix=step.get('nas_ordner','')
        if name=='netzwerkfreigaben':dialog=NetworkSharesDialog(settings,prefix=prefix)
        elif name=='speicherort_bearbeiten':
            rows=[(row,kind) for kind,mappings in (('Lokal',settings.config.local_mappings),('SMB',settings.config.smb_mappings)) for row in mappings if not prefix or row.share_prefix==prefix]
            if not rows:settings.reject();raise ConfigurationError('Kein gespeicherter Speicherort zum Bearbeiten vorhanden.')
            row,kind=rows[0];dialog=MappingDialog(settings,row.share_prefix,row.windows_root,kind)
        else:dialog=MappingDialog(settings,prefix)
        self.surface_dialogs.add(dialog);dialog.show()
        def ready():
            kinds={'nas_tree','storage_windows','mapping_connections','mapping_sessions','windows_shares_fast','windows_shares','share_access'}
            if any(task.kind in kinds for task in w.jobs.values()):return False
            if getattr(dialog,'check_timer',None) and (dialog.check_timer.isActive() or dialog.identifier is not None):return False
            self.extra.update(dauer_ms=round((time.perf_counter()-started)*1000,2),
                baum=[dict(ordner=item.text(0),zustand=item.text(1)) for item in dialog.tree.items()],bild=self.surface_picture(dialog,name))
            line=getattr(dialog,'account_line',None)
            if line is not None:self.extra['konto']=line.link.text_value() if line.isVisibleTo(dialog) else ''
            if name=='netzwerkfreigaben':self.extra.update(laufwerke=[dialog.letter.itemText(i) for i in range(dialog.letter.count())],adresse=dialog.address.currentText())
            else:self.extra.update(formular=dict(nas_ordner=dialog.prefix.text(),windows_pfad=dialog.root.text(),zugriffsart=dialog.kind.currentData()))
            dialog.reject();settings.reject();w.finish_settings(settings,settings.result())
            self.surface_dialogs.discard(dialog);self.surface_dialogs.discard(settings);return True
        self.wait_for(ready,step.get('timeout_s',30))

    def drag_step(self,step):
        w=self.window;split={'liste_vorschau':w.right_splitter,'filter_liste':w.splitter,'vorschau_info':w.preview.splitter}[step['trennleiste']]
        handle=split.handle(1)
        if not handle.isVisible():raise ConfigurationError('Die angeforderte Trennleiste ist nicht sichtbar.')
        @testlauf_work()
        def image():return w.grab().toImage()
        origin=handle.mapToGlobal(handle.rect().center());before=image()
        affected=split.rect().translated(split.mapTo(w,QPoint()))
        horizontal=split.orientation()==Qt.Orientation.Horizontal
        @testlauf_work()
        def outside(image):
            result=image.copy();painter=QPainter(result);painter.fillRect(affected,Qt.GlobalColor.black);painter.end();return result
        baseline=outside(before);frames=[]
        QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
        try:
            for index in range(1,step['schritte']+1):
                delta=round(step['pixel']*index/step['schritte'])
                QTest.mouseMove(handle,handle.mapFromGlobal(origin+QPoint(delta if horizontal else 0,0 if horizontal else delta)))
                wait_ms(step.get('pause_ms',100))
                if index==step['schritte']//2:
                    frames.append(dict(bild=self.surface_picture(w,'ziehen','-mitte'),aussen_unveraendert=outside(image())==baseline))
        finally:QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
        def ready():
            self.extra.update(splitter_drag=[r for r in self.diagnostic_events[self.diagnostic_cursor:] if r['event']=='splitter_drag'],
                bilder=frames,bild=self.surface_picture(w,'ziehen','-danach'),aussen_unveraendert=outside(image())==baseline,
                gezogene_flaeche=rect_data(affected),groessen=split.sizes())
            return True
        self.wait_for(ready)

    def office_sequence(self,step):
        names=iter(step['namen']);state={};measurements=[]
        def advance():
            if state.get('selecting'):
                hit, _ = self.window.selected()
                if hit is None or hit.name != state['name']:
                    waiting = self.waiting
                    self.select_names([state['name']], {})
                    state['selection_ready'] = self.waiting[0]
                    self.waiting = waiting
                    state['stable_since'] = time.monotonic()
                    return False
                if not state['selection_ready']() or self.window.preview_timer.isActive() or time.monotonic() - state['stable_since'] < .2:
                    return False
                waiting = self.waiting
                self.load_preview(step)
                state['ready'] = self.waiting[0]
                self.waiting = waiting
                state.pop('selecting')
                return False
            if 'ready' in state:
                if not state['ready']():return False
                measurements.append(dict(name=state['name'],dauer_ms=round((time.monotonic()-state['started'])*1000,2),
                    office_convert=[r for r in self.diagnostic_events[state['cursor']:] if r['event']=='office_convert']))
                state.clear();state['due']=time.monotonic()+step.get('pause_ms',100)/1000
            if time.monotonic()<state.get('due',0):return False
            try:name=next(names)
            except StopIteration:self.extra['dateien']=measurements;return True
            waiting=self.waiting
            self.select_names([name],{})
            state['selection_ready'] = self.waiting[0]
            self.waiting = waiting
            state.update(name=name,started=time.monotonic(),cursor=len(self.diagnostic_events))
            state.update(selecting=True, stable_since=time.monotonic())
            return False
        self.wait_for(advance,step.get('timeout_s',120))


SUCHWOERTER_STEPS = {'suchwoerter_ersetzen': 'replace_step', 'suchwoerter_gemeint': 'meant_step',
                     'suchwoerter_menue': 'menu_step', 'meinten_sie': 'meant_notice_step',
                     'rechtschreibung_einrichtung': 'setup_hint_step', 'suchfilter_chips': 'chips_step',
                     'suchknopf_nachladen': 'paging_step', 'gemerkte_suche_text': 'remembered_text_step',
                     'begriffe_fenster': 'terms_window_step'}
SCHREIBWEISEN_STEPS = {'wiederholung_1600': 'repeat_step', 'schreibweisen_varianten': 'variants_step',
                       'schreibweisen': 'spellings_step', 'echt_schreibweisen': 'real_step'}
SCHREIBWEISEN_INHALT_STEPS = {'schreibweisen_inhalt_varianten': 'variants_step',
                              'schreibweisen_inhalt_annahme': 'accept_step', 'schreibweisen_inhalt': 'content_step',
                              'echt_schreibweisen_inhalt': 'real_step'}
LADEN_STEPS = {'laden': 'load_step', 'echt_laden': 'real_step'}
WIE_GETIPPT_STEPS = {'wie_getippt_angebot': 'offer_step', 'wie_getippt_schutz': 'protect_step',
                     'echt_wie_getippt': 'real_step', 'operator_rueckgaengig': 'operator_undo_step'}
