# SPDX-License-Identifier: FSL-1.1-MIT
"""The networks of this PC, read from the real Windows. No test says which ones these are."""

import ipaddress
import unittest
import uuid
from dataclasses import replace
from unittest import mock

from mirrorhand import network
from mirrorhand.network import DOMAIN, PRIVATE, PUBLIC, Net

HOME = Net("Wireless Adapter", 71, "192.0.2.7", True, "Home", PRIVATE, "a")


class Networks(unittest.TestCase):
    def test_what_windows_says(self):
        networks = network.read()
        for n in networks:
            self.assertTrue(n.name and isinstance(n.gateway, bool) and n.category in (PUBLIC, PRIVATE, DOMAIN))
            ipaddress.ip_address(n.address or "127.0.0.1")
            self.assertEqual(bool(n.id), bool(n.network))
            self.assertTrue(not n.id or uuid.UUID(n.id).int)
        self.assertEqual([n.id for n in network.read()], [n.id for n in networks])

    def test_what_windows_does_not_know_counts_as_public(self):
        known = network.read()
        with mock.patch.object(network, "_known", side_effect=OSError):
            networks = network.read()
        self.assertEqual([(n.name, n.address) for n in networks], [(n.name, n.address) for n in known])
        self.assertEqual({(n.network, n.category, n.id) for n in networks} | {("", PUBLIC, "")}, {("", PUBLIC, "")})

    def test_the_one_with_an_address(self):
        other = replace(HOME, address="192.0.2.8", id="b")
        with mock.patch.object(network, "read", return_value=[Net("Bluetooth", 6), HOME, other]):
            self.assertEqual([network.at(address) for address in ("192.0.2.8", "192.0.2.9")], [other, None])

    def test_a_vpn(self):
        for net, vpn in (HOME, False), (Net("Tunnel", 131, "192.0.2.77"), True), (Net("WireGuard", 6, "192.0.2.77"), True), (Net("Tunnel", 131), False):
            with self.subTest(net):
                self.assertEqual(net.vpn, vpn)

    def test_addresses_that_are_none(self):
        for text, address in (b".".join([b"0"] * 4), ""), (b"169.254.7.7", ""), (b"192.0.2.7", "192.0.2.7"), (b"", ""):
            self.assertEqual(network._address(network._Ip(address=text)), address)

    def test_a_table_can_be_empty_or_refused(self):
        self.assertIsNone(network.table(lambda table, size: 232))
        with self.assertRaises(OSError):
            network.table(lambda table, size: 5)


if __name__ == "__main__":
    unittest.main()
