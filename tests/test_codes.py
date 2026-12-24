# SPDX-License-Identifier: FSL-1.1-MIT
"""The English messages are the test cases of https://github.com/312arjun/iphone-companion, Copyright (c) 2026 Arjun, MIT License. See THIRD_PARTY.md"""

import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mirrorhand.codes import find

CODES = {
    "LOGIN to your Flipkart account using OTP 152634. DO NOT SHARE": "152634",
    "152634 is your OTP for login. Valid for 10 minutes.": "152634",
    "Your OTP is 4821": "4821",
    "OTP: 8821": "8821",
    "G-152634 is your Google verification code": "152634",
    "Use 739201 to verify your phone number": "739201",
    "Your one-time password for logging in is 152634": "152634",
    "<#> 5512 is your WhatsApp code": "5512",
    "Your Amazon security code is 903112. Do not share.": "903112",
    "OTP to confirm your order is 8821": "8821",
    "Enter passcode 44219 to continue": "44219",
    "Your 2FA token is 664120": "664120",
    "Your OTP is 4821. Rs 5000 debited from a/c 9988": "4821",
    "Your code is 482 913. Valid for 10 minutes.": "482913",
    "WhatsApp code 482-913": "482913",
    "Telegram code: 48291": "48291",
    "OTP to confirm your order is 8821. Never share your OTP. Your balance is safe.": "8821",
    "Your security code ref. 4821": "4821",
    "Never share your security code. It is 4821": "4821",
    # German
    "Ihr Bestätigungscode lautet 4821. Gültig bis 14.30 Uhr.": "4821",
    "Dein Sicherheitscode: 739201": "739201",
    "482913 ist dein Einmalpasswort für die Anmeldung.": "482913",
    "SMS-Code 12 34 56 für den Login am 24.12.2026": "123456",
    "TAN 739201 für die Zahlung von CHF 1250.00 auf Konto 44556677": "739201",
    "Mit dem Zugangscode 48213377 melden Sie sich an.": "48213377",
    "Ihr Paket 77219043 liegt bereit. Code für die Abholung: 7731": "7731",
    # French
    "Votre code de vérification est 482913.": "482913",
    "482 913 est votre code à usage unique": "482913",
    "Code d’accès : 4821. Ne le communiquez à personne.": "4821",
    "Votre mot de passe temporaire est 739201": "739201",
    "Saisissez le code 5512 pour vous connecter": "5512",
    # Italian
    "Il tuo codice di verifica è 482913": "482913",
    "Codice monouso: 4821": "4821",
    "Usa il codice 739201 per accedere": "739201",
}
NONE = (
    "Rs. 4999 debited from a/c XX1234 on 18-09-26",
    "Your order 40281773 has been shipped",
    "Rs 152634 credited to your account",
    "Meeting moved to 1430 tomorrow",
    "Use coupon code SAVE50 for 20% off orders above 1499",
    "Your package AWB 77219043 is out for delivery",
    "Hey, call me back on 9876543210",
    "Balance in a/c is 15263",
    "",
    "Your code has changed on 24.12.2026 at 18:30",
    "The code for the door is with Anna, call 0800 123 456",
    "Password changed. Not you? Phone +41 44 123 45 67",
    "Never share your security code. Your balance is 4821",
    "Your balance is 4821. Never share your security code.",
    "Your verification code will arrive soon. Order 40281773",
    "Never share your OTP! Your ref. 40281773",
    "The code is in the letter. " + "We wish you a pleasant day and a happy new year, 2027.",
    # German
    "Mit dem Gutscheincode 48213 sparst du 20 %",
    "Bestellnummer 48291377, den Code findest du im Paket",
    "Der Code kommt per Post. Betrag CHF 1250",
    "Termin um 1430, Pin nicht vergessen",
    "Bist du um 1830 da?",
    "Geben Sie Ihren Sicherheitscode nie weiter. Ihr Saldo beträgt 4821",
    # French
    "Code promo 48213 valable demain",
    "Votre commande 48291377 est en route, code postal 1200",
    # Italian
    "Codice sconto 48213 per te",
    "Ordine 48291377 spedito, la password resta la stessa",
)


class Codes(unittest.TestCase):
    def test_finds_the_code(self):
        for text, code in CODES.items():
            with self.subTest(text):
                self.assertEqual(find(text), code)

    def test_finds_nothing_else(self):
        for text in NONE:
            with self.subTest(text):
                self.assertEqual(find(text), "")

    def test_the_title_may_say_what_it_is(self):
        self.assertEqual(find("482913", "Dein Login-Code"), "482913")
        self.assertEqual(find("482913", "Mum"), "")
        self.assertEqual(find("My code is 482", "913"), "")  # digits of two texts are never one number

    def test_a_long_message_does_not_hold_anything_up(self):
        for text in "code 1234 " * 100, "1 " * 500, "code " * 200, "12-34-" * 160, "4821, " * 3400, "code 4821. balance " * 1000:
            began = time.perf_counter()
            find(text, text)
            self.assertLess(time.perf_counter() - began, 1.0)

    def test_only_digits(self):
        for text in CODES:
            self.assertTrue(re.fullmatch(r"\d{4,8}", find(text)), text)


if __name__ == "__main__":
    unittest.main()
