"""Count authenticated requests without retaining their parameters or SID."""

from ..errors import TransportError


class TrafficTransport:
    def __init__(self, inner, manager):
        self.inner, self.manager = inner, manager
        self.defer_timeout_status = False

    def __getattr__(self, name):
        return getattr(self.inner, name)

    @property
    def timeout(self):
        return self.inner.timeout

    @timeout.setter
    def timeout(self, value):
        self.inner.timeout = value

    @property
    def api_paths(self):
        return getattr(self.inner, "api_paths", {})

    @api_paths.setter
    def api_paths(self, value):
        self.inner.api_paths = value

    def post(self, parameters):
        if "_sid" in parameters:
            self.manager.note_request()
        try:
            result = self.inner.post(parameters)
        except TransportError as error:
            if self.defer_timeout_status and error.kind == "timeout":
                raise
            # Counting can be slow while Search remains healthy. Preserve the
            # last connection evidence for this optional, isolated read.
            if parameters.get("api") not in {"SYNO.Finder.FileIndexing.Indicate", "SYNO.SynologyDrive.Files", "SYNO.SynologyDrive.Labels"} and not (parameters.get("api") == "SYNO.API.Info" and parameters.get("query") == "SYNO.SynologyDrive.Files"):
                self.manager.state = "DSM nicht erreichbar"
            raise
        if (
            "_sid" in parameters
            and isinstance(result, dict)
            and result.get("success") is False
        ):
            error = result.get("error", {})
            if isinstance(error, dict) and error.get("code") in (106, 107, 119):
                current = self.manager.service.vault().session()
                if current and current.sid == parameters["_sid"]:
                    self.manager.state = "Sitzung abgelaufen"
        if isinstance(result, dict) and result.get("success") is True:
            self.manager.successful_response(parameters.get("_sid"))
        return result

    def post_binary(self, parameters, **kwargs):
        if "_sid" in parameters:
            self.manager.note_request()
        return self.inner.post_binary(parameters, **kwargs)

    def read_prefix(self, parameters, **kwargs):
        reader = getattr(self.inner, 'read_prefix', None)
        if reader is None:
            return None
        if "_sid" in parameters:
            self.manager.note_request()
        return reader(parameters, **kwargs)

    def stream(self, parameters, **kwargs):
        if "_sid" in parameters:
            self.manager.note_request()
        yield from self.inner.stream(parameters, **kwargs)
