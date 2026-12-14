"""Strict, side-effect-free validation of extended acceptance steps."""
import re
from .errors import ConfigurationError
from .testlauf_44_o1 import KEYS as OPERATOR_KEYS
from .testlauf_44_o2 import KEYS as OPERATOR_HELP_KEYS
from .testlauf_44_o3 import KEYS as OPERATOR_TERM_KEYS
from .testlauf_44_v import KEYS as REWORK_44_KEYS

VIEWS = {'details':'compact', 'fundstellen':'snippets',
         'kacheln_mittel':'tiles_medium', 'kacheln_gross':'tiles_large', 'karte':'map'}
SORT_COLUMNS = {'name': 0, 'datum': 4, 'groesse': 3, 'typ': 1, 'relevanz': 5, 'keine': -1}
ACTIONS = {'oeffnen':'Öffnen', 'herunterladen':'Herunterladen',
           'im_ordner_zeigen':'Im Ordner zeigen', 'in_file_station':'In File Station zeigen',
           'in_drive':'In Synology Drive öffnen', 'im_browser_anzeigen':'Im Browser anzeigen',
           'vorschau_laden':'Vorschau laden', 'doppelklick':None}
SURFACES={'hauptfenster','trefferstatus','einstellungen','meine_suchen','suchbedingungen','fenster_pruefen','einrichtungshilfe','suchhilfe','trefferfilter','verfuegbarkeit','dateiinformationen','trennleiste','speicherorte','speicherort','netzwerkfreigaben','diagnose',
          'pdf_pruefung','speicherpruefungen','suchkopf','papierkorb','speicherprotokoll'}
EXTRA_KEYS = {
    'sprachpruefung': {'fenster'},
    'textvergleich': {'fenster'},
    'sprachneustart': {'sprache'},
    **OPERATOR_KEYS,
    **OPERATOR_HELP_KEYS,
    **OPERATOR_TERM_KEYS,
    **REWORK_44_KEYS,
    'einstellungen_hoehe': {'seite'},
    'trefferfilter_5000': set(),
    'treffer_nachladen_3000': {'suchleiste_neu_gemessen_hoechstens', 'trefferfilter_neu_aufgebaut_hoechstens',
                              'kein_haenger_python_ueber_ms', 'kein_haenger_qt_ueber_ms'},
    'openthesaurus_synonyme': set(),
    'rechtschreibkorrektur': set(),
    'suchfeld_tippen': set(),
    'start_eingabe': set(),
    'konten_bestand': set(),
    'konten_sitzungen': set(),
    'konten_bindungen': set(),
    'konten_oeffnungswege': set(),
    'konten_browserprofile': set(),
    'konten_wechsel': set(),
    'konten_suche': {'suchtext'},
    'konten_berichte': set(),
    'photos_zuordnung': {'dateipfad'},
    'photos_dateiinformationen': {'dateipfad'},
    'photos_suche': {'tag'},
    'photos_dateipaar': set(),
    'photos_parallel': set(),
    'photos_rechte': set(),
    'photos_miniatur': set(),
    'photos_diff': set(),
    'photos_alben': set(),
    'photos_verzeichnis': set(),
    'photos_bewertung': set(),
    'protokollwechsel_sperre': set(),
    'wikdict_neu_einlesen': set(),
    'begriffe_echt': set(),
    'nas_verbindung': set(),
    'konten_speicherorte': set(),
    'vorschauen_gefiltert': set(),
    'konten_start': set(),
    'konto_hinzufuegen': set(),
    'einrichtung_uebersicht': set(),
    'konten_ansicht': set(),
    'trefferfilter_seitenleiste': set(),
    'rechtschreibhinweis': set(),
    'rechtschreibung_einstellungen': set(),
    'nas_verwalten': set(),
    'karten_kacheln': set(),
    'karten_ansicht': set(),
    'karten_auskoppeln_beim_laden': set(),
    'karten_album': {'album'},
    # Teil R: Plan 0460 „Echter Weg“ (nur lesend, echte Daten des Anwenders).
    'echt_netzwerk': {'fenster'},
    'echt_suchwoerter': {'wort', 'aehnliche', 'weg', 'zeitregel'},
    'echt_karte': {'suche'},
    # Teil Q-a: Hänger einordnen, Plan 0500a.
    'haenger_art': {'fall', 'dauer_ms', 'art', 'halter_in_bericht', 'qt_ereignis', 'rahmen_enthaelt'},
    'echt_haenger': {'tippen', 'alle_seiten', 'sortieren', 'bericht_haenger_nach_art',
                    'kein_haenger_python_ueber_ms', 'kein_haenger_import',
                    'suchleiste_neu_gemessen_hoechstens', 'kein_haenger_qt_an'},
    'schliessen_unterprozess': {'fall', 'ansicht', 'schliessen_nach_kartenstart_ms',
                                'prozess_endet_hoechstens_ms', 'blockieren_s',
                                'prozess_endet_hoechstens_s', 'close_haenger_datei', 'stapel_enthaelt_funktion'},
    'sortieren_last': {'zeilen', 'spalten', 'hoechstens_ms'},
    'zeichnen': {'treffer', 'fenster', 'ansicht', 'bilder', 'median_hoechstens_ms',
                 'hoechstens_ms', 'scrollen', 'messhuelle_ausserhalb_testlauf'},
    'tls_kontext': {'anfragen', 'kontexte_hoechstens'},
    'netzlage': {'fall', 'messungen_ms', 'aufbauten_je_messung', 'anfragen_laufen', 'erwartet',
                 'schnittstellen_dauer_ms', 'kein_haenger_ueber_ms', 'aenderung_erkannt'},
    # Teil Q12: abgewählte Sprache (nur im Speicher) wird nicht geprüft.
    'rechtschreibung_sprachen': {'abgewaehlt', 'wort'},
    # Teil S10: Aufbau der Wortlisten und feste Fälle über den echten Weg (Plan 0470).
    'rechtschreibung_aufbau': {'warten_s'},
    # Teil S-b: Bedienung nach Entwurf 0452e und 0453b (Plan 0480, erzeugtes Wörterbuch).
    'suchwoerter_ersetzen': {'tippen', 'erwartet_feld', 'unklar', 'ersetzt', 'zurueck', 'cursor_bleibt',
                             'cursor_im_wort_unveraendert', 'fokus_weg_ersetzt', 'enter_sofort',
                             'enter_wartet_hoechstens_ms', 'nach_zurueck_wellig'},
    'suchwoerter_gemeint': {'tippen', 'wort', 'waehle', 'erwartet_feld', 'aehnliche_zu',
                            'haken_des_vorigen_fallen_weg', 'markierung', 'kein_erneutes_ersetzen'},
    'suchwoerter_menue': {'tippen', 'wort', 'nur_erste_bedeutung', 'weitere_oeffnet_fenster', 'plus_zaehlt',
                          'erstes_oeffnen_hoechstens_ms', 'median_hoechstens_ms'},
    'meinten_sie': {'suche', 'fall', 'kein_hinweis', 'knopf', 'knopf_hervorgehoben', 'bild_vor_klick',
                    'nach_wie_getippt', 'nach_gemerkt', 'waehle', 'zeile_wellig', 'meinten_sie'},
    # Teil S-c: „Wie getippt nehmen“ (Plan 0481, Entwurf 0452e H; echt_* mit Proben an die NAS).
    'wie_getippt_angebot': {'fall', 'ohne_proben', 'tippen', 'liefert', 'liefert_nicht', 'erwartet_text', 'proben', 'proben_size',
                            'eigene_query_id', 'start_nach_erster_seite', 'bild', 'kein_band', 'zeile_art',
                            'zeile_tooltip', 'feld_unveraendert', 'menue_satz', 'menue_notizen', 'menue_aktion',
                            'nicht_in_meinten_sie', 'erwartet_feld', 'markierung', 'eigenes_wort', 'neu_gesucht',
                            'angebot_danach', 'erneut_tippen', 'erneut_ersetzt', 'erneut_wellig', 'weg', 'angebot',
                            'mitsuchen_aus', 'ort', 'knopf', 'knopf_hervorgehoben', 'satz', 'waehle', 'probe_wirft',
                            'meldung', 'probe_dauer_ms', 'waehrenddessen_tippen', 'verworfen', 'trefferfilter_leer',
                            'nur_trefferfilter_meldung', 'danach', 'weitere_proben'},
    'wie_getippt_schutz': {'weg', 'tippen', 'neustart', 'ersetzt', 'wellig'},
    'echt_wie_getippt': {'wort', 'korrektur_gestellt', 'angebot', 'fehler_1600', 'hauptsuche_unveraendert',
                         'angebot_hoechstens_ms'},
    # Runde S-c3 (2): Strg+Z und Strg+Y nach den Befehlen im Menü des Suchfelds.
    'operator_rueckgaengig': {'text', 'wort', 'befehle', 'strg_z_ein_schritt', 'strg_y'},
    # Abnahme S-d (Plan 0490): Schreibweisen im Dateinamen.
    'wiederholung_1600': {'fall', 'serials_steigen', 'query_id_gleich', 'erfolg_nach_versuch'},
    'schreibweisen_varianten': {'wort', 'enthaelt', 'enthaelt_nicht', 'suche', 'woerter'},
    'schreibweisen': {'fall', 'tippen', 'normal', 'varianten', 'sortierung', 'abschnitt_erst', 'abschnitt_titel',
                      'abschnitt_zahl', 'zeile', 'trefferfilter', 'zaehlung', 'bild', 'anfragen_size',
                      'bedingung_feld', 'suchwort_der_variantensuche', 'eigene_query_id', 'start_nach_erster_seite',
                      'je_konto', 'schon_normal', 'varianten_dauer_ms', 'trefferfilter_waehrenddessen',
                      'fusszeile_waehrenddessen', 'auswahl_bleibt', 'hinweis', 'meinten_sie', 'leerzustand', 'haken',
                      'leer_titel_waehrenddessen', 'leer_text_waehrenddessen', 'meinten_sie_waehrenddessen', 'leer_text',
                      'angezeigt', 'haken_danach', 'angezeigt_danach', 'abschnitte', 'zurueck_relevanz',
                      'trefferfilter_abschnitt', 'abschnitt', 'einstellung', 'anfragen_varianten', 'zeile_ohne',
                      'suchbereich', 'waehrenddessen_tippen', 'verworfen', 'danach', 'weitere_variantensuchen',
                      'zaehlung_mit_feld_wirft', 'zaehlung_normal', 'variantensuche_wirft', 'meldung'},
    'echt_schreibweisen': {'tippen', 'datei', 'normal', 'hinweis', 'fehler_1600', 'hoechstens_ms_nach_erster_seite',
                           'bild', 'sortierung', 'zaehlung_mit_feld', 'hauptsuche_unveraendert',
                           'platz_wartezeit_seite_hoechstens_ms'},
    # Abnahme S-e (Plan 0520): Schreibweisen im Inhalt.
    'schreibweisen_inhalt_varianten': {'wort', 'enthaelt', 'enthaelt_nicht', 'grundformen', 'ohne_woerterbuch',
                                       'suche', 'woerter'},
    'schreibweisen_inhalt_annahme': {'wort', 'fundstelle', 'angenommen', 'art'},
    'schreibweisen_inhalt': {
        'fall', 'tippen', 'normal', 'inhalt', 'dateiname', 'sortierung', 'abschnitt_titel', 'abschnitt_zahl',
        'abschnitt_zahl_text', 'zeile', 'abschnitt_titel_trefferfilter', 'trefferfilter', 'zaehlung', 'bild',
        'anfragen_size', 'modus', 'eigene_query_id', 'start_nach_erster_seite', 'nach_schreibweisen_dateiname',
        'je_konto', 'anfragen_je_wort', 'in_zweiter_anfrage', 'zweite_anfrage_enthaelt', 'b_treffer',
        'anfragen_a_mindestens', 'zeichen_je_anfrage_hoechstens', 'schon_normal', 'schon_dateiname',
        'inhalt_treffer', 'inhalt_angenommen', 'fusszeile_mindestens', 'inhalt_dauer_ms',
        'trefferfilter_waehrenddessen', 'auswahl_bleibt', 'hinweis', 'meinten_sie', 'leerzustand',
        'leer_text_waehrenddessen', 'meinten_sie_waehrenddessen', 'unterzeilen', 'haken', 'angezeigt',
        'haken_danach', 'angezeigt_danach', 'waehlen', 'fundstelle_markiert', 'satz', 'abschnitte',
        'zurueck_relevanz', 'trefferfilter_abschnitt', 'abschnitt', 'einstellung', 'anfragen_inhalt', 'suchbereich',
        'waehrenddessen_tippen', 'verworfen', 'danach', 'weitere_anfragen_inhalt', 'nach_ms', 'neue_suche',
        'gesendet_nach_neuer_suche', 'indicate_mit_feld', 'ereignis', 'arten', 'ohne_suchwoerter', 'doc_id',
        'gesendet_als_zahl', 'inhalt_ohne_ausschnitt', 'fundstelle_liefert', 'angenommen', 'abrufe_hoechstens',
        'mit_orig_keyword', 'ohne_orig_keyword', 'inhaltsuche_wirft', 'meldung', 'kein_haenger_ueber_ms',
        'annahme_im_arbeiter'},
    'echt_schreibweisen_inhalt': {'tippen', 'dateien', 'normal', 'hinweis', 'fehler_1600',
                                  'hoechstens_ms_nach_erster_seite', 'bild', 'sortierung', 'hauptsuche_unveraendert',
                                  'platz_wartezeit_seite_hoechstens_ms', 'kein_haenger_ueber_ms', 'bericht_dauer'},
    # Runde S-b3 (3): Begriffsfenster aus „Weitere Begriffe und Bedeutungen …“ hält das Wort.
    'begriffe_fenster': {'wort', 'andere_bearbeitet', 'bleibt_gewaehlt'},
    'rechtschreibung_einrichtung': {'tippen'},
    'suchfilter_chips': {'filter', 'breite'},
    'suchknopf_nachladen': {'zaehltext_waehrend'},
    'gemerkte_suche_text': {'tippen'},
    'rechtschreibung_faelle': {'satz', 'mindestens', 'falsch_ersetzt', 'falsch_ersetzt_hoechstens',
                               'markiert_hoechstens', 'hauptsprache'},
    # Runde nach 0460g (Punkte 1 bis 3).
    'wortzeile_leer': set(),
    'verlauf_beim_tippen': set(),
    'wortmenue_vor_suche': set(),
    'netzwerk_neustart': set(),
    'speicherorte_anmeldungen': set(),
    'netzwerk_programmstart': set(),
    'suchknopf_laufende_suche': set(),  # Runde nach 0461b (1)
    'karten_start': set(),
    'karten_waehrend_suche': set(),
    'rechtschreibung_start': set(),
    'photos_seitenleiste': set(),
    'zuordnung_trennen': set(),
    'smb_besitzer': set(),
    'photos_konten': set(),
    'photos_zwei_suchen': set(),
    'k_abbruch_leer': set(),  # Auftrag 44 K (testlauf_44_k.py)
    'k_dritter_klick': set(),
    'k_hinweis_zuordnung': set(),
    'k_leerer_abschnitt': set(),
    'b_begriffe_gruppen': set(),  # Auftrag 44 B (testlauf_44_b.py)
    'b_begriffe_echt': {'wort', 'haenger_hoechstens_ms'},
    'universal_ausfall': set(),
    'smb_abweichungen': set(),
    'netzwerkfreigaben_konten': set(),
    'begriffe_unveraendert': set(),
    'diagnose_teilen': set(),
    'tippliste_korrektur': set(),
    'suchwoerter_begrenzt': set(),
    'karte_trefferfilter': set(),
    'suchknopf_breite': set(),
    'verbinden_ohne_kennwort': set(),
    'netzwerkfreigaben_werkzeug': set(),
    'speicherort_dialog': set(),
    'speicherorte_seite': set(),
    'speicherorte_kontowechsel': set(),
    'netzwerkfreigabe_konto': set(),
    'vorschlaege_alle_korrekturen': set(),
    'suchwoerter': set(),
    'photos_fehlerfaelle': set(),
    'bedeutungsgruppen': set(),
    'woerterbuch_programme': set(),
    'handbuch': set(),
    'ocr_reaktion': set(),
    'wortformen_ohne_woerterbuch': set(),
    'ocr_automatisch': set(),
    'ocr_zeichenzuordnung': set(),
    'libreoffice_thesauri': set(),
    'woerterbuch_vorschlaege': set(),
    'nacharbeit_36': {'fall'},
    'nacharbeit_37_38': {'fall'},
    'nacharbeit_41': {'fall'},
    'trefferfilter': {'abschnitt','werte','chips_leer','zuruecksetzen','endung_eingeben'},
    'suchhilfe': {'zustand'},
    'dialog': {'name','nas_ordner','timeout_s'},
    'trennleiste_ziehen': {'trennleiste','pixel','schritte','pause_ms'},
    'vorschau_layout': {'wert','reiter','informationen','breite'},
    'office_folge': {'namen','pause_ms','timeout_s'},
    'beenden': set(),
    'suche_abbrechen': {'timeout_s'},
    'abschnitt': {'quelle','zustand'},
    'sortieren': {'spalte','absteigend'},
    'protokoll_pruefen': {'ereignisse','hoechstens','zuruecksetzen','erstes_bild_ms','ab_ms'},
    'fenstergroesse': {'fenster','seite','breiten','hoehen','maximiert','timeout_s'},
    'oberflaeche': {'schreibrecht_pruefen','hoechstens_ms','ordnerklicks','schritt','bereich','seite','reiter','name','werte','entfernen','nas_ordner','timeout_s','zugriffsart','abbruch','vorschau','gekuerzt','vorbau_abwarten','menue_ansicht','ablageformular','markierungskopf','unlesbarer_text'},
    'markiere_mehrere': {'namen','quelle','treffer'}, 'kontextmenue': {'erwartet'},
    'aktion': {'name','taste','ausfuehren','timeout_s','treffer','erwarteter_weg'},
    'filterauswahl': {'suchtext','waehle'}, 'alle_filter': set(),
    'ansicht': {'wert'}, 'scrollen': {'richtung','seiten','warten_ms'},
    'pdf_suche': {'wort','weiter','zurueck','timeout_s'},
    'fundstelle': {
        'fall', 'pdf_text', 'datei', 'suchwort', 'gefunden_als', 'art', 'nas_ausschnitte', 'nas_ausschnitt_zeichen',
        'vorschau_suche_text', 'zaehler', 'zaehler_gleich', 'sprung_zur_stelle', 'quelle_vorher', 'quelle_nachher',
        'wechsel_nas_dokument', 'bereich_sichtbar_durchgehend', 'gefunden_als_text', 'zeilen_hoechstens',
        'kein_haenger_ueber_ms', 'hinweis', 'klicks', 'laden_verzoegert_ms', 'klicks_beim_laden',
        'eigener_begriff', 'kopf_text', 'einklappen', 'treffer_wechseln', 'eingeklappt_nach_wechsel',
        'zaehler_im_kopf', 'eingeklappt_nach_neustart', 'dateien', 'wechsel', 'sichtbarkeitswechsel_hoechstens',
        'bereich_sichtbar', 'rollbalken', 'stelle_im_ausschnitt_sichtbar',
        'bereich_ort', 'ueber_dateiinformationen', 'dateiinformationen_aus',
        'stelle_mittig_abweichung_zeilen_hoechstens', 'aktuelle_stelle_hervorgehoben',
    },
    'echt_fundstelle': {
        'suchwort', 'ordner_wie_plan', 'datei', 'zaehler_mindestens', 'quelle_nachher',
        'wechsel_nas_dokument_hoechstens', 'kein_haenger_ueber_ms',
    },
    'spalten': set(), 'fenster': set(), 'bildschirmfoto': {'name','vordergrund','fokussieren','timeout_s'},
    'ablage': {'vorgang','bestaetigt'},
}


def validate_extended(step):
    from .ui.filter_picker import field_names
    action = step['aktion']
    def require(ok, message):
        if not ok:
            raise ConfigurationError(message)
    def text(key, default=None, empty=False):
        value = step.get(key, default)
        require(isinstance(value,str) and (empty or bool(value.strip())) and len(value)<=4096,
                f'{key} benötigt einen gültigen Text.')
    if action in ('sprachpruefung', 'textvergleich', 'sprachneustart'):
        from .testlauf_44_43_a import PREFERENCES, WINDOWS

        if action == 'sprachneustart':
            require(step.get('sprache', 'en') in PREFERENCES, 'sprachneustart benötigt auto, en oder de.')
        else:
            require(step.get('fenster') in WINDOWS, f'{action} benötigt eines dieser Fenster: {", ".join(WINDOWS)}.')
        return
    if action in OPERATOR_KEYS:
        from .testlauf_44_o1 import validate as validate_operator_step
        validate_operator_step(step, require)
    if action in OPERATOR_HELP_KEYS:
        from .testlauf_44_o2 import validate as validate_operator_help_step
        validate_operator_help_step(step, require)
    if action in OPERATOR_TERM_KEYS:
        from .testlauf_44_o3 import validate as validate_operator_term_step
        validate_operator_term_step(step, require)
    if action in REWORK_44_KEYS:
        from .testlauf_44_v import validate as validate_rework_44_step
        validate_rework_44_step(step, require)
    if action == 'b_begriffe_echt' and 'haenger_hoechstens_ms' in step:
        require(type(step['haenger_hoechstens_ms']) is int and step['haenger_hoechstens_ms'] >= 1,
                'haenger_hoechstens_ms benötigt eine positive ganze Zahl (ms).')
    if action == 'treffer_nachladen_3000':
        for key in ('suchleiste_neu_gemessen_hoechstens', 'trefferfilter_neu_aufgebaut_hoechstens',
                    'kein_haenger_python_ueber_ms', 'kein_haenger_qt_ueber_ms'):
            if key in step:
                require(type(step[key]) is int and step[key] >= (1 if key.endswith('_ms') else 0),
                        f'{key} benötigt eine gültige ganze Zahl.')
    if action == 'zeichnen':
        rows, size, mode = (step.get(key) for key in ('treffer', 'fenster', 'ansicht'))
        require(type(rows) is int and 1 <= rows <= 30_000, 'zeichnen: treffer zwischen 1 und 30000.')
        require(isinstance(size, list) and len(size) == 2
                and all(type(value) is int and 1 <= value <= 4096 for value in size),
                'zeichnen: fenster benötigt Breite und Höhe bis 4096 Pixel.')
        require(mode in ('snippets', 'compact'), 'zeichnen: ansicht ist snippets oder compact.')
        if 'messhuelle_ausserhalb_testlauf' in step:
            require(type(step['messhuelle_ausserhalb_testlauf']) is bool,
                    'zeichnen: messhuelle_ausserhalb_testlauf ist wahr oder falsch.')
            require(not (step.keys() & {'bilder', 'median_hoechstens_ms', 'hoechstens_ms', 'scrollen'}),
                    'zeichnen: Zeichenzeiten und Messhülle in getrennten Schritten prüfen.')
        frames = step.get('bilder', 40)
        require(type(frames) is int and 1 <= frames <= 200, 'zeichnen: bilder zwischen 1 und 200.')
        require(type(step.get('scrollen', False)) is bool, 'zeichnen: scrollen ist wahr oder falsch.')
        for key in ('median_hoechstens_ms', 'hoechstens_ms'):
            if key in step:
                require(type(step[key]) in (int, float) and 0 < step[key] <= 10_000,
                        f'zeichnen: {key} benötigt eine positive Dauer.')
        return
    if action == 'sortieren_last':
        rows, columns, limit = (step.get(key) for key in ('zeilen', 'spalten', 'hoechstens_ms'))
        require(type(rows) is int and 2 <= rows <= 30_000, 'sortieren_last: zeilen zwischen 2 und 30000.')
        require(isinstance(columns, list) and 1 <= len(columns) <= 4
                and all(column in ('datum', 'name', 'groesse', 'relevanz') for column in columns),
                'sortieren_last: spalten enthält datum, name, groesse oder relevanz.')
        require(type(limit) is int and limit > 0, 'sortieren_last: hoechstens_ms muss positiv sein.')
    if action == 'tls_kontext':
        requests, limit = step.get('anfragen'), step.get('kontexte_hoechstens')
        require(type(requests) is int and 1 <= requests <= 1000, 'tls_kontext: anfragen zwischen 1 und 1000.')
        require(type(limit) is int and 1 <= limit <= requests, 'tls_kontext: ungültige Kontextgrenze.')
    if action == 'netzlage':
        case = step.get('fall')
        require(case in ('unter_last', 'ohne_last', 'ohne_last_bestaetigung', 'schnittstellen_langsam'),
                'netzlage: unbekannter Fall.')
        if case == 'schnittstellen_langsam':
            for key, maximum in (('schnittstellen_dauer_ms', 5000), ('kein_haenger_ueber_ms', 2000)):
                require(type(step.get(key)) is int and 0 < step[key] <= maximum,
                        f'netzlage: ungültiger Wert für {key}.')
            require(type(step.get('aenderung_erkannt')) is bool, 'netzlage: aenderung_erkannt ist wahr oder falsch.')
            require(not (step.keys() & {'messungen_ms', 'aufbauten_je_messung', 'anfragen_laufen', 'erwartet'}),
                    'netzlage: Verbindungswerte gelten nur für TCP-Messungen.')
        else:
            measurements, connections = step.get('messungen_ms'), step.get('aufbauten_je_messung')
            require(isinstance(measurements, list) and 1 <= len(measurements) <= 100
                    and all(type(value) in (int, float) and 0 <= value <= 2000 for value in measurements),
                    'netzlage: messungen_ms benötigt aufeinanderfolgende Latenzen.')
            require(type(connections) is int and 1 <= connections <= 100,
                    'netzlage: aufbauten_je_messung muss eine positive ganze Zahl sein.')
            require(step.get('anfragen_laufen') is (case == 'unter_last')
                    and step.get('erwartet') in ('heimnetz', 'extern'), 'netzlage: ungültiger Verbindungsfall.')
            require(not (step.keys() & {'schnittstellen_dauer_ms', 'kein_haenger_ueber_ms', 'aenderung_erkannt'}),
                    'netzlage: Schnittstellenwerte gelten nur bei schnittstellen_langsam.')
    if action in ('nacharbeit_36', 'nacharbeit_37_38', 'nacharbeit_41'):
        from .testlauf_nacharbeit import CASES, FILE_CASES, FOLLOWUP_CASES
        cases = {'nacharbeit_36': CASES, 'nacharbeit_37_38': FILE_CASES, 'nacharbeit_41': FOLLOWUP_CASES}[action]
        require(isinstance(step.get('fall'), str) and step['fall'] in cases, 'Unbekannter Nacharbeitsfall.')
    if action == 'einstellungen_hoehe':
        from .ui.settings_pages import PAGES
        page = step.get('seite')
        require(isinstance(page, str) and page in dict(PAGES), 'Unbekannte Einstellungsseite.')
    if action == 'echt_netzwerk':
        require(step.get('fenster') in ('netzwerkfreigaben', 'speicherort_hinzufuegen'),
                'echt_netzwerk benötigt fenster netzwerkfreigaben oder speicherort_hinzufuegen.')
    if action == 'echt_suchwoerter':
        text('wort')
        require(type(step.get('aehnliche')) is bool, 'echt_suchwoerter benötigt aehnliche (wahr/falsch).')
        require(step.get('weg') in ('suchknopf', 'tippliste_enter', 'enter_vor_anmeldung'),
                'echt_suchwoerter benötigt weg suchknopf, tippliste_enter oder enter_vor_anmeldung.')
        # Runde R-Abschluss: Zeitregel und Forderung „vorschlag“ abschaltbar (Plan 0460 bis Teil S).
        require(type(step.get('zeitregel', True)) is bool, 'echt_suchwoerter: zeitregel ist wahr oder falsch.')
    if action == 'echt_karte':
        text('suche')
    if action == 'haenger_art':
        case = step.get('fall')
        require(case in ('gil', 'qt', 'python') and step.get('art') == case,
                'haenger_art benötigt für fall und art denselben Wert gil, qt oder python.')
        duration = step.get('dauer_ms')
        require(type(duration) is int and 300 <= duration <= 2000, 'haenger_art: dauer_ms zwischen 300 und 2000.')
        for key, matching_case in (('halter_in_bericht', 'gil'), ('qt_ereignis', 'qt'),
                                   ('rahmen_enthaelt', 'python')):
            if key in step:
                require(case == matching_case, f'haenger_art: {key} gilt nur für {matching_case}.')
                if key == 'qt_ereignis':
                    require(type(step[key]) is bool, 'haenger_art: qt_ereignis ist wahr oder falsch.')
                else:
                    text(key)
    if action == 'echt_haenger':
        text('tippen')
        require(len(step['tippen']) <= 200, 'tippen ist zu lang.')
        for key in ('alle_seiten', 'bericht_haenger_nach_art'):
            require(type(step.get(key)) is bool, f'echt_haenger: {key} ist wahr oder falsch.')
        order = step.get('sortieren')
        require(isinstance(order, list) and all(name in ('datum', 'relevanz') for name in order),
                'echt_haenger: sortieren ist eine Liste mit datum und relevanz.')
        if 'kein_haenger_python_ueber_ms' in step:
            limit = step['kein_haenger_python_ueber_ms']
            require(type(limit) is int and limit > 0, 'echt_haenger: Hängergrenze muss positiv sein.')
        if 'kein_haenger_import' in step:
            require(type(step['kein_haenger_import']) is bool, 'echt_haenger: kein_haenger_import ist wahr oder falsch.')
        if 'suchleiste_neu_gemessen_hoechstens' in step:
            maximum = step['suchleiste_neu_gemessen_hoechstens']
            require(type(maximum) is int and maximum >= 0, 'echt_haenger: Zahl der Messungen muss mindestens 0 sein.')
        if 'kein_haenger_qt_an' in step:
            limits = step['kein_haenger_qt_an']
            require(isinstance(limits, dict) and set(limits) == {'update_load_controls'}
                    and type(limits['update_load_controls']) is int and limits['update_load_controls'] > 0,
                    'echt_haenger: Qt-Hängergrenze für update_load_controls muss positiv sein.')
    if action == 'schliessen_unterprozess':
        case = step.get('fall')
        require(case in ('karte_laedt', 'haupt_thread_blockiert'), 'schliessen_unterprozess: unbekannter Fall.')
        map_fields = {'ansicht', 'schliessen_nach_kartenstart_ms', 'prozess_endet_hoechstens_ms'}
        block_fields = {'blockieren_s', 'prozess_endet_hoechstens_s', 'stapel_enthaelt_funktion'}
        map_case = case == 'karte_laedt'
        fields = map_fields if map_case else block_fields
        require(set(step) == fields | {'aktion', 'fall', 'close_haenger_datei'}
                and step['close_haenger_datei'] is (not map_case),
                'schliessen_unterprozess: unzulässige oder fehlende Angaben für den Fall.')
        if map_case:
            delay, limit = step['schliessen_nach_kartenstart_ms'], step['prozess_endet_hoechstens_ms']
            require(step['ansicht'] == 'map' and type(delay) is int and 0 <= delay <= 10_000
                    and type(limit) is int and 0 < limit <= 15_000,
                    'schliessen_unterprozess: Kartenansicht und Wartezeiten in Millisekunden erforderlich.')
        else:
            duration, limit = step['blockieren_s'], step['prozess_endet_hoechstens_s']
            text('stapel_enthaelt_funktion')
            require(type(duration) is int and type(limit) is int and 0 < limit <= 30
                    and limit < duration <= 120 and step['stapel_enthaelt_funktion'].isidentifier(),
                    'schliessen_unterprozess: Blockierdauer, Prozessgrenze und Stapelfunktion prüfen.')
    if action in ('suchwoerter_ersetzen', 'suchwoerter_gemeint', 'suchwoerter_menue', 'rechtschreibung_einrichtung',
                  'gemerkte_suche_text'):
        text('tippen')
        require(len(step['tippen']) <= 200, 'tippen ist zu lang.')
    if action in ('suchwoerter_gemeint', 'suchwoerter_menue'):
        text('wort')
    if action == 'suchwoerter_gemeint':
        text('waehle')
        text('erwartet_feld')
    if action == 'suchwoerter_ersetzen':
        require(all(isinstance(value, str) and value in ('ruecktaste', 'strg_z') for value in step.get('zurueck', [])),
                'suchwoerter_ersetzen: zurueck aus ruecktaste und strg_z.')
        require(isinstance(step.get('unklar', []), list) and isinstance(step.get('ersetzt', []), list),
                'suchwoerter_ersetzen: unklar und ersetzt sind Listen.')
        require(not step.get('enter_sofort') or type(step.get('enter_wartet_hoechstens_ms', 400)) is int,
                'suchwoerter_ersetzen: enter_wartet_hoechstens_ms ist eine ganze Zahl.')
    if action == 'suchwoerter_menue':
        for key in ('erstes_oeffnen_hoechstens_ms', 'median_hoechstens_ms'):
            require(key not in step or (type(step[key]) is int and step[key] > 0), f'suchwoerter_menue: {key} > 0.')
    if action == 'meinten_sie':
        text('suche')
        require(step.get('fall') in ('mit_treffern', 'ohne_treffer', 'trefferfilter_vorrang'),
                'meinten_sie benötigt fall mit_treffern, ohne_treffer oder trefferfilter_vorrang.')
        require(type(step.get('kein_hinweis', True)) is bool, 'meinten_sie: kein_hinweis ist wahr oder falsch.')
        require('knopf' not in step or (isinstance(step['knopf'], str) and step['knopf'].strip()),
                'meinten_sie: knopf ist ein Text.')
    if action == 'meinten_sie':
        for key in ('knopf_hervorgehoben', 'bild_vor_klick', 'nach_wie_getippt', 'nach_gemerkt', 'zeile_wellig',
                    'meinten_sie'):
            require(type(step.get(key, True)) is bool, f'meinten_sie: {key} ist wahr oder falsch.')
        # Runde S-c3 (1): nach „wie getippt“ in dieser Suche oder dauerhaft gemerkt, nur ohne Treffer.
        require(not (step.get('nach_wie_getippt') and step.get('nach_gemerkt')),
                'meinten_sie: nach_wie_getippt oder nach_gemerkt, nicht beides.')
        require(not (step.get('nach_wie_getippt') or step.get('nach_gemerkt')) or step.get('fall') == 'ohne_treffer',
                'meinten_sie: nach_wie_getippt und nach_gemerkt nur im Fall ohne_treffer.')
        require('waehle' not in step or (step.get('nach_wie_getippt') and isinstance(step['waehle'], list)
                                         and len(step['waehle']) == 2
                                         and all(isinstance(item, str) and item.strip() for item in step['waehle'])),
                'meinten_sie: waehle ist [Wort, Wahl], nur mit nach_wie_getippt.')
        require('meinten_sie' not in step or step.get('nach_gemerkt'), 'meinten_sie: meinten_sie nur mit nach_gemerkt.')
    if action == 'operator_rueckgaengig':
        text('text')
        text('wort')
        require(len(step['text']) <= 200 and step['wort'] in step['text'].split(),
                'operator_rueckgaengig: wort ist ein Wort aus text.')
        require(isinstance(step.get('befehle'), list) and step['befehle']
                and all(item in OPERATOR_COMMANDS for item in step['befehle']),
                f'operator_rueckgaengig: befehle aus {", ".join(OPERATOR_COMMANDS)}.')
        for key in ('strg_z_ein_schritt', 'strg_y'):
            require(type(step.get(key, True)) is bool, f'operator_rueckgaengig: {key} ist wahr oder falsch.')
    if action in ('wie_getippt_angebot', 'wie_getippt_schutz', 'echt_wie_getippt'):
        validate_typed_offer(step, require, text)
    if action in ('wiederholung_1600', 'schreibweisen_varianten', 'schreibweisen', 'echt_schreibweisen'):
        validate_spellings(step, require, text)
    if action in ('schreibweisen_inhalt_varianten', 'schreibweisen_inhalt_annahme', 'schreibweisen_inhalt',
                  'echt_schreibweisen_inhalt'):
        from .testlauf_schreibweisen_inhalt import validate_step
        validate_step(step, require, text)
    if action in ('startbild', 'echt_start'):
        validate_start_screen(step, require)
    if action in ('laden', 'echt_laden'):
        validate_loading(step, require)
        return  # ``treffer`` ist hier eine Zahl, keine Trefferreferenz
    if action == 'begriffe_fenster':
        text('wort')
        require(isinstance(step.get('andere_bearbeitet', []), list)
                and all(isinstance(value, str) and value for value in step.get('andere_bearbeitet', [])),
                'begriffe_fenster: andere_bearbeitet ist eine Liste von Wörtern.')
        require(type(step.get('bleibt_gewaehlt', True)) is bool, 'begriffe_fenster: bleibt_gewaehlt ist wahr oder falsch.')
    if action == 'suchknopf_nachladen' and 'zaehltext_waehrend' in step:
        text('zaehltext_waehrend')
    if action == 'suchfilter_chips':
        require(type(step.get('breite')) is int and 600 <= step['breite'] <= 4000, 'suchfilter_chips: breite 600 bis 4000.')
        require(type(step.get('filter', 2)) is int and 1 <= step.get('filter', 2) <= 5, 'suchfilter_chips: filter 1 bis 5.')
    if action == 'rechtschreibung_aufbau' and 'warten_s' in step:
        require(type(step['warten_s']) in (int, float) and 0 < step['warten_s'] <= 3600,
                'rechtschreibung_aufbau: warten_s zwischen 1 und 3600.')
    if action == 'rechtschreibung_faelle':
        require(step.get('satz') in ('fest', 'dokumentwoerter', 'richtig'),
                'rechtschreibung_faelle benötigt satz fest, dokumentwoerter oder richtig.')
        for key in ('mindestens', 'falsch_ersetzt', 'falsch_ersetzt_hoechstens', 'markiert_hoechstens'):
            require(key not in step or (type(step[key]) is int and step[key] >= 0),
                    f'rechtschreibung_faelle: {key} ist eine ganze Zahl ab 0.')
        require('hauptsprache' not in step or (isinstance(step['hauptsprache'], str) and step['hauptsprache'].isalpha()
                                                and 2 <= len(step['hauptsprache']) <= 3),
                'rechtschreibung_faelle: hauptsprache ist ein Sprachkürzel.')
    if action == 'rechtschreibung_sprachen':
        code = step.get('abgewaehlt')
        require(isinstance(code, str) and code.isalpha() and 2 <= len(code) <= 3 and code.casefold() != 'de',
                'rechtschreibung_sprachen benötigt abgewaehlt als Sprachkürzel (nicht de).')
        if 'wort' in step:
            text('wort')
    if action == 'karten_album' and 'album' in step:
        text('album')
        require(len(step['album']) <= 512, 'album ist zu lang.')
    if action == 'konten_suche' and 'suchtext' in step:
        text('suchtext')
        require(len(step['suchtext']) <= 1024, 'suchtext ist zu lang.')
    if action in ('photos_zuordnung', 'photos_dateiinformationen') and 'dateipfad' in step:
        text('dateipfad')
        require(step['dateipfad'].startswith(('/photo/', '/home/Photos/')), 'dateipfad benötigt einen Photos-Pfad.')
    if action == 'photos_suche' and 'tag' in step:
        text('tag')
        require(len(step['tag']) <= 512, 'tag ist zu lang.')
    if action == 'pruefe':
        if 'fehlende_endung' in step:
            text('fehlende_endung')
        for key in ('vorschau_kopf', 'trefferfilter_leer', 'start_ohne_suchhilfe', 'vorschau_laden_sichtbar', 'vorschau_laden_oder_textanfang'):
            if key in step:
                require(type(step[key]) is bool, key + ' benötigt wahr oder falsch.')
    if action=='trefferfilter':
        for key in ('chips_leer','zuruecksetzen'):
            if key in step:require(type(step[key]) is bool,key+' benötigt wahr oder falsch.')
        require(step.get('abschnitt') in ('dateityp','nas_ordner','verfuegbarkeit','quelle'),'Unbekannter Trefferfilterabschnitt.')
        values=step.get('werte')
        require(isinstance(values,list) and len(values)<=1000 and all(isinstance(v,str) and v.strip() and len(v)<=4096 for v in values),'werte benötigt eine Textliste.')
        require(len(set(values))==len(values),'werte dürfen nicht doppelt angegeben werden.')
        if 'endung_eingeben' in step:
            require(step['abschnitt'] == 'dateityp' and not values
                    and isinstance(step['endung_eingeben'], str)
                    and re.fullmatch(r'[A-Za-z0-9_-]{1,32}', step['endung_eingeben']),
                    'endung_eingeben benötigt eine einzelne Endung und eine leere Werteliste.')
        if step['abschnitt']=='quelle':require(all(v in ('all','name','content','both','unknown') for v in values) and ('all' not in values or len(values) == 1), 'Ungültige Trefferquelle.')
        if step['abschnitt']=='verfuegbarkeit':
            from .storage_status import AVAILABILITY_KEYS
            require(all(v in AVAILABILITY_KEYS and v!='all' for v in values),'Ungültige Verfügbarkeit.')
    if action=='suchhilfe':require(step.get('zustand') in ('oeffnen','schliessen'),'Suchhilfe benötigt zustand oeffnen/schliessen.')
    if action=='dialog':
        require(step.get('name') in ('netzwerkfreigaben','speicherort_hinzufuegen','speicherort_bearbeiten'),'Unbekannter Dialog.')
        if 'nas_ordner' in step:
            text('nas_ordner');require(step['nas_ordner'].startswith('/') and '..' not in step['nas_ordner'].split('/'),'Ungültiger NAS-Ordner.')
    if action=='trennleiste_ziehen':
        require(step.get('trennleiste') in ('liste_vorschau','filter_liste','vorschau_info'),'Unbekannte Trennleiste.')
        require(type(step.get('pixel')) is int and -2000<=step['pixel']<=2000 and step['pixel']!=0,'pixel benötigt eine Verschiebung bis 2000.')
        require(type(step.get('schritte')) is int and 2<=step['schritte']<=100,'schritte muss zwischen 2 und 100 liegen.')
    if action in ('trennleiste_ziehen','office_folge'):
        value=step.get('pause_ms',100)
        require(type(value) is int and 0<=value<=10000,'pause_ms muss zwischen 0 und 10000 liegen.')
    if action=='vorschau_layout':
        require(step.get('wert') in ('rechts','unten'),'Unbekanntes Vorschau-Layout.')
        require(step.get('reiter') in (None,'dokument','informationen'),'Unbekannter Vorschau-Reiter.')
        if 'informationen' in step:require(step['informationen'] in ('beside','tabs','auto'),'Unbekannte Anordnung der Vorschauinformationen.')
        if 'breite' in step:require(type(step['breite']) is int and 320<=step['breite']<=2000,'Vorschaubreite muss zwischen 320 und 2000 liegen.')
    if action=='office_folge':
        names=step.get('namen')
        require(isinstance(names,list) and 1<=len(names)<=100 and all(isinstance(v,str) and v.strip() for v in names),'namen benötigt 1 bis 100 Dateinamen.')
    if action=='abschnitt':
        require(step.get('zustand') in ('ein','aus') and step.get('quelle') in ('universal','drive'),'Abschnitt benötigt quelle und zustand ein/aus.')
    if action == 'sortieren':
        column = step.get('spalte')
        require(isinstance(column, str) and column in SORT_COLUMNS and type(step.get('absteigend')) is bool,
                'sortieren benötigt eine Sortierspalte und absteigend als Wahrheitswert.')
    if action=='protokoll_pruefen':
        if 'ab_ms' in step:
            from math import isfinite
            minimum = step['ab_ms']
            require(type(minimum) in (int, float) and 0 <= minimum and (type(minimum) is int or isfinite(minimum)),
                    'ab_ms benötigt eine nichtnegative Dauer.')
        if 'erstes_bild_ms' in step:require(type(step['erstes_bild_ms']) in (int,float) and 0<step['erstes_bild_ms']<=60000,'erstes_bild_ms benötigt eine positive Grenze bis 60000 ms.')
        if 'zuruecksetzen' in step:require(type(step['zuruecksetzen']) is bool,'zuruecksetzen benötigt wahr oder falsch.')
        events=step.get('ereignisse')
        require(isinstance(events,list) and 1<=len(events)<=100 and all(isinstance(v,str) and re.fullmatch(r'[a-z][a-z0-9_]{0,79}',v) for v in events),'ereignisse benötigt gültige Ereignisnamen.')
        require(len(set(events))==len(events),'Ereignisse dürfen nicht doppelt angegeben werden.')
        require(type(step.get('hoechstens')) is int and step['hoechstens']>=0,'hoechstens benötigt eine nichtnegative ganze Zahl.')
    if action=='fenstergroesse':
        if 'maximiert' in step and type(step['maximiert']) is not bool:raise ConfigurationError('maximiert muss wahr oder falsch sein.')
        require(step.get('fenster') in {'hauptfenster','einstellungen','speicherort','netzwerkfreigaben','laufwerkszuordnung','pdf_pruefung','ocr_sprachen','ocr_ablage','abbyy','lizenzen','ocr_sprachmodelle','pdf_freigabe','oeffnen_rueckfrage','nas_pruefung','aehnliche_begriffe','uebertragungen'},'Unbekanntes Größen-Prüffenster.')
        if step['fenster']=='einstellungen':
            from .ui.settings_pages import PAGES
            require(step.get('seite') in {key for key,_ in PAGES},'Unbekannte Einstellungsseite.')
        elif 'seite' in step:require(False,'seite gilt nur für Einstellungen.')
        for key in ('breiten','hoehen'):
            values=step.get(key)
            require(isinstance(values,list) and 1<=len(values)<=12 and all(type(v) is int and 200<=v<=7680 for v in values),key+' benötigt 1 bis 12 Größen zwischen 200 und 7680.')
            require(len(set(values))==len(values),'Größen dürfen nicht doppelt angegeben werden.')
    if action=='oberflaeche':
        for key, area in (('vorschau', 'pdf_pruefung'), ('markierungskopf', 'pdf_pruefung'), ('unlesbarer_text', 'pdf_pruefung'), ('gekuerzt', 'suchkopf'), ('vorbau_abwarten', 'einstellungen'), ('menue_ansicht', 'hauptfenster')):
            if key in step:
                require(step.get('bereich') == area and type(step[key]) is bool,
                        f'{key} gilt nur für {area} und benötigt wahr oder falsch.')
        if 'ablageformular' in step:
            settings_placement = step.get('bereich') == 'fenster_pruefen' and step.get('name') == 'ocr_ablage'
            audit_placement = step.get('bereich') == 'pdf_pruefung' and step.get('vorschau', True)
            require(type(step['ablageformular']) is bool and (settings_placement or audit_placement),
                    'ablageformular gilt für ocr_ablage und pdf_pruefung mit Vorschau und benötigt wahr oder falsch.')
        if 'hoechstens_ms' in step:require(type(step['hoechstens_ms']) in (int,float) and 0<step['hoechstens_ms']<=60000,'hoechstens_ms benötigt eine positive Dauer bis 60000 ms.')
        if 'ordnerklicks' in step:require(step.get('bereich')=='speicherort' and type(step['ordnerklicks']) is int and 1<=step['ordnerklicks']<=10,'ordnerklicks gilt nur für Speicherort (1 bis 10).')
        require(step.get('bereich') in SURFACES,'Unbekannter Oberflächenbereich.')
        if step['bereich']=='einstellungen':
            from .ui.settings_pages import PAGES
            require(step.get('seite') in {key for key,_ in PAGES},'Unbekannte Einstellungsseite.')
        if 'seite' in step:require(step['bereich']=='einstellungen','seite gilt nur für Einstellungen.')
        if step['bereich']=='meine_suchen':require(step.get('reiter') in ('gespeichert','verlauf'),'Unbekannter Reiter in Meine Suchen.')
        if 'reiter' in step:require(step['bereich']=='meine_suchen','reiter gilt nur für Meine Suchen.')
        if step['bereich']=='fenster_pruefen':require(step.get('name') in {'einrichtungshilfe','ocr_sprachmodelle','ocr_sprachen','ocr_ablage','abbyy','pdf_pruefung','pdf_freigabe','oeffnen_rueckfrage','lizenzen','nas_pruefung','aehnliche_begriffe','uebertragungen','laufwerkszuordnung'},'Unbekanntes Prüffenster.')
        if 'name' in step:require(step['bereich']=='fenster_pruefen','name gilt nur für fenster_pruefen.')
        if step['bereich']=='einrichtungshilfe' or 'schritt' in step:
            require(step['bereich']=='einrichtungshilfe' and type(step.get('schritt')) is int and 1<=step['schritt']<=5,'Einrichtungshilfe benötigt schritt 1 bis 5.')
        if 'werte' in step:
            from .storage_status import AVAILABILITY_KEYS
            require(step['bereich']=='verfuegbarkeit' and isinstance(step['werte'],list) and all(isinstance(value,str) and value in AVAILABILITY_KEYS and value!='all' for value in step['werte']),'Ungültige Verfügbarkeitsauswahl.')
        if 'entfernen' in step:require(step['bereich']=='verfuegbarkeit' and type(step['entfernen']) is bool,'entfernen gilt nur für Verfügbarkeit.')
        if 'nas_ordner' in step:
            text('nas_ordner');require(step['bereich'] in ('speicherort','netzwerkfreigaben') and (step['nas_ordner'].startswith('/') or step['bereich']=='speicherort' and step['nas_ordner']=='verbunden') and '..' not in step['nas_ordner'].split('/'),'Ungültiger NAS-Ordner.')
        if 'zugriffsart' in step:
            require(step['bereich']=='speicherort' and step['zugriffsart']=='netzwerkfreigabe','zugriffsart gilt nur für Speicherort: netzwerkfreigabe.')
        if 'schreibrecht_pruefen' in step:
            require(step['bereich'] == 'netzwerkfreigaben' and type(step['schreibrecht_pruefen']) is bool
                    and not step.get('abbruch'), 'Schreibrecht kann im geöffneten Netzwerkfreigaben-Dialog geprüft werden.')
        if 'abbruch' in step:
            require(step['bereich'] in ('speicherort','netzwerkfreigaben') and type(step['abbruch']) is bool,'abbruch gilt nur für Speicherort und Netzwerkfreigaben.')
    if 'quelle' in step:
        require(step['quelle'] in ('universal','drive'), 'Unbekannte Trefferquelle.')
    if action == 'markiere_treffer' and 'ordner_enthaelt' in step:
        text('ordner_enthaelt')
    if action == 'markiere_mehrere' and 'treffer' not in step:
        values = step.get('namen')
        require(isinstance(values,list) and 1<=len(values)<=1000 and all(isinstance(v,str) and v.strip() for v in values),
                'namen benötigt 1 bis 1000 Dateinamen.')
        require(len(set(values))==len(values), 'Dateinamen dürfen nicht doppelt angegeben werden.')
    if 'treffer' in step:
        require(not (action=='markiere_mehrere' and 'namen' in step),'Entweder namen oder treffer angeben.')
        references=step['treffer'] if action=='markiere_mehrere' else [step['treffer']]
        require(isinstance(references,list) and 1<=len(references)<=1000,'Ungültige Trefferliste.')
        for reference in references:
            require(isinstance(reference,dict) and not set(reference)-{'name','quelle','ordner_enthaelt'},'Ungültige Trefferreferenz.')
            require(isinstance(reference.get('name'),str) and bool(reference['name'].strip()),'Treffername fehlt.')
            require(reference.get('quelle') in (None,'universal','drive'),'Unbekannte Trefferquelle.')
            require('ordner_enthaelt' not in reference or isinstance(reference['ordner_enthaelt'],str),'Ungültiger Ordnerteil.')
    if action=='bildschirmfoto':
        require(step.get('vordergrund') in (None,'browser','explorer','app'),'Unbekannter Vordergrund.')
        require(type(step.get('fokussieren',False)) is bool,'fokussieren benötigt wahr oder falsch.')
    if action == 'kontextmenue' and 'erwartet' in step:
        require(isinstance(step['erwartet'],list) and all(isinstance(v,str) for v in step['erwartet']),
                'erwartet benötigt eine geordnete Textliste (ohne Trenner).')
    if action == 'aktion':
        require(step.get('name') in ACTIONS, 'Unbekannte Trefferaktion.')
        require(not step.get('ausfuehren') or step['name'] in ('im_ordner_zeigen','in_file_station'),'Echte Ausführung ist nur für Explorer und File Station freigegeben.')
        if 'erwarteter_weg' in step:
            require(step['name'] in ('oeffnen','doppelklick') and step['erwarteter_weg'] in ('file_station','abbrechen'),'erwarteter_weg gilt für Öffnen: file_station/abbrechen.')
            require(not step.get('ausfuehren',False),'Die Handprüfungswege bleiben aufgezeichnet.')
        require(step.get('taste') in (None,'umschalt','strg'), 'Unbekannte Taste.')
        require('taste' not in step or step['name']=='doppelklick', 'taste gilt nur für doppelklick.')
    for key in ('ausfuehren','bestaetigt'):
        if key in step:
            require(type(step[key]) is bool, f'{key} benötigt wahr oder falsch.')
    if action == 'filterauswahl':
        text('suchtext','',empty=True)
        if 'waehle' in step:
            names = field_names()
            require(step['waehle'] in names or step['waehle'] in names.values(), 'Unbekanntes Filterfeld.')
    if action == 'ansicht':
        require(step.get('wert') in VIEWS, 'Unbekannte Ansicht.')
    if action == 'scrollen':
        require(step.get('richtung') in ('runter','hoch'), 'Scrollrichtung fehlt.')
        require(type(step.get('seiten')) is int and 1<=step['seiten']<=50, 'seiten muss zwischen 1 und 50 liegen.')
        value=step.get('warten_ms',200)
        require(type(value) is int and 0<=value<=10000, 'warten_ms muss zwischen 0 und 10000 liegen.')
    if action in ('fundstelle', 'echt_fundstelle'):
        validate_fundstelle(step, require, text)
    if action == 'pdf_suche':
        text('wort')
        for key in ('weiter','zurueck'):
            value=step.get(key,0)
            require(type(value) is int and 0<=value<=1000, f'{key} muss zwischen 0 und 1000 liegen.')
    if action == 'ablage':
        require(step.get('vorgang') in ('liste','leeren'), 'Unbekannte Zwischenspeicheraktion.')
        require(step['vorgang']!='leeren' or step.get('bestaetigt') is True, 'Zwischenspeicher leeren benötigt bestaetigt: true.')
    if action == 'einstellung' and step.get('schluessel') in ('hide_recycle','preview_visible','expand_default','remember_related_choices','sections'):
        require(type(step.get('wert')) is bool, 'Diese Anzeigeeinstellung benötigt wahr oder falsch.')
    if action == 'pruefe':
        if 'sortierte_abschnitte' in step:
            require(type(step['sortierte_abschnitte']) is bool, 'sortierte_abschnitte benötigt wahr oder falsch.')
        if 'nachgeladene_seiten_mindestens' in step:
            minimum = step['nachgeladene_seiten_mindestens']
            require(type(minimum) is int and minimum > 0, 'nachgeladene_seiten_mindestens benötigt eine positive Anzahl.')
        if 'anwendungsfilter' in step:require(type(step['anwendungsfilter']) is int and step['anwendungsfilter']>=0,'anwendungsfilter benötigt eine nichtnegative Anzahl.')
        for key in ('oeffnen_ueber_enthaelt','groesse_text'):
            if key in step: text(key,empty=True)
        if 'nas_aufruf_anzahl' in step:
            value=step['nas_aufruf_anzahl']
            require(isinstance(value,dict) and set(value)=={'api','methode','vergleich','wert'}, 'Ungültige Aufrufprüfung.')
            require(all(isinstance(value[k],str) and value[k] for k in ('api','methode')), 'API und Methode fehlen.')
            require(value['vergleich'] in ('gleich','hoechstens','mindestens') and type(value['wert']) is int and value['wert']>=0,
                    'Ungültiger Aufrufvergleich.')


OPERATOR_COMMANDS = ('Ausschließen (NOT)', 'Alternative hinzufügen (OR)', 'Als Phrase', 'Wortanfang (*)')
TYPED_CASES = ('angebot', 'klick', 'beide_liefern', 'getippt_leer', 'ohne_treffer', 'selbst_gewaehlt', 'probe_fehler',
               'text_geaendert', 'trefferfilter_vorrang', 'kein_neues_proben')
TYPED_PROTECTION = ('auswahl_merken', 'nicht_als_fehler', 'angebot', 'nur_wie_getippt')
TYPED_AFTER = ('blaettern', 'sortieren', 'trefferfilter')
TYPED_FLAGS = ('eigene_query_id', 'start_nach_erster_seite', 'bild', 'kein_band', 'feld_unveraendert',
               'nicht_in_meinten_sie', 'markierung', 'neu_gesucht', 'angebot_danach', 'erneut_ersetzt', 'erneut_wellig',
               'angebot', 'mitsuchen_aus', 'knopf_hervorgehoben', 'meldung', 'verworfen', 'trefferfilter_leer',
               'nur_trefferfilter_meldung', 'neustart', 'ersetzt', 'wellig', 'fehler_1600', 'hauptsuche_unveraendert',
               'ohne_proben')


def validate_typed_offer(step, require, text):
    """Teil S-c: Schritte ``wie_getippt_angebot``, ``wie_getippt_schutz`` und ``echt_wie_getippt`` (Plan 0481)."""
    action = step['aktion']

    def words(key):
        value = step.get(key, [])
        require(isinstance(value, list) and len(value) <= 10 and all(isinstance(item, str) and item.strip()
                                                                      and len(item) <= 100 for item in value),
                f'{action}: {key} ist eine Liste von Wörtern.')

    for key in TYPED_FLAGS:
        require(key not in step or type(step[key]) is bool, f'{action}: {key} ist wahr oder falsch.')
    for key in ('proben', 'proben_size', 'probe_dauer_ms', 'weitere_proben', 'angebot_hoechstens_ms'):
        require(key not in step or (type(step[key]) is int and 0 <= step[key] <= 60000), f'{action}: {key} ist eine ganze Zahl ab 0.')
    for key in ('erwartet_text', 'zeile_tooltip', 'menue_satz', 'menue_aktion', 'erwartet_feld', 'eigenes_wort',
                'erneut_tippen', 'knopf', 'satz', 'probe_wirft', 'waehrenddessen_tippen', 'zeile_art', 'ort'):
        if key in step:
            text(key)
    if action == 'wie_getippt_angebot':
        require(step.get('fall') in TYPED_CASES, f'wie_getippt_angebot benötigt fall aus {", ".join(TYPED_CASES)}.')
        text('tippen')
        require(len(step['tippen']) <= 200, 'tippen ist zu lang.')
        words('liefert')
        words('liefert_nicht')
        require('waehle' not in step or (isinstance(step['waehle'], list) and len(step['waehle']) == 2
                                         and all(isinstance(item, str) and item for item in step['waehle'])),
                'wie_getippt_angebot: waehle ist [Wort, Wahl].')
        require('weg' not in step or step['weg'] in ('menue', 'leerer_bereich'),
                'wie_getippt_angebot: weg ist menue oder leerer_bereich.')
        require('ort' not in step or step['ort'] == 'leerer_bereich', 'wie_getippt_angebot: ort ist leerer_bereich.')
        require('zeile_art' not in step or step['zeile_art'] in ('typo', 'choice'), 'wie_getippt_angebot: zeile_art ist typo.')
        notes = step.get('menue_notizen', {})
        require(isinstance(notes, dict) and all(isinstance(key, str) and isinstance(value, str) for key, value in notes.items()),
                'wie_getippt_angebot: menue_notizen ist {Wort: Notiz}.')
        require(all(isinstance(item, str) and item in TYPED_AFTER for item in step.get('danach', [])),
                f'wie_getippt_angebot: danach aus {", ".join(TYPED_AFTER)}.')
        # Runde S-c2: Vergleich ohne Proben nur im Ablauf mit Nachladen (Fall kein_neues_proben).
        require(not step.get('ohne_proben') or step['fall'] == 'kein_neues_proben',
                'wie_getippt_angebot: ohne_proben nur im Fall kein_neues_proben.')
    elif action == 'wie_getippt_schutz':
        require(step.get('weg') in TYPED_PROTECTION, f'wie_getippt_schutz benötigt weg aus {", ".join(TYPED_PROTECTION)}.')
        text('tippen')
        require(type(step.get('ersetzt')) is bool, 'wie_getippt_schutz benötigt ersetzt (wahr/falsch).')
    else:
        text('wort')
        text('korrektur_gestellt')
        require(type(step.get('angebot')) is bool, 'echt_wie_getippt benötigt angebot (wahr/falsch).')


def validate_spellings(step, require, text):
    """Abnahme S-d: Schritte ``wiederholung_1600``, ``schreibweisen_varianten``, ``schreibweisen`` und
    ``echt_schreibweisen`` (Plan 0490)."""
    from .testlauf_schreibweisen import AFTER_ACTIONS, REPEAT_CASES, SORTINGS, SPELLING_CASES

    action = step['aktion']

    def flag(key):
        require(key not in step or type(step[key]) is bool, f'{action}: {key} ist wahr oder falsch.')

    def number(key, maximum=100000):
        require(key not in step or (type(step[key]) is int and 0 <= step[key] <= maximum),
                f'{action}: {key} ist eine ganze Zahl von 0 bis {maximum}.')

    def words(key):
        value = step.get(key, [])
        require(isinstance(value, list) and len(value) <= 20 and all(isinstance(item, str) and item.strip()
                                                                      and len(item) <= 100 for item in value),
                f'{action}: {key} ist eine Liste von Wörtern.')

    def counts(key):
        value = step.get(key, {})
        require(isinstance(value, dict) and len(value) <= 20 and all(
            isinstance(name, str) and name.strip() and type(amount) is int and 0 <= amount <= 1000
            for name, amount in value.items()), f'{action}: {key} ist {{Wort: Zahl}}.')

    if action == 'wiederholung_1600':
        require(step.get('fall') in REPEAT_CASES, f'wiederholung_1600 benötigt fall aus {", ".join(REPEAT_CASES)}.')
        for key in ('serials_steigen', 'query_id_gleich'):
            flag(key)
        number('erfolg_nach_versuch', 3)
        require('erfolg_nach_versuch' not in step or step['erfolg_nach_versuch'] >= 1,
                'wiederholung_1600: erfolg_nach_versuch ab 1.')
        return
    if action == 'schreibweisen_varianten':
        require(('wort' in step) != ('suche' in step), 'schreibweisen_varianten benötigt wort oder suche.')
        if 'wort' in step:
            text('wort')
            words('enthaelt')
            words('enthaelt_nicht')
        else:
            text('suche')
            require(len(step['suche']) <= 200, 'schreibweisen_varianten: suche ist zu lang.')
            words('woerter')
        return
    text('tippen')
    require(len(step['tippen']) <= 200, f'{action}: tippen ist zu lang.')
    if 'sortierung' in step:
        require(step['sortierung'] in SORTINGS, f'{action}: sortierung aus {", ".join(SORTINGS)}.')
    for key in ('normal', 'abschnitt_zahl', 'zaehlung', 'anfragen_size', 'schon_normal', 'angezeigt', 'angezeigt_danach',
                'anfragen_varianten', 'weitere_variantensuchen', 'zaehlung_normal', 'hoechstens_ms_nach_erster_seite',
                'platz_wartezeit_seite_hoechstens_ms', 'varianten_dauer_ms'):
        number(key)
    for key in ('abschnitt_erst', 'bild', 'eigene_query_id', 'start_nach_erster_seite', 'je_konto', 'auswahl_bleibt',
                'meinten_sie', 'leerzustand', 'abschnitte', 'zurueck_relevanz', 'trefferfilter_abschnitt', 'abschnitt',
                'einstellung', 'zeile_ohne', 'verworfen', 'meldung', 'fehler_1600', 'zaehlung_mit_feld',
                'hauptsuche_unveraendert', 'meinten_sie_waehrenddessen'):
        flag(key)
    for key in ('abschnitt_titel', 'zeile', 'bedingung_feld', 'trefferfilter_waehrenddessen', 'fusszeile_waehrenddessen',
                'waehrenddessen_tippen', 'zaehlung_mit_feld_wirft', 'variantensuche_wirft', 'datei',
                'leer_titel_waehrenddessen', 'leer_text_waehrenddessen'):
        if key in step:
            text(key)
    if 'leer_text' in step:
        text('leer_text', empty=True)
    if action == 'echt_schreibweisen':
        require(type(step.get('hinweis', True)) is bool, 'echt_schreibweisen: hinweis ist wahr oder falsch.')
        return
    require(step.get('fall') in SPELLING_CASES, f'schreibweisen benötigt fall aus {", ".join(SPELLING_CASES)}.')
    counts('varianten')
    counts('trefferfilter')
    words('haken')
    words('haken_danach')
    require(isinstance(step.get('suchwort_der_variantensuche', ''), str),
            'schreibweisen: suchwort_der_variantensuche ist Text (auch leer).')
    require('hinweis' not in step or isinstance(step['hinweis'], str), 'schreibweisen: hinweis ist ein Satz.')
    require('suchbereich' not in step or step['suchbereich'] == 'inhalt', 'schreibweisen: suchbereich ist inhalt.')
    require(isinstance(step.get('danach', []), list) and all(item in AFTER_ACTIONS for item in step.get('danach', [])),
            f'schreibweisen: danach aus {", ".join(AFTER_ACTIONS)}.')


# Teil Q-c: Startbild und Startmessung, Plan 0500c.
START_SCREEN_CASES = ('ablauf', 'hauptprozess_endet', 'haenger', 'dialog_vorher', 'update_lang')
EXTRA_KEYS.update({
    'startbild': {'fall', 'schritte', 'schliesst_bei_fertig_ms', 'bild', 'schliesst_nach_ms', 'stillstand_s',
                  'zustand', 'geschlossen_vor_dialog',
                  # Runde Q-c1 (3): Fall update_lang.
                  'update_dauer_s', 'keine_rueckmeldung', 'schritte_beginnen_mit'},
    'echt_start': {'wiederholungen', 'mehrkosten_startbild_hoechstens_ms', 'app_ready'},
})


def validate_start_screen(step, require):
    """Teil Q-c: ``startbild`` (Fälle aus ``START_SCREEN_CASES``) und ``echt_start``."""
    action = step['aktion']

    def number(key, low, high):
        require(key not in step or (type(step[key]) is int and low <= step[key] <= high),
                f'{action}: {key} ist eine ganze Zahl von {low} bis {high}.')

    if action == 'echt_start':
        number('wiederholungen', 1, 10)
        number('mehrkosten_startbild_hoechstens_ms', 0, 10000)
        require(type(step.get('app_ready', True)) is bool, 'echt_start: app_ready ist wahr oder falsch.')
        return
    case = step.get('fall')
    require(case in START_SCREEN_CASES, f'startbild benötigt fall aus {", ".join(START_SCREEN_CASES)}.')
    allowed = {'ablauf': {'schritte', 'schliesst_bei_fertig_ms', 'bild'},
               'hauptprozess_endet': {'schliesst_nach_ms'},
               'haenger': {'stillstand_s', 'zustand', 'bild'},
               'dialog_vorher': {'geschlossen_vor_dialog'},
               'update_lang': {'update_dauer_s', 'keine_rueckmeldung', 'schritte_beginnen_mit'}}[case]
    require(not set(step) - allowed - {'aktion', 'fall'}, f'startbild: unzulässige Parameter für fall {case}.')
    if 'schritte' in step:
        value = step['schritte']
        require(isinstance(value, list) and 1 <= len(value) <= 4
                and all(isinstance(item, str) and item.strip() and len(item) <= 100 for item in value),
                'startbild: schritte ist eine Liste von Schritttexten.')
    number('schliesst_bei_fertig_ms', 50, 10000)
    number('schliesst_nach_ms', 200, 10000)
    number('stillstand_s', 16, 60)
    require('zustand' not in step or step['zustand'] == 'keine_rueckmeldung',
            'startbild: zustand ist keine_rueckmeldung.')
    if 'schritte_beginnen_mit' in step:
        value = step['schritte_beginnen_mit']
        require(isinstance(value, list) and 1 <= len(value) <= 4
                and all(isinstance(item, str) and item.strip() and len(item) <= 100 for item in value),
                'startbild: schritte_beginnen_mit ist eine Liste von Schritttexten.')
    number('update_dauer_s', 16, 120)
    for key in ('bild', 'geschlossen_vor_dialog', 'keine_rueckmeldung'):
        require(key not in step or type(step[key]) is bool, f'startbild: {key} ist wahr oder falsch.')


# Abnahme L „Laden und Speicher“ (Plan 0530, Entwurf laden-speicher-0530).
LOAD_CASE_KEYS = {
    'ladeschritt_einstellung': {'zeilen_leistung', 'nicht_mehr', 'ladeschritt_standard', 'bild'},
    'ladeschritt': {'ladeschritt', 'treffer', 'geladen', 'seiten', 'fusszeile', 'knoepfe', 'bild', 'klick',
                    'gleiche_query_id', 'begriffe', 'begriff_angefangen', 'geladen_danach', 'konten',
                    'drive_treffer', 'drive_geladen'},
    'abbrechen': {'ladeschritt', 'treffer', 'abbrechen_nach', 'fusszeile', 'knoepfe', 'fehler_vorubergehend'},
    'kein_scrollen': {'ladeschritt', 'treffer', 'ans_ende_scrollen', 'geladen'},
    'sortieren_teilweise': {'ladeschritt', 'treffer', 'sortierung', 'hinweis', 'geladen', 'bild'},
    'speicher_einstellung': {'arbeitsspeicher_mb', 'standard_mb', 'anzeige', 'eingabe_mb', 'anzeige_danach'},
    'speicher_grenze': {'speicher_mb', 'ladeschritt', 'treffer', 'ausschnitte_je_treffer', 'geladen_hoechstens',
                        'fusszeile', 'knoepfe', 'drive_treffer', 'drive_geladen_hoechstens'},
    'ende_nas': {'ladeschritt', 'treffer', 'seite_scheitert_ab', 'fehler', 'wiederholungen', 'fusszeile', 'knoepfe',
                 'bild', 'drive_treffer', 'drive_scheitert_ab', 'drive_fusszeile', 'drive_wiederholungen'},
    'migration': {'alt', 'neu', 'nicht_uebernommen'},
    'abbruch_verbindung': {'anfrage_dauer_ms', 'abbrechen_nach_ms', 'zurueck_hoechstens_ms', 'ergebnis',
                           'platz_frei', 'schliessen', 'beendet_hoechstens_ms', 'hart_beendet'},
    'fusszeile_schmal': {'fensterbreite', 'ladeschritt', 'treffer', 'knoepfe_sichtbar', 'ueberlappung', 'bild'},
    'speicher_messung': {'treffer', 'ausschnitte_je_treffer', 'abweichung_hoechstens_faktor', 'bericht'},
}
EXTRA_KEYS.update({
    'laden': {'fall'} | set().union(*LOAD_CASE_KEYS.values()),
    'echt_laden': {'tippen', 'ladeschritt', 'erwartet_geladen', 'klicks', 'sortierung_danach', 'bild', 'ohne_halt'},
})
LOAD_NUMBERS = {'ladeschritt': (0, 1_000_000), 'treffer': (0, 200_000), 'geladen': (0, 200_000),
                'geladen_danach': (0, 200_000), 'drive_treffer': (0, 200_000), 'drive_geladen': (0, 200_000),
                'abbrechen_nach': (1, 200_000), 'arbeitsspeicher_mb': (1, 16 * 1024 * 1024),
                'standard_mb': (1, 16 * 1024 * 1024), 'eingabe_mb': (1, 1024 * 1024),
                'speicher_mb': (1, 1024 * 1024), 'ausschnitte_je_treffer': (0, 20),
                'geladen_hoechstens': (0, 200_000), 'drive_geladen_hoechstens': (0, 200_000),
                'seite_scheitert_ab': (1, 200_000), 'wiederholungen': (0, 10), 'drive_scheitert_ab': (1, 200_000),
                'drive_wiederholungen': (0, 10), 'anfrage_dauer_ms': (100, 120_000),
                'abbrechen_nach_ms': (0, 60_000), 'zurueck_hoechstens_ms': (1, 60_000),
                'beendet_hoechstens_ms': (1, 60_000), 'fensterbreite': (400, 4096), 'erwartet_geladen': (0, 200_000),
                'abweichung_hoechstens_faktor': (1, 100)}
LOAD_FLAGS = ('bild', 'gleiche_query_id', 'begriff_angefangen', 'ans_ende_scrollen', 'platz_frei', 'schliessen',
              'hart_beendet', 'knoepfe_sichtbar', 'ueberlappung', 'bericht', 'ohne_halt')
LOAD_BUTTONS = ('Nächste ', 'Alle laden', 'Erneut versuchen')


def validate_loading(step, require):
    """Abnahme L: ``laden`` (Fälle aus ``LOAD_CASE_KEYS``) und ``echt_laden``."""
    from .testlauf_laden import SORTINGS

    action = step['aktion']
    for key, (low, high) in LOAD_NUMBERS.items():
        if key in step:
            require(type(step[key]) is int and low <= step[key] <= high,
                    f'{action}: {key} ist eine ganze Zahl von {low} bis {high}.')
    for key in LOAD_FLAGS:
        require(key not in step or type(step[key]) is bool, f'{action}: {key} ist wahr oder falsch.')

    def button(value):
        return isinstance(value, str) and any(value == name or value.startswith(name) and name.endswith(' ')
                                              for name in LOAD_BUTTONS)

    def texts(key, check=lambda value: isinstance(value, str) and 0 < len(value) <= 200, most=10):
        require(key not in step or (isinstance(step[key], list) and len(step[key]) <= most
                                    and all(check(value) for value in step[key])), f'{action}: {key} ist eine Liste.')

    def counts(key):
        value = step.get(key, {})
        require(isinstance(value, dict) and len(value) <= 4 and all(
            isinstance(name, str) and 0 < len(name) <= 40 and type(count) is int and 0 <= count <= 200_000
            for name, count in value.items()), f'{action}: {key} nennt Namen und Trefferzahlen.')

    for key in ('fusszeile', 'anzeige', 'anzeige_danach', 'drive_fusszeile', 'fehler', 'fehler_vorubergehend',
                'ergebnis'):
        require(key not in step or isinstance(step[key], str) and 0 < len(step[key]) <= 200,
                f'{action}: {key} ist ein Text.')
    texts('knoepfe', button)
    texts('klicks', button)
    require('klick' not in step or button(step['klick']), f'{action}: klick nennt einen Knopf der Fußzeile.')
    if action == 'echt_laden':
        require(isinstance(step.get('tippen'), str) and 0 < len(step['tippen'].strip()) <= 200,
                'echt_laden benötigt tippen.')
        require('ladeschritt' in step, 'echt_laden benötigt ladeschritt.')
        require(step.get('sortierung_danach', 'datum') in SORTINGS, 'echt_laden: sortierung_danach unbekannt.')
        return
    case = step.get('fall')
    require(case in LOAD_CASE_KEYS, f'laden benötigt fall aus {", ".join(LOAD_CASE_KEYS)}.')
    require(not set(step) - LOAD_CASE_KEYS[case] - {'aktion', 'fall'}, f'laden: unzulässige Parameter für fall {case}.')
    texts('zeilen_leistung')
    texts('nicht_mehr')
    texts('seiten', lambda value: type(value) is int and 1 <= value <= 100, most=2000)
    texts('nicht_uebernommen')
    counts('begriffe')
    counts('konten')
    require(step.get('sortierung', 'datum') in SORTINGS, 'laden: sortierung unbekannt.')
    require('hinweis' not in step or step['hinweis'] is None or isinstance(step['hinweis'], str),
            'laden: hinweis ist ein Text oder null.')
    for key in ('alt', 'neu'):
        require(key not in step or isinstance(step[key], dict), f'laden: {key} ist ein Objekt.')
    required = {'ladeschritt': ('ladeschritt',), 'abbrechen': ('treffer',), 'sortieren_teilweise': ('sortierung',),
                'speicher_einstellung': ('arbeitsspeicher_mb', 'standard_mb'), 'speicher_grenze': ('speicher_mb',),
                'migration': ('alt', 'neu'), 'abbruch_verbindung': ('anfrage_dauer_ms',),
                'fusszeile_schmal': ('fensterbreite',), 'speicher_messung': ('treffer',)}.get(case, ())
    require(all(key in step for key in required), f'laden: fall {case} benötigt {", ".join(required)}.')
    require(case != 'abbrechen' or ('abbrechen_nach' in step) != ('fehler_vorubergehend' in step),
            'laden: abbrechen nennt abbrechen_nach oder fehler_vorubergehend.')
    require(case != 'ende_nas' or ('seite_scheitert_ab' in step) != ('drive_scheitert_ab' in step),
            'laden: ende_nas nennt seite_scheitert_ab oder drive_scheitert_ab.')
    require('eingabe_mb' not in step or 'anzeige_danach' in step, 'laden: eingabe_mb benötigt anzeige_danach.')
    require(not step.get('schliessen') or 'beendet_hoechstens_ms' in step,
            'laden: schliessen benötigt beendet_hoechstens_ms.')

def validate_fundstelle(step, require, text):
    from .testlauf_fundstelle import ARTS, BUTTONS, CASES, COUNTER

    action = step['aktion']
    text('suchwort', 'rechnung' if action == 'fundstelle' else None)
    if 'suchwort' in step:
        require(len(step['suchwort']) <= 128, f'{action}: suchwort darf höchstens 128 Zeichen haben.')
    for key in ('datei', 'vorschau_suche_text', 'gefunden_als', 'gefunden_als_text', 'eigener_begriff',
                'kopf_text', 'hinweis'):
        if key in step:
            text(key)
    if action == 'echt_fundstelle':
        text('datei')
        require(isinstance(step.get('ordner_wie_plan'), str)
                and re.fullmatch(r'[0-9]{4}', step['ordner_wie_plan']),
                'echt_fundstelle: ordner_wie_plan benötigt eine vierstellige Plannummer.')
    else:
        require(step.get('fall') in CASES, 'fundstelle: unbekannter Fall.')
        if 'art' in step:
            require(isinstance(step['art'], str) and step['art'] in ARTS and 'gefunden_als' in step,
                    'fundstelle: unbekannte Art oder gefunden_als fehlt.')
        if 'pdf_text' in step:
            lines = step['pdf_text']
            require(isinstance(lines, list) and 1 <= len(lines) <= 100
                    and all(isinstance(line, str) and len(line) <= 200 and '\n' not in line and '\r' not in line
                            for line in lines)
                    and 1 <= len(set(''.join(lines))) <= 224, 'fundstelle: pdf_text benötigt 1 bis 100 PDF-Zeilen.')
    for key in ('quelle_vorher', 'quelle_nachher'):
        if key in step:
            require(step[key] in ('nas', 'dokument'), f'{action}: {key} muss nas oder dokument sein.')
    if 'bereich_ort' in step:
        require(step['bereich_ort'] in ('rechte_spalte', 'unter_dokument'),
                'fundstelle: bereich_ort muss rechte_spalte oder unter_dokument sein.')
    for key in ('zaehler_gleich', 'sprung_zur_stelle', 'bereich_sichtbar_durchgehend', 'einklappen',
                'eingeklappt_nach_wechsel', 'zaehler_im_kopf', 'eingeklappt_nach_neustart', 'bereich_sichtbar', 'rollbalken',
                'stelle_im_ausschnitt_sichtbar', 'aktuelle_stelle_hervorgehoben',
                'ueber_dateiinformationen', 'dateiinformationen_aus'):
        if key in step:
            require(type(step[key]) is bool, f'{action}: {key} muss wahr oder falsch sein.')
    for key, lower, upper in (
        ('nas_ausschnitte', 0, 100), ('nas_ausschnitt_zeichen', 1, 20000), ('dateien', 1, 20),
        ('laden_verzoegert_ms', 0, 10000), ('treffer_wechseln', 0, 19), ('wechsel', 0, 100),
        ('kein_haenger_ueber_ms', 1, 10000), ('zeilen_hoechstens', 1, 20), ('wechsel_nas_dokument', 0, 100),
        ('wechsel_nas_dokument_hoechstens', 0, 100), ('sichtbarkeitswechsel_hoechstens', 0, 100),
        ('zaehler_mindestens', 0, 10000),
    ):
        if key in step:
            require(type(step[key]) is int and lower <= step[key] <= upper,
                    f'{action}: {key} muss zwischen {lower} und {upper} liegen.')
    if 'stelle_mittig_abweichung_zeilen_hoechstens' in step:
        limit = step['stelle_mittig_abweichung_zeilen_hoechstens']
        require(type(limit) in (int, float) and 0 <= limit <= 4,
                f'{action}: Abweichung der Stellenmitte muss zwischen 0 und 4 Zeilen liegen.')
    if 'zaehler' in step:
        require(isinstance(step['zaehler'], str) and re.fullmatch(COUNTER, step['zaehler']),
                f'{action}: zaehler muss das Format n / m haben.')
    for key in ('klicks', 'klicks_beim_laden'):
        if key in step:
            sequence = step[key]
            require(isinstance(sequence, list) and len(sequence) <= 100 and all(
                isinstance(click, list) and len(click) == 2 and isinstance(click[0], str) and click[0] in BUTTONS
                and isinstance(click[1], str) and re.fullmatch(COUNTER, click[1]) for click in sequence),
                f'{action}: {key} benötigt Paare aus Knopf und Zähler.')
