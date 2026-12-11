import QtQuick
import QtWebView

Item {
    Loader {
        id: browser
        anchors.fill: parent
        asynchronous: true
        sourceComponent: WebView {
            url: mapUrl
            onLoadingChanged: (request) => bridge.loaded(request.status, request.errorString)
        }
    }

    function run(code, key) {
        browser.item.runJavaScript(code, (value) => bridge.reply(key, JSON.stringify(value) || "null"))
    }
}
