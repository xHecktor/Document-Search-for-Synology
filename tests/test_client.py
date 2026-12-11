import json
import unittest

from document_search.api.client import DsmClient, SearchHit, Session
from document_search.errors import (
    ApiError,
    AuthenticationError,
    ProtocolError,
    SessionExpired,
)


def hit(
    name="Büro & Rechnung ①.pdf", share="/home/Drive/Büro & Rechnung ①.pdf", is_dir="n"
):
    return {
        "SYNOMDFSName": name,
        "SYNOMDSharePath": share,
        "SYNOMDPath": "/volume1" + share,
        "SYNOMDIsDir": is_dir,
    }


def page(hits=(), total=None):
    return {
        "success": True,
        "data": {"hits": list(hits), "total": len(hits) if total is None else total},
    }


class FakeTransport:
    def __init__(self, *responses, simulate_end=False):
        self.responses = list(responses)
        self.requests = []
        self.count_requests = []
        self.drive_requests = []
        self.end_probes = []
        self.simulate_end = simulate_end
        self.query_totals = {}

    def post(self, parameters):
        if parameters.get("api") == "SYNO.API.Info" and parameters.get("query", "").startswith("SYNO.Foto."):
            # The ordinary synthetic NAS has no optional Photos applications.
            return {"success": True, "data": {}}
        if parameters.get("api") == "SYNO.API.Info" and parameters.get("query") == "SYNO.SynologyDrive.Files":
            self.drive_requests.append(dict(parameters))
            return {"success": True, "data": {}}
        if parameters["api"] == "SYNO.Finder.FileIndexing.Indicate":
            self.count_requests.append(dict(parameters))
            if self.responses and "file" in self.responses[0].get("data", {}):
                return self.responses.pop(0)
            return {"success": False, "error": {"code": 104}}
        if self.simulate_end and parameters["api"].endswith(".Search"):
            key = parameters.get("query_id")
            offset = json.loads(parameters["from"])
            if offset and key in self.query_totals and offset >= self.query_totals[key]:
                self.end_probes.append(dict(parameters))
                return page([], self.query_totals[key])
        self.requests.append(dict(parameters))
        if not self.responses:
            raise AssertionError("Unexpected API request")
        response = self.responses.pop(0)
        if (
            self.simulate_end
            and parameters["api"].endswith(".Search")
            and response.get("success")
        ):
            self.query_totals[parameters.get("query_id")] = response.get(
                "data", {}
            ).get("total", 0)
        return response


class ClientTests(unittest.TestCase):
    def client(self, transport, **kwargs):
        return DsmClient(
            transport,
            session=Session("test-session", 1000),
            clock=lambda: 100,
            **kwargs,
        )

    def test_auth_v6_totp_and_no_retained_secrets(self):
        transport = FakeTransport(
            {"success": True, "data": {"sid": "session-for-tests"}}
        )
        client = DsmClient(transport, clock=lambda: 100)
        session = client.login("tester", "password-for-tests", "123456")
        self.assertEqual(session.expires_at, 1000)
        self.assertEqual(transport.requests[0]["api"], "SYNO.API.Auth")
        self.assertEqual(transport.requests[0]["version"], "6")
        self.assertEqual(transport.requests[0]["session"], "FileStation")
        self.assertEqual(transport.requests[0]["otp_code"], "123456")
        self.assertNotIn("password", vars(client))
        self.assertNotIn("otp", vars(client))
        self.assertNotIn(session.sid, repr(session))

    def test_application_sessions_are_per_client_and_match_on_logout(self):
        for name in ("FileStation", "SynologyDrive", None):
            with self.subTest(name=name):
                transport = FakeTransport(
                    {"success": True, "data": {"sid": "session-for-tests"}},
                    {"success": True},
                )
                client = DsmClient(transport, session_name=name)
                client.login("tester", "password-for-tests")
                client.logout()
                login, logout = transport.requests
                self.assertEqual(login.get("session"), name)
                self.assertEqual(logout.get("session"), name)
                self.assertEqual("session" in login, name is not None)
                self.assertEqual("session" in logout, name is not None)

    def test_invalid_application_session_is_rejected_before_login(self):
        for name in ("", "   ", 42, "x" * 129):
            with self.subTest(name=name), self.assertRaises(ValueError):
                DsmClient(FakeTransport(), session_name=name)

    def test_login_failure_is_never_retried_and_discards_old_session(self):
        for code in (400, 402, 403, 404, 405, 407):
            with self.subTest(code=code):
                transport = FakeTransport(
                    {
                        "success": False,
                        "error": {"code": code, "message": "secret-echo"},
                    }
                )
                client = self.client(transport)
                with self.assertRaises(AuthenticationError) as caught:
                    client.login("tester", "password-for-tests", "123456")
                self.assertEqual(len(transport.requests), 1)
                self.assertIsNone(client.session)
                self.assertNotIn("secret-echo", str(caught.exception))

    def test_invalid_otp_never_reaches_network(self):
        for otp in ("12", "１２３４５６", "12345x"):
            transport = FakeTransport()
            with self.assertRaises(AuthenticationError):
                self.client(transport).login("tester", "password-for-tests", otp)
            self.assertEqual(transport.requests, [])

    def test_search_json_parameters_unicode_and_known_large_total(self):
        transport = FakeTransport(page([hit()], 9704))
        result = self.client(transport).search('Rechnung "Müller" & 50% +', size=10)
        wire = transport.requests[0]
        self.assertEqual(wire["api"], "SYNO.Finder.FileIndexing.Search")
        self.assertEqual(json.loads(wire["keyword"]), 'Rechnung "Müller" & 50% +')
        self.assertEqual(json.loads(wire["size"]), 10)
        self.assertEqual(json.loads(wire["from"]), 0)
        self.assertEqual(wire["_sid"], "test-session")
        self.assertEqual(result.total, 9704)
        self.assertEqual(result.next_offset, 1)
        self.assertEqual(result.hits[0].name, "Büro & Rechnung ①.pdf")

    def test_search_modes_select_only_requested_fields(self):
        expected = {
            "name": {"SYNOMDSearchFileName"},
            "content": {"SYNOMDTextContent"},
            "all": {"SYNOMDWildcard", "SYNOMDTextContent", "SYNOMDSearchFileName"},
        }
        for mode, fields in expected.items():
            with self.subTest(mode=mode):
                transport = FakeTransport(page())
                self.client(transport).search("rechnung", mode=mode)
                weights = json.loads(transport.requests[0]["search_weight_list"])
                self.assertEqual({w["field"] for w in weights}, fields)

    def test_mixed_results_preserve_server_order_without_directory_priority(self):
        transport = FakeTransport(
            page(
                [
                    hit("Urlaub.pdf", "/home/Drive/Urlaub.pdf"),
                    hit("Urlaub", "/home/Drive/Urlaub", "y"),
                    hit("Urlaubsplan.xlsx", "/home/Drive/Urlaubsplan.xlsx"),
                ],
                3,
            )
        )
        result = self.client(transport).search("urlaub")
        self.assertFalse(
            json.loads(transport.requests[0]["sorter_show_directory_first"])
        )
        self.assertEqual(
            [item.name for item in result.hits],
            ["Urlaub.pdf", "Urlaub", "Urlaubsplan.xlsx"],
        )
        self.assertEqual([item.is_dir for item in result.hits], [False, True, False])

    def test_partial_index_metadata_is_preserved_without_unavailable_payloads(self):
        payload = page([hit()], 5267)
        payload["data"].update(has_error=True, unavail=["private-index-name"])
        result = self.client(FakeTransport(payload)).search("urlaub")
        self.assertTrue(result.server_has_error)
        self.assertEqual(result.unavailable_count, 1)
        self.assertNotIn("private-index-name", repr(result))

    def test_pagination_uses_returned_count_and_stops_on_empty_page(self):
        transport = FakeTransport(page([hit(), hit("Zwei.pdf")], 10), page())
        results = list(self.client(transport).pages("rechnung", size=2))
        self.assertEqual(len(results), 2)
        self.assertEqual(json.loads(transport.requests[1]["from"]), 2)
        self.assertIsNone(results[1].next_offset)

    def test_pagination_is_bounded(self):
        transport = FakeTransport(page([hit()], 9704), page([hit()], 9704))
        self.assertEqual(
            len(list(self.client(transport).pages("rechnung", max_pages=2))), 2
        )
        self.assertEqual(len(transport.requests), 2)

    def test_expired_session_requires_explicit_login_by_default(self):
        transport = FakeTransport({"success": False, "error": {"code": 106}})
        client = self.client(transport)
        with self.assertRaises(SessionExpired):
            client.search("rechnung")
        self.assertIsNone(client.session)
        self.assertEqual(len(transport.requests), 1)

    def test_expired_local_ttl_does_not_send_session(self):
        transport = FakeTransport()
        client = DsmClient(
            transport, session=Session("old-session", 99), clock=lambda: 100
        )
        with self.assertRaises(SessionExpired):
            client.search("rechnung")
        self.assertEqual(transport.requests, [])

    def test_optional_session_renewal_replays_search_once(self):
        transport = FakeTransport(
            {"success": False, "error": {"code": 107}}, page([hit()])
        )
        client = self.client(
            transport, renew_session=lambda: Session("renewed-for-tests", 1000)
        )
        self.assertEqual(client.search("rechnung").total, 1)
        self.assertEqual(transport.requests[1]["_sid"], "renewed-for-tests")

    def test_session_renewal_cannot_loop(self):
        transport = FakeTransport(*[{"success": False, "error": {"code": 119}}] * 2)
        renewals = []

        def renew():
            renewals.append(1)
            return Session("renewed-for-tests", 1000)

        with self.assertRaises(SessionExpired):
            self.client(transport, renew_session=renew).search("rechnung")
        self.assertEqual(len(renewals), 1)
        self.assertEqual(len(transport.requests), 2)

    def test_permission_errors_do_not_trigger_login(self):
        transport = FakeTransport({"success": False, "error": {"code": 105}})
        with self.assertRaises(ApiError):
            self.client(transport).search("rechnung")
        self.assertEqual(len(transport.requests), 1)

    def test_malformed_responses_are_not_silently_empty_results(self):
        for response in (
            {},
            {"success": "true"},
            {"success": True},
            page([{}]),
            {"success": True, "data": {"total": True, "hits": []}},
        ):
            with self.subTest(response=response), self.assertRaises(ProtocolError):
                self.client(FakeTransport(response)).search("rechnung")

    def test_directory_and_payload_round_trip(self):
        directory = SearchHit.from_payload(hit("Ordner", "/home/Drive/Ordner", "y"))
        self.assertTrue(directory.is_dir)
        self.assertEqual(SearchHit.from_payload(directory.to_payload()), directory)

    def test_logout_drops_session_even_on_error(self):
        client = self.client(FakeTransport({"success": False, "error": {"code": 105}}))
        with self.assertRaises(ApiError):
            client.logout()
        self.assertIsNone(client.session)

    def test_logout_uses_same_application_session_as_login(self):
        transport = FakeTransport(
            {"success": True, "data": {"sid": "session-for-tests"}},
            {"success": True},
        )
        client = DsmClient(transport)
        client.login("tester", "password-for-tests", "123456")
        client.logout()
        self.assertEqual(transport.requests[0]["session"], "FileStation")
        self.assertEqual(transport.requests[1]["session"], "FileStation")
        self.assertEqual(transport.requests[1]["_sid"], "session-for-tests")
        self.assertIsNone(client.session)

    def test_invalid_search_input_does_not_send_requests(self):
        for args in (
            {"keyword": ""},
            {"keyword": "r", "offset": -1},
            {"keyword": "r", "size": 101},
            {"keyword": "r", "mode": "unknown"},
        ):
            with self.subTest(args=args):
                transport = FakeTransport()
                with self.assertRaises(ValueError):
                    self.client(transport).search(**args)
                self.assertEqual(transport.requests, [])
