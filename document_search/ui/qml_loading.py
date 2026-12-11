"""QML ohne Warten im Haupt-Thread laden (Runde K „Karte ohne Deadlock“).

``QQuickView.setSource`` übersetzt eine QML-Datei synchron: Der Haupt-Thread wartet in
``QQmlTypeLoader::getType`` auf den QML-Lade-Thread und hält dabei die GIL. Ist
``QApplication.notify`` in Python überschrieben (``QtEventApplication``, Testlauf,
``SDS_QT_EREIGNISSE=1``), braucht der Lade-Thread für jedes Ereignis die GIL; beide warten
aufeinander (Gesamttestlauf 06.12., 0440 Schritt 36, py-spy). Seit Runde A misst die Hülle ohne
``notify``; asynchrones Laden bleibt, damit der Haupt-Thread nicht wartet.

``load_view(view, url, ready=…, failed=…)`` übersetzt die Datei asynchron
(``QQmlComponent.CompilationMode.Asynchronous``); der Haupt-Thread kehrt in die Ereignisschleife
zurück und gibt die GIL frei. Erst bei ``Ready`` entsteht das Objekt und kommt in die Ansicht
(``QQuickView.setContent``); ``rootObject()`` und ``SizeRootObjectToView`` wirken wie bei
``setSource``. Fehler melden ``failed(text)``.
"""
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent


def load_view(view, url, *, ready=None, failed=None):
    """``url`` asynchron in ``view`` (``QQuickView``) laden; gibt die ``QQmlComponent`` zurück.

    ``ready(root)`` kommt mit dem erzeugten Wurzelobjekt, ``failed(text)`` bei Übersetzungs- oder
    Erzeugungsfehlern. Beides höchstens einmal und nie, wenn ``view`` vorher zerstört wurde."""
    url = url if isinstance(url, QUrl) else QUrl.fromLocalFile(str(url))
    component = QQmlComponent(view.engine(), view)
    done = []

    def finish(status):
        if done:
            return
        if status == QQmlComponent.Status.Ready:
            done.append(status)
            root = component.create(view.rootContext())
            if root is None:
                if failed is not None:
                    failed(component.errorString() or 'Objekt nicht erzeugt')
                return
            view.setContent(url, component, root)
            if ready is not None:
                ready(root)
        elif status == QQmlComponent.Status.Error:
            done.append(status)
            if failed is not None:
                failed(component.errorString())

    component.statusChanged.connect(finish)
    component.loadUrl(url, QQmlComponent.CompilationMode.Asynchronous)
    if component.status() != QQmlComponent.Status.Loading:
        # Schon übersetzt (Zwischenspeicher der Engine): ``statusChanged`` kam bereits in ``loadUrl``.
        finish(component.status())
    return component
