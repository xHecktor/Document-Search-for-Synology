"""Load QML without waiting in the main thread.

``QQuickView.setSource`` compiles a QML file synchronously: the main thread waits in
``QQmlTypeLoader::getType`` for the QML loader thread and holds the GIL meanwhile. When
``QApplication.notify`` is overridden in Python (``QtEventApplication``, test run,
``SDS_QT_EREIGNISSE=1``), the loader thread needs the GIL for every event; both wait for
each other (seen in a full test run, 0440 step 36, with py-spy). The measuring wrapper now works
without ``notify``; asynchronous loading stays so that the main thread does not wait.

``load_view(view, url, ready=…, failed=…)`` compiles the file asynchronously
(``QQmlComponent.CompilationMode.Asynchronous``); the main thread returns to the event loop
and releases the GIL. Only at ``Ready`` is the object created and put into the view
(``QQuickView.setContent``); ``rootObject()`` and ``SizeRootObjectToView`` work as with
``setSource``. Errors are reported by ``failed(text)``.
"""
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent


def load_view(view, url, *, ready=None, failed=None):
    """Load ``url`` asynchronously into ``view`` (``QQuickView``); returns the ``QQmlComponent``.

    ``ready(root)`` comes with the created root object, ``failed(text)`` for compile or creation
    errors. Each at most once, and never when ``view`` was destroyed before."""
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
        # Already compiled (engine cache): ``statusChanged`` was already emitted in ``loadUrl``.
        finish(component.status())
    return component
