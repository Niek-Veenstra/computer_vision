import json
from uuid import UUID

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest

from ai_scanner_client.config import ClientSettings


class MarkerEvents(QObject):
    changed = Signal(int)

    def __init__(self, settings: ClientSettings, parent: QObject) -> None:
        super().__init__(parent)
        self.settings = settings
        self.network = QNetworkAccessManager(self)
        self.retry = QTimer(self, singleShot=True)
        self.retry.timeout.connect(self._connect)
        self.document_id: UUID | None = None
        self.reply = None
        self.delay = 1000

    def watch(self, document_id: UUID | None) -> None:
        if self.document_id == document_id:
            return
        self.retry.stop()
        previous, self.reply = self.reply, None
        if previous is not None:
            previous.abort()
        self.document_id = document_id
        self.delay = 1000
        if document_id is not None and self.settings.scanner_api_key is not None:
            self._connect()

    def _connect(self) -> None:
        base = str(self.settings.backend_url).rstrip("/")
        request = QNetworkRequest(QUrl(f"{base}/documents/{self.document_id}/events"))
        request.setRawHeader(b"Accept", b"text/event-stream")
        request.setRawHeader(b"X-Scanner-Key", self.settings.require_scanner_api_key().encode())
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
        )
        request.setTransferTimeout(45_000)
        reply = self.network.get(request)
        self.reply = reply
        self.event_type = b""
        self.data: list[bytes] = []
        reply.readyRead.connect(lambda: self._read(reply))
        reply.finished.connect(lambda: self._finished(reply))

    def _read(self, reply) -> None:
        if reply is not self.reply:
            return
        content_type = bytes(reply.rawHeader(b"Content-Type")).lower()
        if not content_type.startswith(b"text/event-stream"):
            reply.readAll()
            return
        while reply.canReadLine():
            line = bytes(reply.readLine()).rstrip(b"\r\n")
            if line.startswith(b"event:"):
                self.event_type = line[6:].strip()
            elif line.startswith(b"data:"):
                self.data.append(line[5:].lstrip(b" "))
            elif not line:
                if self.event_type == b"markers-changed":
                    self._emit_version()
                self.data.clear()
                self.event_type = b""
        if reply.bytesAvailable() > 65_536:
            reply.abort()

    def _emit_version(self) -> None:
        try:
            event = json.loads(b"\n".join(self.data))
            version = event["version"]
            if event["documentId"] == str(self.document_id) and type(version) is int:
                self.delay = 1000
                self.changed.emit(version)
        except (ValueError, KeyError, TypeError):
            return

    def _finished(self, reply) -> None:
        reply.deleteLater()
        if reply is not self.reply:
            return
        self.reply = None
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if status not in (401, 403, 404):
            self.retry.start(self.delay)
            self.delay = min(2 * self.delay, 15_000)
