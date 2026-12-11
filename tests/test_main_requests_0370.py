"""Qt request/reply ports preserve synchronous values and domain exceptions."""
import unittest
from PySide6.QtCore import QObject,Signal
from document_search.errors import ConfigurationError
from document_search.ui.main.requests import invoke

class Port(QObject):
    requested=Signal(object)

class RequestTests(unittest.TestCase):
    def test_return_value_is_delivered_through_the_signal(self):
        port=Port();port.requested.connect(lambda request:request.evaluate(lambda:request.args[0]+1))
        self.assertEqual(invoke(port.requested,3),4)
    def test_domain_exception_returns_to_the_caller_instead_of_qt_swallowing_it(self):
        port=Port();error=ConfigurationError('Synthetische Bedingung ungültig')
        def fail():raise error
        port.requested.connect(lambda request:request.evaluate(fail))
        with self.assertRaises(ConfigurationError) as caught:invoke(port.requested)
        self.assertIs(caught.exception,error)
    def test_an_unconnected_request_fails_explicitly(self):
        port=Port()
        with self.assertRaisesRegex(RuntimeError,'Unverbundener Signalweg'):invoke(port.requested)
