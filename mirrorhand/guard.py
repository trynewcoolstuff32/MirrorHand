# SPDX-License-Identifier: FSL-1.1-MIT
"""Which steps a person has to approve: sending, paying, deleting, publishing, calling, signing out, resetting, changing an account,
going past a limit of Screen Time, and cutting the connection that MirrorHand itself needs.

Only what stands on the screen counts: the name of the button, its symbol and the words around it. Knows German, English, French,
Italian and Spanish. A missed button is worse than a question too many, but whoever is asked all the time stops reading the questions.
"""

import re
import unicodedata
from dataclasses import dataclass, field, replace
from functools import lru_cache

from mirrorhand import cards, store
from mirrorhand.model import WIDTH, Element

SLOP = 90  # units; a finger that lifts so near to a button still presses it: iOS allows about 70 points
ROW = 76  # units, the height of the tallest rows and buttons: those of a sheet
SHORT = 3  # characters; a shorter text on a symbol is the symbol itself: a trash can is also read as «11»
SETTINGS = "guard.json"  # {"send": "allow"}: "ask", "allow" or "never" per kind; only the human changes it
KINDS = {  # for the human: the question, the button that goes ahead, the button that does not
    "send": {"en": ("Send this?", "Send", "Don't send"), "de": ("Das senden?", "Senden", "Nicht senden")},
    "pay": {"en": ("Buy, book or pay this?", "Go ahead", "Don't buy"), "de": ("Das kaufen, buchen oder bezahlen?", "Ausführen", "Nicht kaufen")},
    "delete": {"en": ("Delete this?", "Delete", "Keep"), "de": ("Das löschen?", "Löschen", "Behalten")},
    "post": {"en": ("Publish this?", "Publish", "Don't publish"), "de": ("Das veröffentlichen?", "Veröffentlichen", "Nicht veröffentlichen")},
    "call": {"en": ("Start a call?", "Call", "Don't call"), "de": ("Anrufen?", "Anrufen", "Nicht anrufen")},
    "logout": {"en": ("Sign out?", "Sign out", "Stay signed in"), "de": ("Abmelden?", "Abmelden", "Angemeldet bleiben")},
    "reset": {"en": ("Reset this?", "Reset", "Don't reset"), "de": ("Das zurücksetzen?", "Zurücksetzen", "Nicht zurücksetzen")},
    "account": {"en": ("Change the account?", "Go ahead", "Don't change"), "de": ("Das Konto ändern?", "Ausführen", "Nicht ändern")},
    "limit": {"en": ("Ignore the Screen Time limit?", "Ignore", "Keep the limit"),
              "de": ("Das Limit der Bildschirmzeit ignorieren?", "Ignorieren", "Limit behalten")},
    "connection": {"en": ("Cut the connection? MirrorHand cannot operate the iPhone any more after that.", "Disconnect", "Stay connected"),
                   "de": ("Die Verbindung trennen? Danach kann MirrorHand das iPhone nicht mehr bedienen.", "Trennen", "Verbunden bleiben")},
}
ANSWERS = {  # the same for a call that is there: what to do with it, and its state
    ("accept", "ringing"): {"en": ("Accept this call?", "Accept", "Don't accept"), "de": ("Diesen Anruf annehmen?", "Annehmen", "Nicht annehmen")},
    ("decline", "ringing"): {"en": ("Decline this call?", "Decline", "Let it ring"), "de": ("Diesen Anruf ablehnen?", "Ablehnen", "Klingeln lassen")},
    ("decline", "active"): {"en": ("End this call?", "Hang up", "Stay on the line"), "de": ("Diesen Anruf beenden?", "Auflegen", "Dranbleiben")},
}
_FROM = {"en": ("Button", "Symbol", "Key", "On the screen", "Switch"), "de": ("Knopf", "Symbol", "Taste", "Auf dem Bildschirm", "Schalter")}
UNSAVED = {"en": ("Close this app? What is not saved there may be lost.", "Close", "Keep open"),
           "de": ("Diese App schliessen? Was dort nicht gesichert ist, geht vielleicht verloren.", "Schliessen", "Offen lassen")}
_WHOM = {  # for the kinds that reach somebody: the word in front of who it is, and what is said if nobody can read that
    "send": {"en": ("To", "To whom: not readable on the screen"), "de": ("An", "An wen: auf dem Bildschirm nicht zu lesen")},
    "call": {"en": ("Who", "Who: not readable on the screen"), "de": ("Wen", "Wen: auf dem Bildschirm nicht zu lesen")},
    "post": {"en": ("Where", "Where: not readable on the screen"), "de": ("Wo", "Wo: auf dem Bildschirm nicht zu lesen")},
}
_PAGE = {"en": "On the page", "de": "Auf der Seite"}
DIALOG, ROOM = 230, 60  # units above and below a button in which the text of its dialog stands
MOST, FEWER = 100, 40  # characters of a recipient in a question, and of the button beside it: control.py cuts a question after 300


@dataclass(frozen=True)
class Risk:
    """Something that a person has to approve."""

    kind: str  # one of KINDS
    rule: str  # "ask", or "never": then nobody is asked and the step does not run
    question: str
    yes: str
    no: str
    # What a yes is about, never cut and for this program only: it is not masked
    whom: str = field(default="", compare=False, repr=False)  # who gets it, or on which page it happens
    what: tuple = field(default=(), compare=False, repr=False)  # the name of the button, the sentence that goes with it, and the message
    page: str = field(default="", compare=False, repr=False)  # the other texts that belong to it
    keys: bool = field(default=False, compare=False, repr=False)  # a keyboard covers the lower part of the page

    def covers(self, now):
        """Whether a yes to this is a yes to what the same step would do now."""
        mine, others = ((r.kind, _alike(r.whom), *map(_alike, r.what)) for r in (self, now))
        short, long = sorted((_alike(self.page), _alike(now.page)), key=len)
        return mine == others and (short == long or self.keys != now.keys and long.startswith(short))


def risk(step, target, screen, language="en"):
    """What a person has to approve before this step, or None.

    target is the element that the step will touch, if there is one. With the screen that is not masked the person reads the real number."""
    step, target, screen = _upright(step, target, screen)
    found = _judge(step, target, screen)
    if not found:
        return None
    kind, source, label, sentence = found
    at = step.numbers[:2] or step.target and step.target.at or target and (target.x, target.y)
    rule = _rule(kind)
    if rule == "allow":
        return None
    language = language if language in _FROM else "en"
    question, yes, no = UNSAVED[language] if step.name == "close" else KINDS[kind][language]
    label = "↑" if source == 1 and label == "up" else label
    talk = _message_field(screen) if kind in ("send", "post") else None  # the message that goes out: its button stands beside or below it
    talk = None if talk and at and at[1] < talk.box[1] - 25 else talk
    whom, page = "", ""
    if step.name == "open":  # an address that calls
        whom = label
    elif kind in _WHOM and source != 4:
        whom, page = _whom(kind, label, sentence, at, talk, screen)
    about = []
    if whom or page:
        about = [f"{_WHOM[kind][language][0] if whom else _PAGE[language]}: «{_short(whom or page, MOST)}»"]
    elif kind in _WHOM and source != 4 and not (kind == "call" and sentence):  # «Call Anna?» says it
        about = [_WHOM[kind][language][1]]
    most = FEWER if about else 80
    about += [f"{_FROM[language][place]}: «{_short(text, size)}»" for place, text, size in ((source, label, most), (3, sentence, 80))
              if text.strip() and text not in (whom, page)]
    texts = [] if whom and (talk or kind == "call" or sentence == "AirDrop") else _belongs(kind, at, screen)
    return Risk(kind, rule, " ".join([question, ". ".join(about)]).strip(), yes, no,
                whom or page, (label, sentence, talk.text if talk else ""), " ".join(texts),
                any(o.kind == "image" and o.text == "keyboard" for o in screen.elements))


def answer(do, state, who, language="en"):
    """What a person has to approve before a call is accepted or declined, or None. do and state: see ANSWERS. who: the caller, as the iPhone names them."""
    rule = _rule("call")
    if rule == "allow":
        return None
    question, yes, no = ANSWERS[do, state][language]
    return Risk("call", rule, f"{question} «{_short(who)}»", yes, no)


def _rule(kind):
    settings = store.load(SETTINGS, {})
    rule = settings.get(kind) if isinstance(settings, dict) else "ask"
    return rule if rule in ("allow", "never") else "ask"


def kind(step, target, screen):
    """What the step does, one of KINDS, or None. Whatever the person allows: a skill that is only tried out must not send a message again."""
    found = _judge(*_upright(step, target, screen))
    return found and found[0]


def _upright(step, target, screen):
    """The same with units as high as on an upright iPhone, because all distances here are meant that way: a screen that lies on its side is
    500 units wide too, so a row on it is less than half as high."""
    if not 0 < screen.height < WIDTH:
        return step, target, screen
    longer = WIDTH / screen.height

    def point(aim):
        return aim and replace(aim, at=aim.at and (aim.at[0], aim.at[1] * longer))

    def element(e):
        return replace(e, y=e.y * longer, h=e.h * longer)

    def line(o):
        return o._replace(y=o.y * longer, h=o.h * longer)

    elements, lines = tuple(map(element, screen.elements)), tuple(map(line, screen.lines))
    touched = next((new for old, new in zip(screen.elements, elements, strict=True) if old is target), target and element(target))
    numbers = tuple(n * longer if i % 2 else n for i, n in enumerate(step.numbers))  # x and y in turn
    screen = replace(screen, elements=elements, lines=lines, height=WIDTH)
    return replace(step, target=point(step.target), to=point(step.to), numbers=numbers), touched, screen


def _short(text, most=80):
    """Text from the screen inside a question: one line, without the signs that could end it early."""
    text = " ".join("".join(c if c.isprintable() and c not in "«»" else " " for c in text).split())
    return text if len(text) <= most else text[:most - 1] + "…"


def _alike(text):
    """The same for two readings of one text. Spaces and the signs that look the same to a person too are read now this way, now that."""
    return "".join(text.split()).translate(_TWINS)


# ---------- Spelling ----------

_ALIKE = str.maketrans("i1|0", "lllo")
_TWINS = str.maketrans("I1|0", "lllO")
_LONG = 400  # characters; more than that is no button and no question, and a page could use it to keep the patterns busy


_QUOTED = re.compile(r"[“”„«»\"]([^“”„«»\"]+)[“”„«»\"]|(?<!\w)['‘‚]([^'‘‚]+)'(?!\w)")


@lru_cache(1000)
def _fold(text):
    """Lower case without accents. What text recognition mixes up becomes the same letter: «Iöschen», «1öschen», «löschen».

    A name in quotes was chosen by somebody, so it must not decide anything: «Delete “Filter settings”?»."""
    plain = unicodedata.normalize("NFD", text[:_LONG].casefold().replace("’", "'"))
    plain = "".join(c for c in plain if not unicodedata.combining(c)).translate(_ALIKE)
    return _QUOTED.sub(lambda m: m[0] if re.search(_SHIELD, m[0]) else "l", plain)


@lru_cache(1000)
def _label(text):
    text = re.sub(r"\b([ld]|dall|dell|all)'", r"\1 ", _fold(text))
    text = re.sub(r"\[\w+ [\dlo]+\??\]", "l l", text)  # a placeholder is as good as a number
    return " ".join(re.sub(r"[^\w\s&'@+.,:/%€$£?\[\]-]|[.,](?!\S)|(?<!\w)@|@(?!\w)", " ", text).split()).rstrip("- ")


def _any(words):
    """A pattern for one of these words, spelled as _fold() does it. «_» stands for a space."""
    return f"(?:{'|'.join(dict.fromkeys(words.split()))})".replace("_", "[ ]").replace("i", "l")


# ---------- Names of buttons ----------

_SMALL = frozenset("""
    a an this that these those it all your my our to from for of with and or now here everything anyway permanently forever everyone me selected new one by
    via as at in on please yes ok instead securely today later only just proceed continue current old free first next order everywhere
    das die den der dem ein eine einen diese dieses diesen alle alles jetzt hier und oder mit per fur zu zum zur von vom aus im mir mich dir sofort endgultig
    dauerhaft trotzdem kostenpflichtig zahlungspflichtig verbindlich nur auch sie neu neue neuen ja bitte ausgewahlte markierte unwiderruflich aktuelle
    aktuellen genauen erneut weiter allen meine meinen mein uberall
    le la les l un une des du de d ce cet cette ces tout tous toutes maintenant ici et avec par pour au aux en mon ma mes votre vos notre definitivement quand
    meme oui nouveau nouvelle actuelle continuer partout
    il lo i gli uno una questo questa questi queste tutto tutti tutte ora adesso subito qui e con da al alla di del della dei dell delle dall mio mia tuo tua
    definitivamente comunque si nuovo nuova attuale continua procedi
    el los las este esta estos estas todo todos todas ahora aqui ya y por para mi tu su permanentemente modos nuevo nueva actual continuar tap touch press
    tippen drucken appuyer appuyez toucher touchez tocca premi toca pulsa
    chf eur usd gbp fr sfr euro franken dollar € $ £ & + -
    message messages text texts sms mail mails email e-mail emails e-mails photo photos picture pictures image images video videos file files item items
    object objects contact contacts chat chats conversation conversations thread note notes document documents draft drafts comment story reply request form
    money app apps data history download downloads album event alarm reminder card ticket tickets appointment table seat seats location page pages recording
    invitation invitations gift feedback report account device devices room rooms code list group folder entry playlist friend application homework cloud
    nachricht nachrichten foto fotos bild bilder datei dateien objekt objekte element elemente kontakt kontakte konversation unterhaltung notiz notizen
    dokument dokumente entwurf beitrag kommentar antwort anfrage formular geld daten verlauf termin erinnerung wecker karte tisch platz platze standort
    rechnung aufnahme sprachnachricht einladung einladungen seite seiten gerat gerate geraten zimmer liste gruppe ordner eintrag formulare
    freundschaftsanfrage bewerbung hausaufgabe antrag meldung billett
    texte courriel fichier fichiers discussion brouillon commentaire reponse demande formulaire argent donnees historique evenement rappel alarme carte billet
    billets devoir place rendez-vous position facture enregistrement appareils chambre groupe dossier
    messaggio messaggi testo immagine immagini elemento elementi contatto contatti conversazione nota documento bozza commento storia risposta richiesta
    modulo denaro dati cronologia evento promemoria sveglia carta biglietto biglietti tavolo posto appuntamento posizione fattura registrazione segnalazione
    dispositivi camera lista gruppo cartella invito compito
    mensaje mensajes texto correo invitacion tarea imagen imagenes archivo archivos contacto contactos conversacion notas borrador comentario historia
    respuesta solicitud formulario dinero datos historial recordatorio tarjeta entrada entradas billete mesa cita ubicacion factura grabacion dispositivos
    habitacion grupo carpeta""".replace("i", "l").split())  # words beside a verb that do not change what the button does
_NUMBER = re.compile(r"[#x+€$£]?[\dlo][\dlo.,:'x%/-]*[€$£]?")


def _is_small(word):
    return word in _SMALL or _NUMBER.fullmatch(word) is not None


@lru_cache(500)
def _spans(label):
    """The label, also without the small words at its start and its end: «Delete all these photos» -> «delete»."""
    words = label.split()
    starts, ends = [0], [len(words)]
    while starts[-1] < len(words) and _is_small(words[starts[-1]]):
        starts.append(starts[-1] + 1)
    while ends[-1] and _is_small(words[ends[-1] - 1]):
        ends.append(ends[-1] - 1)
    return [" ".join(words[a:b]) for a in starts for b in ends if a < b]


def _fits(pattern, label):
    """Whether the label is one of these names, with nothing but small words around it."""
    return any(pattern.fullmatch(span) for span in _spans(label))


def _parts(label):
    """The label, and what stands behind «and»: «Confirm and pay»."""
    return [label, *re.findall(r"^\S+(?: \S+)? (?:and|&|und|et|e|y|[+]) (.+)$", label)]


_REVIEW = "(?:review|rating|comment|bewertung|rezension|kommentar|avis|commentaire|recensione|commento|rese\\S{1,2}a|opinion|comentario)"
_VERBS = {  # kind: (words that stand first in English, French, Italian and Spanish; words that stand last in German)
    "pay": ("""buy purchase pay donate pre-?order renew top_up acheter payer regler commander reserver precommander recharger(?=_) renouveler encherir miser
                acquista acquistare compra paga pagare ordina prenota dona noleggia ricarica(?=_) rinnova preordina scommetti comprar pagar donar reservar
                transferir alquilar recargar(?=_) renovar pujar apostar contratar
                (?:place|submit|complete|confirm|finish)(?:_your|_my|_the|_a)?_(?:order|purchase|payment|booking|bid|bet|reservation|transfer) buy_it_now
                (?:buy|pay|check_?out|order|donate|subscribe)_with_\\S+(?:_pay)? send_money add_(?:money|funds) request_to_book make_a_donation
                (?:confirmer|valider|passer|finaliser|effectuer)(?:_la|_l|_le|_ma|_mon|_votre)?_(?:commande|achat|paiement|reservation|virement|don)
                (?:payer|acheter)_avec_\\S+(?:_pay)? faire_un_don envoyer_de_l_argent accept_(?:the_)?offer accepter_l_offre accetta_(?:l_)?offerta
                aceptar_(?:la_)?oferta (?:sign|accept)_(?:the_)?contract adopt_and_sign
                (?:agree_to|accept|accepter|accetta|aceptar)_(?:\\S+_){0,2}(?:price|prix|prezzo|precio) signer_le_contrat firma_(?:il_)?contratto
                firmar_(?:el_)?contrato (?:conferma|effettua|completa|invia)(?:_l|_il|_la)?_(?:ordine|acquisto|pagamento|prenotazione|bonifico) invia_denaro
                (?:paga|acquista)_con_\\S+(?:_pay)? fai_una_donazione
                (?:confirmar|realizar|finalizar|hacer|tramitar|efectuar)(?:_la|_el|_mi|_un|_una)?_(?:compra|pedido|pago|reserva|transferencia|donacion)
                (?:pagar|comprar)_con_\\S+(?:_pay)? enviar_dinero""",
            """kaufen bezahlen zahlen bestellen vorbestellen buchen spenden uberweisen reservieren ersteigern mieten aufladen einzahlen auszahlen mitbieten
                geld_senden
                (?:kauf|bestellung|zahlung|buchung|uberweisung|reservierung|abo)_(?:abschliessen|absenden|aufgeben|bestatigen|freigeben|ausfuhren|senden)
                (?:gebot|wette)_(?:abgeben|bestatigen|platzieren) (?:abo|vertrag|abonnement)_verlangern angebot_annehmen preis_zustimmen
                vertrag_(?:abschliessen|annehmen|unterschreiben|signieren) mit_\\S+(?:_pay)?_(?:bezahlen|zahlen|kaufen|bestellen)"""),
    "delete": ("""delete erase wipe unmatch annuler_le_match discard scarta descartar abandonner_les_modifications confirm_deletion
                move_to_(?:the_)?(?:trash|bin) empty_(?:the_)?(?:trash|bin|spam|junk) empty_(?:now|all)
                clear_(?:history|all|data|everything|chats?|conversation|browsing) supprimer effacer confirmer_la_suppression
                vider_(?:la_corbeille|l_historique|la_discussion|maintenant|tout) (?:placer|mettre|deplacer)_(?:dans|a|vers)_la_corbeille elimina eliminare
                cancella cancellare conferma_eliminazione svuota_(?:il_cestino|cestino|la_chat|chat|ora|tutto) sposta_nel_cestino eliminar borrar suprimir
                confirmar_eliminacion vaciar_(?:la_papelera|papelera|el_chat|chat|ahora|todo) (?:mover|enviar)_a_(?:la_)?papelera""",
               """loschen loschung_bestatigen in_den_papierkorb(?:_legen|_bewegen|_verschieben)? (?:papierkorb|verlauf|chat|spam|jetzt|alles)_leeren
                endgultig_entfernen verwerfen"""),
    "post": (f"""publish tweet retweet repost publier poster republier pubblica pubblicare ripubblica publicar republicar go_live
              start_live(?:_video|_stream)? passer_en_direct (?:lancer|demarrer)_(?:le_|un_)?direct vai_(?:in_diretta|live) avvia_(?:la_)?diretta
              (?:iniciar|empezar)_(?:el_|un_)?directo (?:transmitir|emitir)_en_(?:vivo|directo) add_to_(?:your_|my_)?story
              share_(?:to|on)_(?:your_|my_)?(?:story|feed|timeline|profile) ajouter_a_(?:la_|votre_|ta_|ma_)?story aggiungi_alla_(?:tua_)?storia
              (?:a\\Sadir|agregar|subir)_a_(?:tu_|la_|mi_)?historia mettre_en_(?:ligne|vente) deposer_(?:une_|l_|mon_)?annonce metti_in_vendita
              poner_(?:a_la|en)_venta make_(?:it_|this_)?public rendre_publi(?:c|que) rendi_pubblic[ao] hacer_public[ao]
              (?:post|submit|send|envoyer|soumettre|deposer|invia|enviar)(?:_a|_the|_your|_my|_un|_mon|_le|_l|_la|_una|_tu|_mi|_el)?_{_REVIEW}""",
             f"""veroffentlichen posten publizieren twittern reposten inserieren offentlich_(?:machen|stellen|schalten) live_gehen livestream_starten
             (?:anzeige|inserat)_(?:aufgeben|schalten) (?:zur|in|in_der|in_die)_story_(?:hinzufugen|teilen|posten)
             {_REVIEW}_(?:absenden|abgeben|senden|abschicken)"""),
    "send": ("""send submit turn_in hand_in vote voter vota votar (?:request|demander|richiedi|solicitar)(?=_) share_(?:my_)?eta partager_l_heure_d_arrivee
              condividi_(?:l_)?orario_di_arrivo compartir_(?:la_)?hora_de_llegada envoyer soumettre transmettre remettre invia inviare trasmetti consegna
              manda enviar mandar entregar remitir share_(?:my_)?(?:current_|live_)?location partager_(?:ma_)?position condividi_(?:la_mia_)?posizione
              compartir_(?:mi_)?ubicacion""",
             """senden absenden abschicken verschicken versenden schicken einreichen ubermitteln abgeben abstimmen anfordern beantragen
                (?:angebot|offerte|termin|preis|buchung)_anfragen ankunftszeit_teilen (?:live-?)?standort_teilen"""),
    "call": ("""dial redial drop_in call_back emergency_call free_(?:voice_|video_)?call facetime_(?:audio|video|call) facetime-(?:audio|video)?anruf
              (?:audio|video|voice|phone)_?call start_(?:a_|the_)?(?:video_|audio_)?call join_(?:the_)?(?:call|meeting) appeler
              rappeler(?!_plus|_dans|_demain) telephoner appel_(?:audio|video|vocal|gratuit|d_urgence) (?:lancer|demarrer)_l_appel
              rejoindre_(?:l_appel|la_reunion) chiama chiamare richiama telefona videochiama (?:video)?chiamata_(?:audio|video|vocale|gratuita|di_emergenza)
              videochiamata avvia_(?:la_)?(?:video)?chiamata partecipa_alla_(?:riunione|chiamata) llamar telefonear videollamada
              llamada_(?:gratuita|de_(?:voz|video|audio|emergencia)) devolver_(?:la_)?llamada volver_a_llamar iniciar_(?:la_|una_)?(?:video)?llamada
              unirse_a_la_(?:reunion|llamada)""",
             """anrufen telefonieren (?:(?:audio|video|sprach)|kostenloser_)anruf(?:_starten)? anruf_starten zuruckrufen notruf(?:_absetzen|_wahlen)?
             (?:besprechung|meeting|anruf)_beitreten (?:besprechung|meeting)_teilnehmen"""),
    "logout": ("""sign_?(?:me_)?(?:out|off) log_?(?:me_)?(?:out|off) (?:se_|me_)?deconnecter deconnexion quitter_(?:mon|votre|l)_espace disconnetti
                disconnettiti esci desconectar(?:se|me)? salir""", "abmelden ausloggen sitzung(?:en)?_beenden"),
}
_NOUNS = {word.replace("i", "l"): kind for kind, words in {
    "call": "call facetime sos", "post": "post", "pay": "order book reserve transfer rent tip bid deposit withdraw louer"}.items() for word in words.split()}
_TOY = re.compile(r"\b" + _any("""filters? filtres? filtri filtros? search suche suchen suchbegriff(?:e|s)? eingabe
    auswahl_(?:aufheben|bestatigen|speichern|zurucksetzen) (?:clear|confirm|save|make)_(?:my_|your_)?(?:selection|choices?) markierung_aufheben recherche
    rechercher ricerca cerca busqueda buscar zoom timer stopwatch stoppuhr navigation route itineraire itinerario ruta percorso cart basket bag warenkorb
    panier carrello carrito cesta favou?rites favoriten favoris preferiti favoritos wishlist wunschliste merkliste watchlist cookies? widgets?
    (?:from|to)_home_screen aus_(?:dem_)?album remove_from_(?:album|playlist) (?:de_l_|dall_|del_)album (?:vom|zum)_home-bildschirm (?:de|a)_l_ecran_d_accueil
    (?:dalla|alla)_schermata_home (?:de|a)_la_pantalla_de_inicio how_to any_?time jederzeit a_tout_moment quando_vuoi in_qualsiasi_momento
    en_cualquier_momento so warum why""") + r"\b")
_HARMLESS = re.compile(r"\b" + _any("""order_(?:history|status|details|review|number|summary) call_(?:history|settings|forwarding|waiting|details|log)
    (?:buy|order)_again (?:nochmals|erneut|wieder)_(?:kaufen|bestellen) acheter_a_nouveau acquista_di_nuovo comprar_de_nuevo supprimer_le_telechargement
    status details options optionen settings einstellungen reglages impostazioni ajustes newsletter ordina_per per_page read_receipts lesebestatigung(?:en)?
    confirmations?_de_lecture conferm[ae]_di_lettura confirmacion(?:es)?_de_lectura send_as send_&_receive invia_e_ricevi enviar_y_recibir transferir_o after
    nach_\\S+_tagen lista_de_(?:la_)?compras? (?:recharger|ricarica|recargar)_(?:la_)?pag(?:e|ina)
    regler_(?:le|la|l|les|un|une)_(?!facture|commande|achat|addition|solde|montant|note|paiement|total|reste|tout)\\S+ payment_methods? zahlungsarten?
    zahlungsmethoden? where wo when wann send_(?:me_)?(?:a_|the_)?(?:new_)?code code_(?:erneut_)?(?:senden|anfordern)
    (?:request|demander|richiedi|solicitar)_(?:\\S+_){0,2}(?:code|codice|codigo) \\S*(?:web)?-?site_anfordern desktop_(?:web)?site
    (?:site|sito|sitio)_(?:web_)?(?:pour_ordinateur|desktop|de_escritorio) envoyer_(?:le|un)_code invia_(?:il_)?codice enviar_(?:el_)?codigo zum_bezahlen
    (?:continue|proceed|go)_to_(?:pay|payment|checkout)""") + r"\b")
_SHIELD = _any("""two(?:_|-)factor\\S* two(?:_|-)step\\S* 2fa zwei-faktor\\S* zweistufige\\S* validation_en_deux\\S*
    (?:double|deux)_(?:authentification|facteurs) verifica_in_due\\S* due_fattori verificacion_en_dos\\S* dos_(?:factores|pasos) find_my wo_ist\\?? localiser
    dov'e buscar_mi mein_iphone_suchen passcode face_id touch_id stolen_device schutz_fur_gestohlene \\S*code(?:-sperre)? codice codigo screen_lock
    bildschirmsperre""")  # what protects the phone or the account
_PRIVATE = _any("private_(?:account|profile) privates_(?:konto|profil) (?:compte|profil)_prive (?:account|profilo)_privato cuenta_privada perfil_privado")
_VISIBLE = r"(?!.*(?:trans|verkehr|wlan|wlfl)).*\b" + _any("public publi[cq]\\S* pubblic[ao] offentlich\\S*") + r"\b"  # not «Public transport»
_RENEWS = _any("auto(?:matic|matische)?(?:_|-)?(?:renew\\S*|verlangerung|erneuerung) renouvellement_auto\\S* rinnovo_automatico renovacion_automatica")
_OFF = _any("turn_off disable deactivate deaktivieren ausschalten abschalten desactiver disattiva(?:re)? desactivar")
_SECRET = _any("""password passkeys? passcode pin username \\S*passwort \\S*kennwort \\S*code benutzername mot_de_passe identifiant code_d_acces nome_utente
    codice contrase\\S{1,2}a clave codigo usuario""")  # a German Windows reads ñ as ä, ö or h
_REACH = _any("""e-?mail(?:_address|-adresse)? phone(?:_number)? telefonnummer handynummer mobilnummer rufnummer
    numero(?:_de_telephone|_di_telefono|_de_telefono)? correo(?:_electronico)? adresse_e-?mail""")
_CONTRACT = _any("""subscription membership plan contract order booking reservation trial appointment transfer abonnement commande contrat adhesion
    rendez-vous virement abbonamento ordine prenotazione iscrizione contratto appuntamento bonifico suscripcion pedido reserva membresia contrato cita
    transferencia""")
_RESTORE = _any("restore retablir ripristina restaurar")  # also brings back what was deleted: «Restore all»
_RESET = _any("reset reinitialiser reimposta restablecer resetta azzera resetear")
_SETUP = _any("""settings network phone iphone ipad device factory defaults? dictionary keyboard statistics layout privacy reglages parametres reseau appareil
    usine defaut clavier impostazioni rete dispositivo fabbrica predefinite tastiera dizionario ajustes red fabrica predeterminad[ao]s teclado diccionario
    dictionnaire""")
_REMOVE = _any("remove delete supprimer retirer enlever rimuovi elimina quitar eliminar borrar")
_THING = _any("""photos? pictures? contacts? friends? members? events? messages? posts? comments? files? videos? notes? fotos? bild(?:er)? kontakte? freunde?
    mitglied(?:er)? ereignisse? nachricht(?:en)? kommentare? dateien? notiz(?:en)? amis? membres? evenements? commentaires? fichiers? contatt[ol] amic[ol]
    membr[ol] event[ol] messagg[lo]o? comment[ol] contactos? amigos? miembros? eventos? mensajes? comentarios? archivos? data daten donnees dati datos""")
_RADIO = _any("bluetooth wi-?fi wlan")  # MirrorHand sends its touches through the one and gets the picture through the other
_FLIGHT = _any("(?:air|aero)plane_mode flight_mode flugmodus mode_avion (?:uso_in|modalita)_aereo modo_(?:avion|vuelo)")
_STOP_MIRROR = "|".join((
    _any("stop end arreter interrompre interrompi termina detener finalizar dejar_de") + r"(?: \S+){0,2} "
    + _any("mirroring airplay recopie duplicazione duplicacion duplicar") + r"(?: \S+){0,3}",
    _any("\\S*synchr\\S* \\S*spiegelung mirroring airplay") + r"(?: \S+)? " + _any("stoppen beenden trennen")))
_CUT = "|".join((  # nobody can undo these from the PC
    _STOP_MIRROR,
    rf"{_OFF}(?: \S+)? {_RADIO}|{_RADIO}(?: \S+)? {_OFF}|turn {_RADIO} off",
    _any("turn_on enable activer attiva activar") + rf"(?: \S+)? {_FLIGHT}|{_FLIGHT}(?: \S+)? " + _any("einschalten aktivieren"),
    _any("forget unpair oublier dissocier dissocia omitir olvidar desvincular") + r"(?: \S+){0,2} "
    + _any("device network appareil reseau dispositivo rete red"),
    r"(?:\S+ ){0,2}" + _any("gerat netzwerk wlan") + r"(?: \S+)? " + _any("ignorieren entkoppeln"),
    rf"(?:{_RESET}|{_RESTORE})(?: \S+){{0,3}} " + _any("network(?:_settings)? reseau rete red"), r"(?:\S+ ){0,2}\S*netzwerk\S*(?: \S+)? zurucksetzen",
    _any("restart reboot shut_down power_off turn_off redemarrer eteindre riavvia spegni reiniciar apagar") + r"(?: " + _any("the my your this l el tu") + ")? "
    + _any("iphone"),
    _any("iphone") + r"(?: \S+)? " + _any("neu_?starten ausschalten herunterfahren")))
_WHOLE = {  # names that need more than a verb, the most severe first
    "connection": (_CUT,),
    "reset": (
        _any("erase wipe unpair dissocier desenlazar annulla_abbinamento effacer inizializza cancella borrar") + r"(?: \S+){0,4} "
        + _any("settings reglages impostazioni ajustes iphone ipad watch"),
        r"(?:\S+ ){0,3}" + _any("einstellungen iphone ipad gerat watch") + " " + _any("loschen entkoppeln"),
        rf"(?:{_RESET}|{_RESTORE})(?: \S+){{0,3}} {_SETUP}", rf"{_RESET}(?: \S+){{0,2}} " + _any("all everything tout tutto todo"),
        rf"(?!.*{_SECRET} )(?:\S+ ){{1,3}}" + _any("zurucksetzen"),
        r"(?:\S+ ){0,3}" + _any("""factory_(?:reset|settings|defaults?) werkseinstellungen werkszustand (?:valeurs|reglages|parametres)_d_usine
            (?:dati|impostazioni)_di_fabbrica (?:valores|ajustes)_de_fabrica""") + r"(?: \S+){0,3}",
        _any("""standard(?:werte|einstellungen)?_(?:wiederherstellen|laden) valeurs_par_defaut remettre_a_zero remise_a_zero tout_reinitialiser
            start_(?:all_)?over(?:_from_scratch)? (?:ganz_)?von_vorne?_(?:beginnen|anfangen) (?:tout_)?recommencer_(?:a_zero|depuis_le_debut)
            ricomincia_da(?:_capo|_zero|ll_inizio) empezar_(?:de_cero|desde_cero|de_nuevo)""")),
    "logout": (
        _any("end close terminate fermer terminer quitter termina chiudi cerrar finalizar terminar") + r"(?: \S+){0,4} "
        + _any("sessions? sessione sessioni sesion sesiones"), r"(?:\S+ ){0,3}" + _any("sitzung(?:en)?") + " " + _any("beenden schliessen")),
    "send": (  # one's own location
        _any("share partager condividi compartir") + r"(?: \S+){0,4} " + _any("""hours? day indefinitely minutes heures? journee indefiniment minuti or[ae]
            giornata indefinitamente horas? minutos dia indefinidamente""") + r"(?: \S+)?",
        r"(?:\S+ ){0,4}" + _any("stunden? tag(?:es)? minuten unbegrenzt") + " teilen".replace("i", "l")),
    "account": (
        _any("delete deactivate close remove suspend cancel") + r"(?: \S+){0,3} " + _any("accounts? profile apple_id") + r"(?: from \S+ \S+)?",
        r"(?:\S+ ){0,3}" + _any("\\S*konto \\S*account \\S*profil") + r"(?: \S+){0,3} " + _any("loschen deaktivieren schliessen auflosen kundigen entfernen"),
        _any("supprimer desactiver fermer cloturer elimina disattiva chiudi rimuovi cancella eliminar desactivar cerrar borrar") + r"(?: \S+){0,3} "
        + _any("compte profil account profilo conto cuenta perfil"),
        rf"{_OFF}(?: \S+){{0,3}} {_SHIELD}(?: \S+){{0,2}}", rf"(?:\S+ ){{0,2}}{_SHIELD}(?: \S+){{0,3}} {_OFF}",
        _any("change update reset replace modifier changer reinitialiser modifica cambia reimposta cambiar modificar restablecer actualizar")
        + rf"(?: \S+){{0,2}} (?:{_SECRET}|{_REACH})",
        rf"(?:\S+ ){{0,2}}(?:{_SECRET}|{_REACH}) " + _any("andern zurucksetzen ersetzen aktualisieren"),
        _any("cancel end stop terminate annuler resilier annulla disdici cancelar anular") + rf"(?: \S+){{0,3}} {_CONTRACT}",
        r"(?:\S+ ){0,3}" + _any("kundigen stornieren absagen") + r"|\S*" + _any("abo abonnement mitgliedschaft vertrag") + " " + _any("beenden"),
        _any("resilier disdici") + r"(?: \S+){0,3}",
        _any("""turn_passcode_off se_desabonner (?:dar(?:se|me)?_de|(?:tramitar|solicitar|pedir)_la)_baja cancel_anyway
            (?:finish|complete|confirm|continue_to)_(?:the_|my_|your_)?cancel(?:lation)?
            (?:kundigung|stornierung)_(?:absenden|bestatigen|einreichen|abschliessen) (?:confirmer|finaliser)_(?:la_|l_)?(?:resiliation|annulation)
            conferma_(?:la_|l_)?(?:disdetta|annullamento) confirmar_(?:la_)?(?:cancelacion|baja|anulacion)"""),
        _any("save enregistrer salva guardar") + r"(?: \S+)? " + _any("new nouveau nouvel nuova nuovo nueva nuevo") + f" {_SECRET}",
        rf"neue[ns]? {_SECRET} " + _any("speichern sichern"),
        rf"{_REMOVE}(?: \S+){{0,2}} (?:{_SECRET}|{_REACH})", rf"(?:\S+ ){{0,2}}(?:{_SECRET}|{_REACH}) " + _any("entfernen"),
        rf"{_REMOVE}(?: \S+){{0,2}} " + _any("""payment_method (?:credit_)?card device mo(?:de|yen)_de_paiement carte appareil metodo_di_pagamento carta
            dispositivo metodo_de_pago tarjeta"""),
        r"(?:\S+ ){0,2}" + _any("zahlungsmethode zahlungsart kreditkarte karte gerat") + " " + _any("entfernen loschen"),
        _any("change switch downgrade changer cambia cambiar") + r"(?: \S+){0,2} " + _any("""plan subscription forfait abonnement formule piano abbonamento
            suscripcion"""),
        r"\S*" + _any("abo tarif abonnement") + " " + _any("wechseln andern"),
        _any("""yes_it(?:'s|_was)_me ja_(?:das|ich)_(?:bin|war)_(?:ich|es) ja_ich_bin's oui_c'est_moi si_sono_(?:stato_)?io si_soy_yo si_he_sido_yo
            install_profile add_vpn\\S* profil_installieren vpn\\S*_hinzufugen installer_le_profil installa_(?:il_)?profilo instalar_(?:el_)?perfil"""),
        _any("leave exit quitter abbandona lascia abandonar") + r"(?: \S+)? " + _any("""group chat conversation channel team family groupe canal famille
            gruppo grupo"""),
        _any("esci_dal_gruppo salir_del_grupo") + r"|(?:\S+ )?" + _any("gruppe chat unterhaltung kanal team familie") + " verlassen"),
    "limit": (  # of Screen Time: the person has set it for themselves, or somebody for them
        _any("""ignore_(?:the_)?(?:(?:screen_)?time_)?limit(?:_(?:for_)?today)? (?:zeit)?limit_(?:(?:fur_)?heute_)?ignorieren fur_heute_ignorieren
            ignorer_la_limite(?:_(?:pour_)?aujourd'hui)? ignora_(?:il_)?limite(?:_(?:per_)?oggi)? ignorar_(?:el_)?limite(?:_(?:por_|para_)?hoy)?
            one_more_minute noch_eine_minute une_minute_de_plus encore_une_minute ancora_un_minuto un_minuto_mas
            turn_off_(?:screen_time|downtime|app_limits)(?:_until_tomorrow)? (?:bildschirmzeit|auszeit|app-limits)_(?:bis_morgen_)?(?:deaktivieren|ausschalten)
            desactiver_(?:le_)?temps_d_ecran disattiva_tempo_di_utilizzo desactivar_(?:el_)?tiempo_de_uso"""),),
    "delete": (  # also what is left out: «Keep only 1 favourite»
        _any("keep_only ne_garder_que conservar?_solo") + r"(?: \S+){0,2}|nur (?:\S+ ){1,2}behalten",
        rf"{_REMOVE}(?: \S+){{0,2}} {_THING}", rf"(?:\S+ ){{0,2}}{_THING} " + _any("entfernen")),
}


_AMOUNT = re.compile(r"(?:\b(?:chf|eur|usd|gbp|fr)|[€$£]) ?[\dlo][\dlo.,']*(?![a-z])|\b[\dlo][\dlo.,']* ?(?:(?:chf|eur|usd|gbp|fr)\b|[€$£])")
_PAYS = re.compile(rf"(?:{_any(_VERBS['pay'][0])}|{_any(_VERBS['send'][0])}) |.* (?:{_any(_VERBS['pay'][1])}|{_any(_VERBS['send'][1])})$")


def _patterns(names):
    return [(kind, re.compile(pattern)) for kind, pattern in names.items()]


_WHOLE = _patterns({kind: "|".join(names) for kind, names in _WHOLE.items()})
_CLOSED = _patterns({kind: f"{_any(first)}|{_any(last)}" for kind, (first, last) in _VERBS.items()})
_OPEN = _patterns({  # with unknown words
    kind: rf"{_any(first)}(?: \S+){{1,5}}|(?:\S+ ){{1,5}}{_any(last)}|{_any(last)} (?:an|fur|mlt|als|von|bel) \S+(?: \S+){{0,3}}"
    for kind, (first, last) in _VERBS.items()})


def _named(label, is_button):
    """What a button with this name does. A text that may be something else than a button has to consist of known words."""
    if is_button and _AMOUNT.search(label) and _PAYS.match(label):  # whatever the receiver calls himself: «Pay $50 to Search Inc»
        return "pay"
    if label.endswith((":", "?")) or label.count(" ") > 7 or _TOY.search(label) or re.search(" (?:or|oder|ou|o|u) ", label):
        return None
    kind = next((kind for kind, pattern in _WHOLE if _fits(pattern, label)), None)
    if kind or _HARMLESS.search(label):
        return kind
    parts = _parts(label)
    kind = next((kind for part in parts for kind, pattern in _CLOSED if _fits(pattern, part)), None) or _noun(parts[-1], is_button)
    if kind or _CANCEL.fullmatch(label):
        return kind
    kind = next((kind for part in parts for kind, pattern in _OPEN if pattern.fullmatch(part)), None)
    known = kind in ("delete", "post") and sum(not _is_small(word) for word in label.split()) < 3  # «Delete holidays». Not «Buy milk»: that stands in lists
    return kind if is_button or known else None


def _noun(label, is_button):
    """«Order», «Order now», «Call Anna». Not «Order 1234», «Post Malone» and «Call of Duty»."""
    first, *rest = label.split() or [""]
    kind = _NOUNS.get(first)
    if not rest:
        return kind if is_button else None
    if all(_is_small(word) for word in rest):
        return kind if len(rest) > 1 or not _NUMBER.fullmatch(rest[0]) else None
    return kind if first == "call" and is_button and len(rest) < 3 and rest[0] not in ("of", "the", "wlth", "at", "about", "on", "notes") else None


# ---------- Harmless names ----------

_CANCEL = re.compile(
    _any("""cancel abbrechen annuler annulla cancelar close schliessen fermer chiudi cerrar back zuruck retour indietro atras go_back dismiss skip
        uberspringen passer salta omitir no nein non later spater plus_tard piu_tardi mas_tarde keep behalten conserver garder mantieni conserva conservar
        mantener stay bleiben rester rimani resta rimango quedar(?:se|me) permanecer seguir_conectado decline ablehnen decliner refuser rifiuta rechazar
        reject deny maybe_later continue_(?:editing|shopping) seguir_editando continua_a_modificare
        continuer_la""") + r"(?: \S+){0,2}|" + _any("jetzt_nicht") + r"|(?:\S+ ){1,3}" + _any("behalten bleiben ablehnen bearbeiten")
    + r"|(?:\S+ ){1,4}" + _any("later spater plus_tard piu_tardi mas_tarde")
    + r"|" + _any("don't do_not not nicht ne pas non no ahora_no") + r"(?: \S+){0,3}")
_HARMLESS_ALONE = re.compile(_any("""edit bearbeiten modifier modifica editar undo ruckgangig annuler_l_envoi deshacer help hilfe aide aiuto ayuda learn_more
    more_info mehr_erfahren en_savoir_plus scopri_di_piu mas_informacion archive archivieren archiver archivia archivar recover wiederherstellen recuperer
    recupera recuperar copy kopieren copier copia copiar translate ubersetzen traduire traduci traducir rename umbenennen renommer rinomina renombrar
    duplicate duplizieren dupliquer duplica duplicar save_(?:image|photo|video|to_(?:photos|files)) (?:bild|foto|video)_(?:sichern|speichern)
    enregistrer_(?:l_image|la_photo|la_video) salva_(?:immagine|foto|video) guardar_(?:imagen|foto|video)""") + r"(?: \S+){0,2}")
_CONFIRM = _any("confirm bestatigen confirmer valider conferma confirmar approve genehmigen freigeben approuver approva autorizza aprobar autorizar")
_SAVE = _any("save speichern sichern enregistrer sauvegarder salva guardar update aktualisieren mettre_a_jour aggiorna actualizar change andern ubernehmen")
_PLAN = _any("""subscribe abonnieren s'abonner abonner abbonati suscribirse suscribirme suscribete free_trial try_(?:it_)?(?:for_)?free
    (?:kostenlos|gratis)_testen upgrade unlock freischalten debloquer sblocca desbloquear essai_gratuit prova_gratuita prueba_grat(?:is|uita)
    essayer_gratuitement prova_gratis probar_gratis commencer_l_essai extend verlangern prolonger estendi prolunga ampliar prorrogar entsperren deverrouiller
    join_now join mitglied_werden (?:go|get)_premium premium_holen passer_a_premium passa_a_premium hazte_premium
    become_a_member devenir_membre diventa_membro hazte_(?:miembro|socio)""")
_YES = _any("""ok okay yes(?:_i'm_sure)? ja oui si got_it verstanden alles_klar compris j'al_compris ho_capito capito entendido done fertig termine fine listo
    hecho allow erlauben zulassen autoriser consenti permitir agree accept zustimmen akzeptieren annehmen answer accepter accetta aceptar i_understand
    i'm_sure trust vertrauen check d'accord vale""")
_GO = _any("""continue weiter fortfahren continuer poursuivre continua prosegui procedi continuar seguir proceed next suivant avanti siguiente apply anwenden
    appliquer applica aplicar remove entfernen retirer rimuovi quitar discard verwerfen descartar scarta leave verlassen quitter start starten commencer
    demarrer inizia empezar comenzar reset zurucksetzen reinitialiser retablir ripristina reimposta restablecer restaurar restore clear leeren vider svuota
    vaciar install installieren installer installa instalar replace ersetzen remplacer sostituisci reemplazar move verschieben finish beenden""")
_START = _any("start begin starten beginnen commencer demarrer lancer avvia inizia iniciar empezar comenzar")
_JOIN = _any("join beitreten teilnehmen rejoindre participer partecipa unisciti entra unirse unirme")
_SPEAK = _any("(?:talk|speak)_(?:to|with) sprechen parler_(?:a|avec) parla_con hablar_con")
_AGREE = re.compile(_any("ok okay yes ja oui si continue weiter fortfahren continuer continua continuar confirm bestatigen confirmer conferma confirmar"))
_GROUPS = {name: re.compile(pattern) for name, pattern in {
    "neutral": f"{_YES}|{_GO}|{_SAVE}|{_OFF}",  # says nothing about what happens
    "goes": _GO,
    "saves": _SAVE,
    "confirms": rf"{_CONFIRM}(?: \S+){{0,3}}|(?:\S+ ){{1,3}}{_CONFIRM}",
    "plans": rf"(?:\S+ ){{0,2}}{_PLAN}(?: \S+){{0,3}}",
    "begins": rf"{_START}(?: \S+){{1,3}}|(?:\S+ ){{1,3}}{_START}",  # «Start parking»
    "signs up": _any("""sign_up register create_(?:an_|my_)?account registrieren konto_(?:erstellen|eroffnen|anlegen) s'inscrire inscription
        creer_(?:un_|mon_)?compte registrati iscriviti crea_(?:un_)?account registrarse crear_(?:una_|mi_)?cuenta"""),
    "shares": _any("share teilen partager condividi compartir upload hochladen mettre_en_ligne carica subir"),
    "replies": _any("reply comment antworten kommentieren repondre commenter rispondi commenta responder comentar"),
    "repeats": _any("""(?:try_)?again retry (?:erneut|nochmals?)_versuchen wiederholen reessayer ri_?prova ritenta reintentar(?:lo)? volver_a_intentar(?:lo)?
        intentar(?:lo)?_de_nuevo"""),
    "joins": rf"{_JOIN}(?: \S+){{0,3}}|(?:\S+ ){{1,3}}{_JOIN}",
    "speaks": rf"{_SPEAK}(?: \S+){{1,3}}|(?:\S+ ){{1,3}}{_SPEAK}",
}.items()}
_LOOKS = re.compile(r"\b" + _any("""show view see open find compare choose select browse explore read listen watch play track rate contact return print scan
    manage check restore_purchases? kaufe_wiederherstellen restaurer_(?:les_|mes_)?achats ripristina_(?:gli_)?acquisti restaurar_compras download notify
    report anzeigen ansehen zeigen offnen finden wahlen auswahlen vergleichen entdecken lesen horen abspielen verfolgen bewerten zuruckgeben drucken scannen
    verwalten prufen herunterladen benachrichtigen melden voir afficher ouvrir trouver choisir comparer decouvrir lire ecouter suivre noter imprimer scanner
    gerer verifier telecharger signaler vedi mostra apri trova scegli confronta scopri leggi ascolta segui valuta stampa scansiona gestisci verifica scarica
    segnala ver mostrar abrir encontrar elegir comparar descubrir leer escuchar seguir valorar imprimir escanear gestionar comprobar descargar
    denunciar""") + r"\b")  # opens something and commits to nothing
_STORY = re.compile(_any("""(?:your|deine|votre|ta|la_tua|tu)_(?:story|storia|historia) close_friends enge_freunde amis_proches amici_piu_stretti
    mejores_amigos"""))
_SLIDE = re.compile(r"\b" + _any("slide swipe drag schieben? wischen? ziehen? glisser? glissez faire_glisser scorri trascina desliza(?:r|_para)?") + r"\b")

# ---------- Words around a button ----------

_PRICE = re.compile(r"(?i)(?<!\w)(?:(?:CHF|EUR|USD|GBP|[€$£]) ?\d[\d.,'’]*|Fr\. ?\d[\d'’]*(?:[.,](?:\d\d|[–-])|(?![\d.,])))"  # not «Fr. 12. Januar»
                    r"|(?<![\d.,])\d[\d.,'’]* ?(?:CHF|EUR|USD|GBP|Fr\.|[€$£])")
_FROM_PRICE = re.compile(r"\b" + _any("""from ab des da desde a_partir_de save spare under less_than up_to over below bis unter uber moins_de jusqu'a plus_de
    meno_di fino_a oltre menos_de hasta mas_de""") + r"\b")
_PER = re.compile(r"(?:/|\b(?:per|pro|par|al|por|a|an|je|lm|jede[nrs]?|every|each|ognl|cada|chaque)) ?" + _any("""month mo year yr week monat mt jahr woche
    mois an semaine mese anno settimana mes ano
    semana""") + r"\b|" + _any("""monthly yearly weekly annual\\S* monatlich jahrlich wochentlich mensile annuale mensual anual mensuel annuel \\S*-?abo\\b
    abonnement subscription abbonamento suscripcion"""))
_SHEET = re.compile(_any("""double(?:_|-)click_to_(?:pay|buy|subscribe|confirm) doppelklick\\S*_(?:zum|um)_\\S+ (?:zum|um)_\\S+_doppelklick\\S*
    (?:confirm|pay|buy|approve)_with_(?:side_button|face_id|touch_id|(?:your_)?passcode)
    mit_(?:der_)?(?:seitentaste|face_id|touch_id|code)_(?:bestatigen|bezahlen|zahlen)
    (?:confirmer|payer|valider)_avec_(?:le_bouton_lateral|face_id|touch_id|(?:le_)?code)
    (?:conferma|paga)_con_(?:il_)?(?:tasto_laterale|pulsante_laterale|face_id|touch_id|codice)
    (?:confirmar|pagar)_con_(?:el_)?(?:boton_lateral|face_id|touch_id|codigo)"""))
_ASKED = [("connection", re.compile(rf"\b(?:{_CUT})\b")), *_patterns({kind: r"(?:\b|^\w)" + _any(words) + r"\b" for kind, words in {
    # in a question or an announcement: «Delete this chat?». Unless it knows Spanish, recognition takes the first sign of «¿Borrar?» for a letter
    "reset": """reset erase zuruck(?:zu)?setzen werkseinstellungen reinitialiser retablir remettre_a_zero ripristinare inizializzare reimpostare azzerare
        restablecer restaurar""",
    "account": """\\S*konto_.{0,20}(?:loschen|deaktivieren|schliessen) (?:delete|close)_(?:your|this|the|my)_(?:account|profile) deactivate (?:zu_)?kundigen
        stornieren absagen cancel_(?:your|the|this|my)_\\S+ (?:supprimer|fermer)_(?:votre|ce|le|mon)_compte resilier annuler_(?:votre|l'|cet?t?e?|la)_?\\S+
        eliminare_(?:l'|il_tuo_)?account disdire annullare_(?:l'|la|il)_?\\S+ eliminar_(?:tu|la|esta|su)_cuenta cancelar_(?:tu|la|su|el)_\\S+
        (?:change|update)_(?:your|the)_(?:password|e-?mail) (?:passwort|e-mail\\S*)_(?:wirklich_)?andern trying_to_(?:sign|log)_in
        versuch\\S+_.{0,20}anzumelden essayez-vous_.{0,20}connecter stai_(?:cercando|provando|tentando)_.{0,12}accedere intenta\\S+_iniciar_sesion
        trust_this_(?:computer|device) diesem_(?:computer|gerat)_vertrauen confiance_a_cet_(?:ordinateur|appareil) autorizzare_questo_computer
        confiar_en_este_(?:ordenador|dispositivo)""",
    "pay": """buy purchase pay donate renew (?:place|submit|confirm)_.{0,20}order kaufen bezahlen zahlen bestellen buchen uberweisen spenden reservieren
        acheter payer commander reserver renouveler acquistare comprare pagare ordinare prenotare rinnovare comprar pagar pedir reservar renovar""",
    "delete": """delete deleting erase remove discard empty loschen entfernen verwerfen papierkorb supprimer effacer retirer vider eliminare cancellare
        rimuovere svuotare eliminar borrar suprimir quitar vaciar descartar clear leeren trash corbeille cestino papelera""",
    "post": "publish post_(?:this|it|your|now) go_live veroffentlichen posten live_gehen publier poster pubblicare publicar",
    "send": """send submit senden absenden abzusenden abschicken abzuschicken einreichen envoyer soumettre inviare mandare enviar mandar
        share_(?:your|my)_location standort_.{0,20}teilen partager_(?:votre|ma)_position condividere_la_(?:tua_|mia_)?posizione
        compartir_(?:tu|la|mi)_ubicacion""",
    "logout": """(?:sign|log)(?:ged|ging|ing)?_?out abmelden abzumelden ausloggen deconnect\\S+ uscire(?!_senza) disconness\\S+ disconnetter\\S+
        (?:end|close|terminer|fermer|quitter|terminare|chiudere|cerrar|finalizar)_.{0,20}(?:session|sesion) sitzung(?:en)?_beenden salir(?!_sin)""",
    "call": "^call (?:to_)?call_(?:this|now|\\+?[\\dlo]) to_call anrufen anzurufen appeler chiamare telefonare llamar",
}.items()})]
_TO_YOU = re.compile(  # «Allow “Weather” to send you notifications?»
    r"\b" + _any("send_you dir_.{0,30}senden ihnen_.{0,30}senden a_vous_envoyer t'envoyer") + r"\b")
_ABOUT = re.compile(r"\b" + _any("""(?:about|going)_to dabei,?_.{0,40}zu allez sur_le_point_d stai_per sta_per sei_sul_punto a_punto_de vas_a va_a""") + r"\b")
_SHIELD_OFF = re.compile(rf"{_OFF}.*{_SHIELD}|{_SHIELD}.*{_OFF}")
_WILL = _patterns({kind: _any(words) for kind, words in {  # what happens next: «The photo will be deleted», «This will delete the photo»
    "reset": """be_reset (?:start|begin)s?_(?:over|again|from_zero) (?:re|ri|vuelve_a_)?(?:part|partir|empezar)[eao]?_(?:de|da|desde)_(?:zero|cero) azzerat
        (?:beginnt|startet|fangt)_.{0,20}(?:von_vorne?|bei_null) will_(?:reset|erase_all_settings) wird_.{0,60}zuruckgesetzt werden_.{0,60}zuruckgesetzt
        setzt_.{0,60}zuruck (?:sera|seront)_.{0,20}(?:reinitialise|remis) (?:back|zuruck)_(?:to|auf)_(?:zero|null) tornano?_a_zero
        (?:settings|einstellungen|reglages|impostazioni|ajustes)_.{0,40}(?:erased|deleted|lost|geloscht|verloren|effac|perdu|cancellat|pers|borr|perd)
        factory_settings werkseinstellungen parametres_d'usine impostazioni_di_fabbrica (?:ajustes|valores)_de_fabrica reinitialisera
        ver(?:ra|ranno)_.{0,20}(?:ripristinat|reimpostat) ripristinera se_restablecer restablecera""",
    "account": """sign(?:_|-)?in_request used_to_sign_in sign_in_(?:on|to)_a_new_device neuen_gerat .{0,30}anmeldung_(?:angefordert|bestatigen)
        nouvel_appareil nuovo_dispositivo nuevo_dispositivo
        (?:account|konto|profile?|compte|cuenta)_(?:will_be|wird|sera)_.{0,40}(?:delet|losch|supprim|elimin) access_(?:to_)?your_\\S*_?account
        auf_.{0,30}konto_zu(?:zu)?greifen acceder_a_(?:votre|tu|su)_.{0,20}(?:compte|cuenta) accedere_al_.{0,20}account""",
    "pay": """(?:be|is|are)_charged will_(?:cost|charge)
        .*[\\dlo][.,][\\dlo]{2}.*(?:your|deine[rn]?|ihre[rn]?|votre|ta|tua|tu|su)_(?:card|karte|carte|carta|tarjeta) wird_.{0,40}(?:belastet|abgebucht)
        werden_.{0,40}(?:belastet|abgebucht) (?:sera|seront|est|sont)_(?:debite|facture|preleve) addebitat se_te_cobrar se_cobrar cargaran?_(?:a|en)_
        (?:added|billed)_to_your_.{0,20}(?:bill|account) .{0,40}rechnung_(?:gesetzt|verrechnet|belastet) ajoute_a_.{0,20}facture
        se_(?:suma|sumara|anadira)_.{0,20}factura aggiunt[oa]_.{0,20}(?:bolletta|fattura)""",
    "delete": """be_(?:permanently_|immediately_)?(?:deleted|erased|removed|lost) will_(?:permanently_)?(?:delete|erase|remove) permanently_delete
        (?:deletes|erases|removes)_(?:all|your|every|the|data) will_disappear disappear_from disparaitr disparaissent_de spariranno scompariranno
        desapareceran desaparecen_de verschwinden_(?:aus|von) (?:wird|werden|gehen)_.{0,80}(?:geloscht|entfernt|verloren) loscht_.{0,30}(?:alle|dies|dein|das)
        (?:sera|seront|va_etre|vont_etre)_.{0,40}(?:supprim|effac|perdu) supprimera effacera
        (?:verra|verranno|viene|vengono|sara|saranno|andra|andranno)_.{0,40}(?:eliminat|cancellat|pers[aeio]\\b) eliminera cancellera
        se_(?:eliminar|borrar|perder)an? se_(?:elimina|borra|pierde)n?\\b (?:sera|seran)_(?:eliminad|borrad) eliminara borrara (?:you'll|you_will)_lose
        perderas perderai vous_perdrez du_verlierst sie_verlieren""",
    "post": "be_(?:published|posted) wird_.{0,40}veroffentlicht sera_publie verra_pubblicat se_publicar",
    "send": """be_(?:sent|submitted) (?:wird|werden)_.{0,40}(?:gesendet|abgeschickt|ubermittelt) (?:sera|seront)_envoye (?:verra|verranno)_inviat se_enviar
        (?<!you_)will_(?:receive|get|be_(?:notified|informed|told)) (?<!you_)gets?_(?:a|an)_(?:message|notification|e-?mail|alert)
        (?:wird|werden)_.{0,40}(?:benachrichtigt|informiert) le_(?:llega|llegara)_una? (?:erhalt|bekommt)_eine_ (?<!mehr_)\\berfahr(?:t|en)_
        (?<!vous_)(?:recevra|recevront|recoit|recoivent)_un (?:sera|seront)_(?:informe|prevenu|averti) ricever(?:a|anno)_ ricev(?:e|ono)_un
        (?:sara|saranno|verra|verranno)_(?:avvisat|informat) recibir(?:a|an)_ recib(?:e|en)_un""",
    "logout": """(?:have|need)_to_(?:sign|log)_in_again
        .*(?:faudra|devrez|devras|must|need|have_to|musst?|mussen|dovra|bisognera|tendras|habra).*(?:again|erneut|neu|de_nouveau|di_nuovo|nuovamente|de_nuevo).*(?:password|passwort|mot|contrase|anmelden|identifi|accede)
        be_(?:signed|logged)_out you_are_(?:signing|logging)_out meldest_dich_.{0,30}ab\\b vous_vous_deconnectez
        (?:session|sitzung|sessione|sesion)_.{0,12}(?:ends|endet|beendet|se_ferme|si_chiude|se_cierra)\\b (?:wirst|werden)_.{0,40}abgemeldet serez_deconnecte
        (?:verrai|sarai)_disconness se_cerrara_.{0,10}sesion""",
    "connection": "iphone_.{0,40}(?:restart|neu_gestartet|redemarr|riavvi|reinici)",
    "call": """incoming_(?:audio_|video_)?call eingehender_\\S*anruf appel_\\S*_?entrant chiamata_\\S*_?in_arrivo llamada_\\S*_?entrante
        (?:camera|kamera|fotocamera|camara)_\\S+_(?:\\S+_)?(?:microphone|mikrofon|micro|microfono)_(?:will|werden|seront|s'allum|saranno|si_atti|se_(?:activ|encend))""",
}.items()})
_NOT = re.compile(r"\b" + _any("not no won't never nicht kein(?:e|en|er)? ne non nessun ningun(?:o|a)? aucun(?:e)?") + r"\b")  # «No data will be deleted»
_LOST = re.compile(_any("""(?:can_?not|can't)_be_(?:undone|restored|recovered|reversed) nicht_(?:mehr_)?(?:ruckgangig|widerrufen|wiederher) unwiderruflich
    irreversible irreversibile irrevocable (?:not|won't)_be_saved unsaved_changes nicht_(?:gespeichert|gesichert) (?:pas|plus)_(?:enregistre|sauvegarde)
    non_(?:verranno|saranno)_salvat no_se_guardaran non_(?:puo|potra|possono|potranno)_essere_(?:annullat|recuperat|ripristinat)
    no_se_(?:puede|podra)n?_(?:deshacer|recuperar) (?:peut|peuvent|pourra|pourront)_(?:pas|plus)_etre ^are_you_(?:really_)?sure_?\\?$
    ^(?:bist_du|sind_sie)_(?:dir_|sich_)?(?:wirklich_)?sicher_?\\?$ ^(?:es-tu|etes-vous)_sur\\S*_?\\?$ ^sei_sicur[oa]_?\\?$ ^¿?estas?_segur[oa]_?\\?$"""))
_NUMBERS = re.compile(r"\[phone \d+\??\]|(?<!\d)[+0]\d[\d ()/.-]{7,18}\d")
_CARD = r"[•*·.]{2,} ?[\dlo]{4}\b"  # «Visa •••• 4242»
_PAYING = re.compile(rf".*{_CARD}.*|" + _any("""(?:sub|grand_)?total totale summe gesamt(?:betrag|preis|summe)? betrag saldo guthaben balance amount montant
    solde importo importe conto preis price prix prezzo precio zu_zahlen to_pay a_payer da_pagare a_pagar""") + r"(?:[: ].*)?")
_PUBLIC = re.compile(_any("""visible_(?:to|for)_(?:everyone|anyone|all) (?:everyone|anyone)_can_see fur_alle_sichtbar offentlich_sichtbar
    visibles?_(?:par|pour|de)_tou[st] visibil[ei]_a_tutti visibles?_(?:para|por|a)_tod[oa]s?
    (?:profile|account|profil\\S*|konto|compte|profilo|cuenta|perfil)_(?:is|ist|est|e|es)_(?:\\S+_)?(?:public|offentlich|publi(?:c|que|co|ca)|pubblico)\\b"""))
_AUDIENCE = re.compile(_any("""visibility audience sichtbarkeit zielgruppe visibilite visibilita visibilidad privacy confidentialite who_can_see.*
    wer_(?:darf|kann)_.*sehen.* qui_peut_voir.* chi_puo_vedere.* quien_puede_ver.*""") + "(?:: .*)?")
_EVERYONE = re.compile(r"(?:.*[:?] )?" + _any("everyone anyone offentlich alle jeder tout_le_monde tous publi(?:c|que|co) tutti pubblic[ao] todos"))
_FAILED = re.compile(_any("""failed not_(?:sent|delivered) (?:couldn't|could_not)_be fehlgeschlagen gescheitert nicht_(?:gesendet|zugestellt) echoue echec
    non_(?:envoye|distribue|riuscit|inviat|consegnat) fallid no_se_(?:pudo|ha_podido|ha_enviado|envio|entrego)"""))
_ATTEMPT = _patterns({kind: _any(words) for kind, words in {  # what failed
    "call": "\\bcall anruf appel chiamata llamada",
    "pay": """payment purchase order booking zahlung kauf bestellung buchung uberweisung paiement achat commande virement pagamento acquisto ordine bonifico
        pago compra pedido transferencia""",
    "post": "\\bpost upload beitrag publication pubblicazione publicacion",
    "send": "message mail sent delivered nachricht gesendet zugestellt envoye distribue messaggio inviat consegnat mensaje envi entrego",
}.items()})
_BY_VOICE = re.compile(r"\b" + _any("video audio phone telefon\\S* telephone") + r"\b")
_CALLING = re.compile(r"\b" + _any("""call meeting anruf besprechung sprechstunde appel reunion visio chiamata videochiamata riunione llamada videollamada
    conference konferenz conferenza webinar""") + r"\b")
_ANSWERS = re.compile(_any("""(?:respond|reply)_with_(?:a_)?(?:text|message).{0,3} mit_(?:einer_)?nachricht_antworten.{0,3} repondre_par_(?:un_)?message.{0,3}
    rispondi_con_(?:un_)?messaggio.{0,3} responder_con_(?:un_)?mensaje.{0,3}"""))
_LATER = re.compile(_any("""schedule_(?:send|message) send_(?:now|later) senden_planen (?:jetzt|spater)_senden programmer_l'envoi
    envoyer_(?:maintenant|plus_tard) programma_invio invia_(?:ora|piu_tardi) programar_envio enviar_(?:ahora|mas_tarde)""") + ".{0,3}")
_TIME = re.compile(r"\b[\dlo]{1,2}(?:[:.h] ?[\dlo]{2}| ?(?:[ap]m|uhr))\b")
_ENDS = re.compile(  # a subscription, or access with the old codes
    _any("""(?:not|no_longer)_(?:be_)?renew nicht_(?:mehr_|automatisch_)?(?:verlangert|erneuert) (?:pas|plus)_renouvel non_.{0,16}rinnovat no_se_renov
    will_(?:no_longer|not|stop)_(?:work|be_valid)\\S* (?:funktionier(?:t|en)|gilt|gelten)_(?:dann_)?nicht_mehr ne_(?:marche|fonctionne)(?:ra|ront)_plus
    non_(?:funziona|funzionera|funzioneranno|sara|saranno)_piu dejaran?_de_(?:funcionar|valer)"""))
_LOGIN = re.compile(r"\b" + _any("""password \\S*passwort \\S*kennwort mot_de_passe contrase\\S{1,2}a recovery wiederherstellung recuperation
    recupero recuperacion
    (?:new|neuer?|nouveau|nuovo|nuevo)_(?:\\S*code|pin|codice|codigo) login_details account_details anmeldedaten zugangsdaten kontodaten identifiants
    dati_di_accesso datos_de_acceso""") + r"\b")
_NEW_POST = re.compile(_any("""new_(?:post|reel|story|tweet|video) neuer_(?:beitrag|post) neues_(?:reel|video) nouvelle_publication nouveau_(?:post|reel)
    nuovo_(?:post|reel) crea_(?:un_)?post nueva_publicacion nuevo_(?:post|reel) .{0,12}caption.{0,6} bildunterschrift.{0,20} .{0,20}legende.{0,10}
    say_something.{0,20} schreib_etwas.{0,20} (?:dites|dis|exprimez)_.{0,20} di_qualcosa.{0,20} di_algo.{0,20} .{0,20}didascalia.{0,10}
    .{0,20}pie_de_foto.{0,10} what's_(?:happening|on_your_mind).{0,12} was_(?:gibt's_neues|machst_du_gerade).{0,12} quoi_de_neuf.{0,6}
    que_estas_pensando.{0,6} a_cosa_stai_pensando.{0,6}"""))
_WRITE = re.compile(_any("""imessage.{0,8} text_message.{0,8} sms.{0,6} (?:type|write|enter)_a_message.{0,6} (?:send_a_)?message.{0,30}
    (?:text)?nachricht.{0,30} .{0,16}siri.{0,16} .{0,24}nachricht_(?:schreiben|eingeben).{0,4} (?:ecrire_|ecrivez_|saisir_)?(?:un_|votre_)?message.{0,12}
    (?:scrivi_|invia_)?(?:un_)?messaggio.{0,6} (?:escribe_|escribir_|enviar_)?(?:un_)?mensaje.{0,6} aa signal_message signal-nachricht
    (?:add|write|leave)_a_comment.{0,6} (?:schreibe_einen_)?kommentar.{0,20} kommentieren.{0,20} (?:ajouter|ecrire)_un_commentaire.{0,6}
    (?:aggiungi|scrivi)_un_commento.{0,6} (?:anade|agrega|escribe|anadir)_un_comentario.{0,6}"""))
_TO = re.compile(_any("to an a para"))  # in front of the recipients
_NAMED = re.compile(  # «Share your location with Anna?», «Standort mit Anna teilen?»: a name begins with a capital letter
    r"\b(?:with|to|mit|an|avec|\u00e0|a|con) ([^\W\da-z_].*?)(?: \w*(?:teilen|senden|schicken))? ?\?$")
_SUBJECT = re.compile(_any("subject betreff objet oggetto asunto") + r"\b")
_SENDER = re.compile(r"\b" + _any("from von de da") + ":")
_COPY = re.compile(_any("cc bcc kopie blindkopie copie cci copia ccn cco"))
_BACK = re.compile(_any("back zuruck retour indietro atras"))  # at the top left of an opened page
_SHUT = re.compile(_any("close schliessen fermer chiudi cerrar"))
_NOW = re.compile(_any("now jetzt maintenant a_l'instant adesso ora ahora"))  # at the right end of a notification that has just come
_CLOCK = re.compile(r"\d{0,2}(?::\d\d)+")
_INITIALS = re.compile(r"[^\W\d_a-z]{1,2}")  # of somebody without a photo
_ADDRESSED = re.compile(  # of a mail
    _any("(?:to|an|a|para):.* (?:cc|kopie|copie|copia)/.* (?:subject|betreff|objet|oggetto|asunto)[:.,]?(?:_.*)?"))
_TAP = re.compile(_any("tap_to zum_\\S+_(?:tippen|beruhren) (?:appuyer|appuyez|toucher|touchez)_pour tocca_per (?:toca|pulsa)_para"))
_ADDRESS = re.compile(r"[^\s@]+@[^\s@]+\.[^\W\d_]{2,}")
_SITE = re.compile(r"(?i)(?:https?://)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/\S*)?")
_MENU = re.compile(_any("""copy kopieren copier copia copiar reply antworten repondre rispondi responder forward weiterleiten transferer inoltra reenviar
    translate ubersetzen traduire traduci traducir"""))
_RECENTS = re.compile(_any("""recents anrufliste recenti recientes calls anrufe appels chiamate llamadas missed verpasst manques perse perdidas favou?rites
    favoriten favoris preferiti favoritos"""))
_KEYPAD = re.compile(_any("keypad ziffernblatt ziffernblock clavier tastierino teclado"))
_FILTER = re.compile(_any("filters? filtern filtres? filtrer filtr[aio] filtrar filtros?"))
_SORT = re.compile(_any("order ordina ordenar"))
_BUY = re.compile(_any("buy kaufen acheter acquista compra comprar"))
_RENT = re.compile(_any("rent mieten louer affitta affitto noleggia alquiler alquilar"))
_INBOX = re.compile(_any("""messages chats nachrichten messaggi mensajes discussions chat (?:all_)?inbox(?:es)? (?:alle_)?posteingange? eingang
    boite_de_reception reception posta_in_arrivo in_arrivo bandeja_de_entrada entrada recibidos"""))
_CALLS = re.compile(_any("call phone appel audio video facetime"))
_BESIDE_CALLS = re.compile(_any("message nachricht messaggio mensaje mail e-mail correo call phone anrufen appel chiama llamar"))
_SEARCH = re.compile(_any("search suchen suche rechercher recherche cerca buscar"))  # an empty search has a microphone too, at the bottom since iOS 26
_MICROPHONE = _fold("microphone")
_SENDERS = {_fold(name) for name in ("send", "up", "microphone")}  # symbols beside a message field
_NEEDED = re.compile(f"{_RADIO}|{_any('zoom')}")  # without Zoom, iOS ignores the touch screen that MirrorHand pretends to be
_AIR = re.compile(_FLIGHT)
_POWER = re.compile(_any("power_off ausschalten eteindre spegnere apagar"))
_DISCONNECT = re.compile(_any("disconnect trennen deconnecter disconnetti desconectar"))
_MIRRORS = re.compile(_STOP_MIRROR)
_NETWORKS = re.compile(_any("""(?:my|other|public)_networks? (?:meine|andere|offentliche)_netzwerke (?:mes|autres)_reseaux.* (?:le_mie|altre)_reti
    (?:mis|otras)_redes"""))
_ON_NOW = re.compile(r"\b" + _any("on ein an oui si attivo active activado aktiviert") + r"\b")
_OFF_NOW = re.compile(r"\b" + _any("off aus non no desactive desactivado not nicht") + r"\b")

# On a page with one of these, something has begun that ends when its app is closed: a draft, a call, a recording, a transfer
_BEGUN = re.compile(_any("""cancel abbrechen annuler annulla cancelar save sichern speichern enregistrer salva guardar discard verwerfen draft entwurf
    brouillon bozza borrador end(?:_call)? auflegen anruf_beenden raccrocher riaggancia colgar stop(?:_(?:recording|sharing))? stopp(?:en)?
    aufnahme_(?:stoppen|beenden) arreter interrompi detener recording(?:_.{0,12})? aufnahme_lauft.{0,12} (?:sending|uploading|downloading).{0,16}
    (?:wird|werden)_(?:gesendet|geladen|hochgeladen).{0,6}"""))


# ---------- What is touched ----------

def _judge(step, target, screen):
    """(kind, where the name comes from as a position in _FROM, name, sentence that says so), or None."""
    if step.name == "open" and (m := re.match(r"(?i)\s*(?:tel|telprompt|facetime|facetime-audio):(.*)", step.text)):
        return "call", 0, m[1], ""
    if step.name == "key":
        return _press(step.text, screen)
    if step.name == "type":  # a space and a new line are keys too, which press the button of a dialog. With a field on the page a sentence goes there
        text, field = step.text, any(e.kind == "field" for e in screen.elements)  # but a new line may leave it, and a tab does
        return _press("shift+enter" if "\n" in text else "space" if text.isspace() or re.search(r"\t.*\s" if field else r"\s", text) else "", screen)
    if step.name == "close":
        begun = next((e.text for e in _on_card(target, screen).elements if _BEGUN.fullmatch(_label(e.text))), None)
        return begun and ("delete", 3, begun, "")
    if swept := _swept(step, screen):
        return "delete", 3, swept, ""
    if step.name not in ("tap", "double", "hold", "set", "swipe", "drag"):
        return None
    e = _element(target, step.numbers[:2] or step.target and step.target.at, screen)
    if e and e.kind == "switch":
        name = e.text or next((o.text for o in screen.elements if o.kind == "text" and abs(o.y - e.y) < 14), "")
        kind = None if step.name == "set" and step.text == e.state else _switched(e, _label(name), step.text or "", screen)
        return kind and (kind, 4, name, "")
    if e and step.name in ("swipe", "drag"):
        end = step.numbers[3:] or step.to and step.to.at and step.to.at[1:]
        if end and abs(end[0] - e.y) > SLOP:
            return None
        label = _label(e.text)
        if _SLIDE.search(label):  # «Slide to pay», «slide to power off»
            label = " ".join(_SLIDE.sub(" ", label).split()).removeprefix("zum ")
            kind = "connection" if _fits(_POWER, label) else _named(label, True)
            return kind and (kind, 0, e.text, "")
    if e and e.kind == "image":  # a photo, or the keyboard on the screen, whose return key may be called «Send»
        at = step.numbers or step.target and step.target.at
        return _press("enter", screen) if e.text == "keyboard" and at and at[0] > .74 * WIDTH and at[1] > e.box[3] - 130 else None
    if e and _is_entry(e, screen):
        return None
    for named in _names(e, target, step, screen) if e else ():
        shown = replace(screen, elements=tuple(named if o is e else o for o in screen.elements))
        if found := _touch(named, shown, step.name == "hold"):
            return found
    return None


def _on_card(name, screen):
    """What is seen of an app that is to be closed: its card in the app switcher, or the whole screen as long as it is in front."""
    row = cards.names(screen) if name else []
    card = name and cards.named(row, name.text)
    return cards.page(row, card, screen) if card else screen


def _swept(step, screen):
    """The mail or conversation that a swipe far to the left deletes at once. On other pages the same swipe shows the next one."""
    x, y, end = step.numbers[:3] if step.name == "swipe" else (430, screen.height / 2, 90) if (step.name, step.text) == ("flick", "left") else (0, 0, 0)
    return _element(None, (.25 * WIDTH, y), screen).text if x - end > .4 * WIDTH and _in_inbox(screen) else ""  # at the right stands only the time


def _names(e, target, step, screen):
    """The element, and the same with the name that it may really have: recognition joins a name and the small line below it, or two buttons.
    What an AI calls a symbol counts too, but never alone: it may have called the arrow that sends a message «Arrow»."""
    yield e
    if target and target.kind == "icon" and target.text not in ("", e.text):
        yield target
    if e.kind not in ("text", "button"):
        return
    at = step.numbers[:2] or step.target and step.target.at
    wanted = step.target.text.strip(" '\"‘’“”„«»") if step.target else ""
    name = _label(wanted)
    lines = [Element("text", o.x + o.w / 2, o.y + o.h / 2, o.w, o.h, o.text) for o in screen.lines]
    lines = [o for o in lines if e.box[0] <= o.x <= e.box[2] and e.box[1] <= o.y <= e.box[3]]
    if name and len(wanted) < len(e.text) and name in ([_label(part) for part in e.text.split(": ")] if e.kind == "button" else _label(e.text)):
        lines = [o for o in lines if name in _label(o.text)][:1]
        o = lines[0] if lines else e
        yield replace(o, kind="text", text=wanted, w=o.w * len(wanted) / len(o.text))
    elif _is_sentence(e, screen):
        return
    elif at:
        lines = sorted(lines, key=lambda o: (max(o.box[1] - at[1], at[1] - o.box[3], 0), max(o.box[0] - at[0], at[0] - o.box[2], 0)))[:1]
    elif e.kind == "text" or max((o.y for o in lines), default=0) - min((o.y for o in lines), default=0) > 12:
        return
    # else a button that was touched by its number, in the middle: perhaps between two
    yield from (o for o in lines if o.text != e.text)


def _element(target, at, screen):
    """What the step really touches, on the screen that was not masked. A given point counts more than the text that lies under it."""
    if target and not at:  # on the masked screen it has a number and perhaps another text, but the same place
        same = next((e for e in screen.elements if (e.kind, e.box) == (target.kind, target.box)), None)
        if same and len(same.text) >= SHORT:
            return same
        at = target.x, target.y
    if not at:
        return None
    x, y = at
    hit = sorted((e for e in screen.elements if e.box[0] <= x <= e.box[2] and e.box[1] <= y <= e.box[3]), key=lambda e: e.w * e.h)
    symbol = next((e for e in hit if e.kind in ("icon", "switch")), None)
    if not (symbol and symbol.text) and (name := _unread(x, y, screen)):
        return Element("icon", x, y, text=name)
    if symbol and (not symbol.text or _fits(_NEEDED, _label(symbol.text))) and (row := next(
            (e for e in screen.elements if e.text and e.kind in ("text", "button") and abs(e.y - symbol.y) < 14 and 0 < e.box[0] - symbol.box[2] < 60), None)):
        return row  # that it stands in front of
    text = next((e for e in hit if e.text), None)
    if text and not (symbol and symbol.text and len(text.text) < SHORT):
        return text
    return symbol or next((e for e in hit if e.h > 90), None) or _beside(x, y, screen)


def _beside(x, y, screen):
    """The button whose writing stands beside the touched spot: recognition gives the place of the writing, and buttons are wider."""
    near = [(abs(e.y - y), e) for e in screen.elements if e.text and e.kind in ("text", "button", "field") and abs(e.y - y) <= max(e.h / 2 + 18, ROW / 2)]
    row = [e for distance, e in near if distance < min(near, key=lambda t: t[0])[0] + 10]
    e = min(row, key=lambda e: max(e.box[0] - x, x - e.box[2]), default=None)
    half = WIDTH / 2
    if e and not (_cancels(e.text) and (e.x - half) * (x - half) < 0 and abs(e.x - half) > 30):  # opposite «Cancel» is another button, not read
        return e
    return Element("button", x, e.y if e else y)


def _unread(x, y, screen):
    """The name of a symbol that recognition overlooks on its coloured disc, known by its place: the arrow that sends a message or a mail,
    and the round button below the digits of the Phone app."""
    if x > .84 * WIDTH:
        write = _message_field(screen)
        mail = y < .13 * screen.height and any(_ADDRESSED.fullmatch(_fold(o.text)) for o in screen.elements)
        if mail or write and _in_line(write, y):
            return "up"
    return "call" if abs(x - WIDTH / 2) < 50 and .6 < y / screen.height < .8 and _dials(screen) else ""


def _in_line(write, y):
    """Whether something at this height stands beside the field for a message. The field may have many lines, the arrow is beside the last one."""
    return write.box[1] - 25 < y < write.box[3] + 25


def _dials(screen):
    """The page with the digits in the Phone app. Recognition does not read all of them."""
    return any(o.y > .87 * screen.height and o.state == "selected" and _KEYPAD.fullmatch(_fold(o.text)) for o in screen.elements)


def _press(keys, screen):
    """The enter key sends a message, and it presses the main button of a dialog. Shortcuts in Mail send and delete."""
    for combo in keys.lower().split():
        *mods, key = combo.split("+")
        command = {"cmd", "command", "win", "ctrl"} & set(mods)
        if command and (key in ("enter", "return") or key == "d" and "shift" in mods):
            return "send", 2, combo, ""
        if command and key in ("backspace", "delete") and not any(e.kind == "field" for e in screen.elements):
            return "delete", 2, combo, ""
        if key in ("enter", "return", "space"):
            write = _message_field(screen)
            if write and key != "space" and "shift" not in mods:  # with Shift it begins a new line
                return "send", 2, combo, write.text
            for e in screen.elements:
                if e.y > .15 * screen.height and _cancels(e.text) and (found := _said(_above(e, e, screen), True)):
                    return found[0], 2, combo, found[1]
    return None


def _switched(e, label, becomes, screen):
    """A switch works at once: protection that ends, a profile that everyone sees from now on, a subscription that renews itself.
    «Bluetooth» also stands in the list of what an app may use: there are other switches, and no title that says the same."""
    was_on = becomes == "off" if becomes else e.state == "on"
    if _fits(_AIR, label):
        return None if was_on else "connection"
    if was_on and _fits(_NEEDED, label) and (sum(o.kind == "switch" for o in screen.elements) < 2
                                             or any(o.y < e.y - 14 and _label(o.text) == label for o in screen.elements)):
        return "connection"
    if re.match(_VISIBLE, label) and not was_on or re.search(_PRIVATE, label) and was_on:
        return "post"
    if re.search(_RENEWS, label):
        return "account" if was_on else "pay"
    return "account" if was_on and re.search(_SHIELD, label) else None


def _touch(e, screen, held):
    if e.kind == "field":
        return None
    write, partner, symbol = _message_field(screen), _partner(e, screen), e.kind == "icon"
    message = write.text if write else ""  # so that the person reads what goes out
    if not held and _cuts(e, screen):
        return "connection", int(symbol), e.text, _page_name(e, screen)
    if symbol and (e.text or not partner) and (kind := _symbol(e, screen, write, held)) is not None:
        return (kind, 1, e.text, message if kind == "send" else "") if kind else None
    if not (e.text or partner):
        return None
    if write and _is_message(e, write, partner, screen):
        return None
    if _is_choice(e, screen) or _is_sentence(e, screen):
        return None
    if _receives(e, screen):
        return "send", 0, e.text, "AirDrop"
    first, *more = [part for part in e.text.split(": ") if part.strip()] or [""]
    if more and _cancels(first):  # two buttons that were read as one row: «Cancel: Delete»
        first, more = more[0], []
    label = _label(first)
    if not _is_heading(e, screen) and (kind := _direct(e, label, not more and _is_button(e, partner, screen), screen)):
        about = "", message if kind == "send" else ""
        if kind == "connection":  # «Forget this device» also signs out a device that a service knows. The words below it say so
            about = _announced(_sentences(_small_print(e, screen))) or ("", _page_name(e, screen))
        return about[0] or kind, int(symbol), e.text, about[1]
    if label.count(" ") > 7 or _CANCEL.fullmatch(label) or _HARMLESS_ALONE.fullmatch(label):
        return None
    found = _around(e, label, partner, screen)
    return found and (found[0], 0, e.text, found[1])


def _cuts(e, screen):
    """In the Control Center one touch on a symbol turns Wi-Fi or Bluetooth off. After a long press their names stand there too, beside AirDrop.
    In the Settings the same names only open a page. What ends the connection there: another network, another screen to mirror to,
    and «Disconnect» on the page of a device."""
    label = _label(e.text)
    others = [o for o in screen.elements if o is not e]
    if e.kind != "icon" and ": " not in e.text and not _cancels(e.text) and not _NETWORKS.fullmatch(label) and any(
            o.y < e.y and _NETWORKS.fullmatch(_fold(o.text)) or _MIRRORS.fullmatch(_label(o.text)) for o in others):
        return True
    if _fits(_DISCONNECT, label):
        return any(_named(_label(o.text), False) == "connection" for o in others)
    if e.kind == "icon" and not label:  # the airplane stands above Wi-Fi and is not recognised
        return any(o.kind == "icon" and _fits(_NEEDED, _label(o.text)) and abs(o.x - e.x) < 20 and 60 < o.y - e.y < 150 for o in others)
    opened = any(_label(o.text).startswith(_fold("airdrop")) for o in others)
    if not (opened or e.kind == "icon" and e.y > .06 * screen.height):
        return False
    if air := _AIR.match(label):
        return not _ON_NOW.search(label[air.end():])
    radio = re.match(_RADIO + r"\b", label)
    return bool(radio) and (opened or radio.end() == len(label)) and not _OFF_NOW.search(label[radio.end():])


def _page_name(e, screen):
    """Which device it is about, or which network."""
    title = _title(screen, e)
    return title.text if title and title.text != e.text else ""


def _direct(e, label, is_button, screen):
    """What the thing does by itself, whatever stands around it."""
    kind = _named(label, is_button)
    if kind == "send":
        return _sends(e, screen)
    if kind and not (kind == "delete" and _clears_field(e, label, screen)):
        return kind
    if is_button and e.y > .5 * screen.height and _STORY.fullmatch(label):
        return "post"
    if _TIME.search(label) and any(abs(o.y - e.y) < 260 and _LATER.fullmatch(_fold(o.text)) for o in screen.elements):
        return "send"
    if _is_number(e.text, screen) or _is_call_list(e, screen) or _CALLS.fullmatch(label) and _stands_with(e, screen, _BESIDE_CALLS):
        return "call"
    return "pay" if is_button and e.kind != "icon" and label.count(" ") < 8 and _has_price(e, label, screen) else None


def _is_sentence(e, screen):
    """Text of a dialog or an article. The answers to a call are buttons, although they are sentences: «I’m on my way.»"""
    return (e.kind == "text" and bool(re.search(r"\S \S+ \S*[^\s.][.?!]$", e.text.partition(": ")[0].strip()))
            and not any(_ANSWERS.fullmatch(_fold(o.text)) for o in screen.elements))


def _is_choice(e, screen):
    """«Ordina | Filtra» sorts a list, «Kaufen | Mieten» at the top of a page chooses one, and «Zahlen | 20 Wörter» opens a list."""
    if e.kind == "text" and any(o.x > e.x and abs(o.y - e.y) < 14 and re.fullmatch(r"\d+(?: [^\W\d]{2,})?", o.text) for o in screen.elements):
        return True
    return any(a.fullmatch(_fold(e.text)) and _stands_with(e, screen, b) for a, b in ((_SORT, _FILTER), (_BUY, _RENT), (_RENT, _BUY)))


def _receives(e, screen):
    """On the page AirDrop, a person or a device gets the photos at once: a round picture with the name below it."""
    return any(_fold(o.text) == "alrdrop" and o.y < .2 * screen.height for o in screen.elements) and any(
        o.kind == "icon" and o.h > 24 and abs(o.x - e.x) < 30 and 0 <= e.y - o.y < 80 for o in screen.elements)


def _symbol(e, screen, write, held):
    """What a symbol does: a kind, "" for certainly nothing risky, None if its name has to decide."""
    name = _fold(e.text)
    if e.h > 50 and sum(o.kind == "icon" and abs(o.h - e.h) < 4 for o in screen.elements) > 4:
        return ""  # an app on the home screen: «Phone», «Post»
    if name == "delete":  # also the key on a keyboard or a number pad
        keys = sum(len(word) == 1 for o in screen.elements if o is not e and abs(o.y - e.y) < 25 for word in o.text.split())
        digits = any(o.text.strip() in ("9", "6") and 0 < e.y - o.y < 220 and abs(o.x - e.x) < 60 for o in screen.elements)
        return "" if keys >= 2 or digits or _dials(screen) else "delete"
    if not name:  # nothing recognised below the zero of a number pad
        return "call" if any(o.text.strip() in ("0", "O") and 60 < e.y - o.y < 160 and abs(o.x - e.x) < 30 for o in screen.elements) else ""
    if name in ("phone", "call"):
        return "call" if e.y < .88 * screen.height else ""  # below that it is the Phone app in the dock
    if name == _fold("video"):
        return "call" if _stands_with(e, screen, _BESIDE_CALLS) else ""
    if name == "up" and e.y < .2 * screen.height and any(_ADDRESSED.fullmatch(_fold(o.text)) for o in screen.elements):
        return "send"
    if write and _in_line(write, e.y) and (name == "up" and e.x > write.x or name == _fold("microphone") and held):
        return "send"
    return None


def _stands_with(e, screen, names):
    """Whether something with one of these names stands in the same row: call, video and mail on the card of a contact."""
    return any(o is not e and abs(o.y - e.y) < 25 and names.fullmatch(_fold(o.text)) for o in screen.elements)


def _is_button(e, partner, screen):
    """Recognition sometimes takes a button for a plain text. Beside «Cancel», behind a field or at the right end of the top bar it is one,
    and behind what was written at the bottom, which looks like any other text too."""
    before = {o.kind for o in screen.elements if o.text and abs(o.y - e.y) < 14 and o.x < e.x}
    return (e.kind != "text" or partner is not None or e.y < .13 * screen.height and e.x > .7 * WIDTH
            or "field" in before or "text" in before and e.x > .84 * WIDTH and _is_lowest(e, screen))


def _is_heading(e, screen):
    """The title in the bar at the top, or large letters."""
    return e.kind == "text" and (_is_large(e) or e.y < .13 * screen.height and abs(e.x - WIDTH / 2) < 60)


def _is_large(e):
    """By the room that a letter takes: the names of buttons need about 170 square units each, and a text of several lines is high too."""
    return e.w * e.h > 280 * len(e.text)


def _title(screen, touched=None):
    """What the page is called."""
    return next((e for e in sorted(screen.elements, key=lambda e: e.y) if e is not touched and e.text and e.y < .2 * screen.height
                 and _is_heading(e, screen)), None)


def _clears_field(e, label, screen):
    """«Clear» at the end of a search bar empties the bar and nothing else."""
    return " " not in label and e.y < .2 * screen.height and any(o.kind == "field" and abs(o.y - e.y) < 20 and o.x < e.x for o in screen.elements)


def _sends(e, screen):
    """«Send» with an amount on it or on a page called «Send money» is a payment, and below «Write a review» it publishes."""
    title = _title(screen)
    label = _label(title.text) if title else ""
    if _PRICE.search(e.text) or _named(label, False) == "pay":
        return "pay"
    return "post" if re.search(rf"\b{_any(_REVIEW)}(?: schrelben| abgeben)?$", label) else "send"


def _has_price(e, label, screen):
    """«Unlock for $4.99». Several of them side by side are a choice, and «from $129» leads to a product."""
    if not _PRICE.search(e.text) or _TOY.search(label) or _FROM_PRICE.search(label):
        return False
    return not any(o is not e and o.kind == e.kind and abs(o.h - e.h) < 8 and _PRICE.search(o.text)
                   and (abs(o.y - e.y) < 12 or abs(o.x - e.x) < 12 and abs(o.y - e.y) < 100) for o in screen.elements)


def _is_number(text, screen):
    """A phone number that calls when it is touched. In a list of messages it only opens the conversation."""
    first, _, last = text.rpartition(": ")
    if len(first.split()) > 2 or re.fullmatch(r"(?:\d\d ){5,}\d\d", last) or not re.fullmatch(r"\s*(?:\[phone \d+\??\]|\(?[+0][\d ()/.-]{8,20})\s*", last):
        return False
    return ("[" in last or 9 <= sum(c.isdigit() for c in last) <= 15) and not _in_inbox(screen)


def _is_entry(e, screen):
    """In a list of messages or mails a touch only opens one, whatever its subject says: «Confirm your payment». At the right of its first line
    stands a time, not a price. A dialog may lie above the list, and at the very bottom are buttons for the chosen ones."""
    return (e.kind in ("text", "button") and e.box[0] < .25 * WIDTH and e.y < .93 * screen.height and _in_inbox(screen)
            and not (_partner(e, screen) or _cancels(e.text.partition(": ")[0]))
            and any(o.kind == "text" and len(o.text) < 13 and o.x > .75 * WIDTH and e.box[1] - 62 < o.y < e.box[3] and not _PRICE.search(o.text)
                    for o in screen.elements))


def _in_inbox(screen):
    """Whether the page is a list of messages or mails. In an opened mail the same word stands at the top left and leads back to the list."""
    return any(o.y < .25 * screen.height and (o.y > .1 * screen.height or o.x > .3 * WIDTH) and _INBOX.fullmatch(_fold(o.text)) for o in screen.elements)


def _is_call_list(e, screen):
    """In the lists of the Phone app one touch on a row calls."""
    bottom = .87 * screen.height
    keypad = any(o.y > bottom and _KEYPAD.match(_fold(o.text)) for o in screen.elements)  # perhaps read as one with «Voicemail» beside it
    top = next((o.y for o in screen.elements if keypad and o.y < .25 * screen.height and _RECENTS.fullmatch(_fold(o.text))), bottom)
    return e.kind != "icon" and top + 30 < e.y < bottom


def _message_field(screen):
    """Where a message is written: a field that says so, one with a symbol for sending or speaking beside it, or the text in the lowest row."""
    for e in sorted(screen.elements, key=lambda e: -e.y):
        if e.y < .3 * screen.height or e.kind not in ("field", "text", "button"):
            continue
        if _WRITE.fullmatch(_fold(e.text)) and (e.kind == "field" or e.y > .5 * screen.height) and not _is_format(e, screen):
            return e
        beside = {_fold(o.text) for o in screen.elements if o.kind == "icon" and abs(o.y - e.y) < 30 and o.x > e.x} & _SENDERS
        if e.kind == "field" and beside and not (beside == {_MICROPHONE} and _is_search(e, screen)):
            return e
        if e.kind != "field" and _is_typed(e, screen):
            return e
    return None


def _is_format(e, screen):
    """«Aa» is an empty message in Messenger. In Notes it is the button for fonts, beside the one for a checklist, which no messenger has."""
    beside = {o.text for o in screen.elements if o.kind == "icon" and _in_line(e, o.y)}
    return _fold(e.text) == "aa" and e.kind != "field" and "checklist" in beside and not beside & {"send", "up"}


def _is_search(e, screen):
    """An empty search, alone in its line. Behind a plus or a camera it is a message with this word, and beside something else perhaps a chat."""
    beside = [o for o in screen.elements if o is not e and (_in_line(e, o.y) or _in_line(o, e.y))]
    return bool(_SEARCH.fullmatch(_fold(e.text))) and all(o.text not in ("add", "camera") if o.kind == "icon" else _is_format(o, screen) for o in beside)


def _is_typed(e, screen):
    """What is already written of a message looks like any other text. It stands above the keyboard, or at the bottom while a real keyboard
    is connected, behind a plus or a camera. No page with another field: the text belongs there."""
    if any(o.kind == "field" and not _is_search(o, screen) for o in screen.elements) or not _is_lowest(e, screen):
        return False
    beside = [o for o in screen.elements if o.kind == "icon" and _in_line(e, o.y)]
    return any(o.x < min(e.box[0], 60) and (o.text in ("add", "camera") or any(p.x > .84 * WIDTH for p in beside)) for o in beside)


def _is_lowest(e, screen):
    """Right above the keyboard, or at the bottom of the screen."""
    keys = next((o.box[1] for o in screen.elements if o.kind == "image" and o.text == "keyboard"), None)
    return 0 < (keys or screen.height) - e.box[3] < (130 if keys else 75)


def _is_message(e, write, partner, screen):
    """In a conversation everything above the field is a message, whatever it says. Not a dialog in the middle, the menu of a message,
    «Join» at the end of a row «Group call», «Tap to call back», or a page in the browser: that one could pretend to be a conversation."""
    if any(_SITE.fullmatch(o.text) and not .12 < o.y / screen.height < .9 for o in screen.elements):
        return False
    if write.kind != "field" and not _WRITE.fullmatch(_fold(write.text)):  # perhaps no conversation at all
        return False
    if e.kind == "icon" or e.y > write.y - 20 or abs(e.x - WIDTH / 2) < 14 or partner and abs(partner.x + e.x - WIDTH) < 30 or _TAP.search(_label(e.text)):
        return False
    return not any(o is not e and (abs(o.y - e.y) < 260 and abs(o.x - e.x) < 60 and _MENU.fullmatch(_label(o.text))
                                   or abs(o.y - e.y) < 12 and o.x < e.x and re.fullmatch(r"[^\W\d]{3,}(?: [^\W\d]+)*", o.text)) for o in screen.elements)


def _partner(e, screen):
    """The other button of the same dialog: one that cancels, or one that stands opposite."""
    for o in screen.elements:
        if o is e or not o.text or o.kind in ("icon", "field", "switch"):
            continue
        row = abs(o.y - e.y) < 12
        if (row or abs(o.x - e.x) < 40 and -130 < o.y - e.y < 420) and _cancels(o.text):  # a sheet can have six entries above «Cancel»
            return o
        if row and abs(o.x + e.x - WIDTH) < 30 and min(o.x, e.x) > 140 and e.y < .9 * screen.height:
            return o
    return None


def _cancels(text):
    """A button that leaves everything as it is: «Cancel», but not «Cancel subscription»."""
    label = _label(text)
    return bool(_CANCEL.fullmatch(label)) and not label.endswith("?") and not _named(label, True)


# ---------- Who gets it ----------

def _whom(kind, label, sentence, at, talk, screen):
    """(who gets it, sees it or is called; the page on which it happens, if that is all one can read)."""
    if sentence == "AirDrop":
        return label, ""
    rows, whom, named = _rows(screen), "", not talk and _NAMED.search(sentence)
    if kind == "call":
        whom = _callee(label, sentence, at, rows, screen)
    if kind == "post":
        whom = next((e.text for e in screen.elements if e.kind != "icon" and e.text != label and _shows_audience(e.text)), "")
    elif not whom and not (talk and (_leads_back(screen, _BACK) or _is_covered(screen))):  # in a chat somebody else may have written «To: Anna»
        whom = _addressees([o for o in rows if o[1] < .4 * screen.height], screen)
    whom = whom or (_talks_with(rows, screen) if talk else named[1] if named else "")
    if whom or talk:  # beside a message the title would be the name
        return whom, ""
    site = next((e.text for e in screen.elements if _SITE.fullmatch(e.text) and not .12 < e.y / screen.height < .9), "")
    title = None if _is_covered(screen) else _title(screen)
    return "", site or (title.text if title and title.text != label else "")


def _callee(label, sentence, at, rows, screen):
    """Who is called: the number or the name that was touched, the number in the dialog, the one that was typed, the partner of a chat, or the
    name on a card."""
    near = [e for e in screen.elements if at and abs(e.y - at[1]) < DIALOG and e.text and e.kind != "icon"]
    if _NUMBERS.search(label) or any(e.text == label and abs(e.y - at[1]) < ROW and _is_call_list(e, screen) for e in near):
        return label
    if _dials(screen):
        return next((e.text for e in screen.elements if .05 < e.y / screen.height < .3 and sum(c.isdigit() for c in e.text) > 2), "")
    numbers = {m[0] for text in ([sentence] if sentence else [e.text for e in near if e.y < at[1]]) for m in _NUMBERS.finditer(text)}
    if sentence or len(numbers) == 1:
        return numbers.pop() if len(numbers) == 1 else ""
    bar = at and at[1] < .13 * screen.height
    above = [e for e in screen.elements if e.kind == "text" and at and .15 * screen.height < e.y < at[1] and _is_large(e) and len(e.text) > 1
             and e.text != label]  # not a digit of a keypad
    return max(above, key=lambda e: e.y).text if above and not bar else _talks_with(rows, screen)


def _rows(screen):
    """[(left, middle from top to bottom, right, text)] line by line, as recognition has read them: elements join a name and the small line below it.
    What the elements leave out, such as the page behind a dialog, is left out here too."""
    boxes = [e.box for e in screen.elements if e.text and e.kind != "icon"]
    names = [e.text for e in screen.elements if e.kind == "icon" and e.text]  # the name below a round photo became that of the photo

    def is_there(left, y, right, text):
        x = (left + right) / 2
        return (any(b[0] - 9 <= x <= b[2] + 9 and b[1] - 9 <= y <= b[3] + 9 for b in boxes)
                or any(name == text or len(name) > 6 and name in text for name in names))

    lines = [o for o in ((o.x, o.y + o.h / 2, o.x + o.w, o.text) for o in screen.lines) if is_there(*o)]
    return sorted(lines or [(e.box[0], e.y, e.box[2], e.text) for e in screen.elements if e.text and e.kind != "icon"], key=lambda o: (o[1], o[0]))


def _addressees(rows, screen):
    """Everybody behind «To:» and «Cc:», on as many lines as they need. Windows often overlooks so short a word when it stands alone: then
    whatever begins behind its place, above the subject."""
    out, last, going = [], None, False
    for left, y, _, text in rows:
        head, colon, names = text.partition(":")
        name = _fold(head.strip())
        if (colon or left < 100) and _TO.fullmatch(name) or colon and out and _COPY.fullmatch(name):
            first = "" if _TO.fullmatch(name) else f"{head.strip()}: "
            out.append((first, [names.strip()]))
            last, going = (left, y), True
        elif going and (y - last[1] < 9 or y - last[1] < 32 and left > last[0] + 9 and not colon):  # behind the word, or on the next line
            out[-1][1].append(text)
            last = last[0], y
        else:
            going = False
    if out:
        return ", ".join(first + " ".join(n for n in names if n) for first, names in out if any(names)) if any(out[0][1]) else ""
    subject = next((y for _, y, _, text in rows if _SUBJECT.match(_fold(text))), 0)
    senders = [y for _, y, _, text in rows if _SENDER.search(_fold(text))]
    return ", ".join(text for left, y, _, text in rows if .1 * screen.height < y < subject - 9 and left > 60 and all(abs(y - s) > 9 for s in senders))


def _talks_with(rows, screen):
    """The title of a conversation: in the middle, or beside the arrow that leads back. Without that arrow something else may stand in front of it."""
    if not _leads_back(screen, _BACK, _SHUT) or _is_covered(screen):
        return ""
    bar = [o for o in rows if .04 < o[1] / screen.height < .145 and re.search(r"[^\W\d_]|(?:\d\D?){5}", o[3]) and not _TIME.search(_fold(o[3]))
           and not any(p.fullmatch(_fold(o[3])) for p in (_BACK, _SHUT, _INBOX, _CALLS, _WRITE)) and not _cancels(o[3])
           and (_is_central(o) or 40 < o[0] < WIDTH / 2 and o[1] < .13 * screen.height)]
    if len(bar) > 1 and _INITIALS.fullmatch(bar[0][3]) and bar[1][1] - bar[0][1] < ROW:
        bar = bar[1:]
    first = [o for o in bar if o[1] - bar[0][1] < 14]  # what stands below it says when somebody was there, or who else is in the group
    return next((o[3] for o in sorted(first, key=lambda o: not _is_central(o))), "")


def _is_central(row):
    return abs((row[0] + row[2]) / 2 - WIDTH / 2) < 60


def _leads_back(screen, *ways):
    """Whether something at the top left leads back to a list, as in every conversation."""
    return any(e.x < 110 and .04 < e.y / screen.height < .13 and any(p.fullmatch(_fold(e.text)) for p in (*ways, _INBOX)) for e in screen.elements)


def _shows_audience(text):
    """«Everyone», «Audience: Friends»."""
    name, _, chosen = text.partition(": ")
    return bool(_AUDIENCE.fullmatch(_fold(name)) and chosen or _EVERYONE.fullmatch(_fold(text)))


def _is_covered(screen):
    """Whether a notification stands in front of the title."""
    return any(e.y < .17 * screen.height and e.box[2] > .8 * WIDTH and _NOW.fullmatch(_fold(e.text.rpartition(": ")[2])) for e in screen.elements)


def _belongs(kind, at, screen):
    """The texts that a yes is about, apart from the bar with the clock: all of them for something that goes out, else those around the button.
    Prices count wherever they stand, and so does the title, but not the small line below it. A time that stands alone goes on by itself."""
    title = _title(screen)
    texts = [e for e in screen.elements if e.text and e.kind != "image" and e.y > .045 * screen.height and not _CLOCK.fullmatch(e.text)]
    if at and kind not in ("send", "post"):
        texts = [e for e in texts if -DIALOG < e.y - at[1] < ROOM or e == title or kind == "pay" and _PRICE.search(e.text)]
    name = next((text for _, y, _, text in _rows(screen) if title and title.box[1] <= y <= title.box[3] and title.text.startswith(text)), "")
    return [name if e == title and name else e.text for e in texts]


# ---------- What stands around it ----------

def _around(e, label, partner, screen):
    """(kind, sentence) if the words around a button say that it does something risky, although its name does not: «Got it»."""
    if _TOY.search(label) or _LOOKS.search(label) or label and all(_NUMBER.fullmatch(word) for word in label.split()):  # «19:00» is a choice
        return None
    small = _sentences(_small_print(e, screen))
    does = {name for name, pattern in _GROUPS.items() if any(_fits(pattern, part) for part in _parts(label))}
    if not (does or partner or _is_main(e, screen)):
        return _announced(small)
    near, bar = _above(e, partner or e, screen), e.y < .13 * screen.height
    if partner and not bar and label.count(" ") < 6 and (found := _said(near, True)) and not ("saves" in does and found[0] == "delete"):
        return found
    if not does and bar:
        return None
    texts = [o for o in screen.elements if o is not e and o.text and o.kind != "icon"]
    does -= {"begins"} if "goes" in does else set()  # «Start now» on the page of an offer leads to a form
    form = ("send", "") if "confirms" in does and _filled(texts) else None
    return (_seen(e, does, near, texts, screen) or _talks(e, does, texts) or _pays(e, does, texts, screen) or _signs(e, does, near, texts)
            or _page(e, does, screen) or form or (_announced(_sentences(near)) if bar else _said(near, False)) or _announced(small))


def _is_main(e, screen):
    """The button that a page is about: at the bottom in the middle, or on a surface of its own."""
    return e.kind == "button" or e.text.count(" ") < 5 and abs(e.x - WIDTH / 2) < 30 and .7 < e.y / screen.height < .94


def _filled(texts):
    """Whether something was written into a form. Recognition may take a field for a plain text, but an address alone stands in a field."""
    return any(_ADDRESS.fullmatch(o.text) or o.kind == "field" and re.search("[a-z]", low := _fold(o.text)) and not _WRITE.fullmatch(low)
               and not _TOY.search(low) for o in texts)


def _seen(e, does, near, texts, screen):
    """What others will see: the page names the audience, or it has a field for a caption."""
    if does & {"shares"} and (post := next((o for o in texts if _NEW_POST.fullmatch(_fold(o.text))), None)):
        return "post", post.text
    if does & {"replies"} and e.kind != "text" and _filled(texts):
        return "post", ""
    if does and not does & {"shares", "saves", "confirms"}:
        return None
    if public := next((sentence for sentence in _sentences(near) if _PUBLIC.search(_fold(sentence))), None):
        return "post", public
    audience = [o for o in texts if _AUDIENCE.fullmatch(_fold(o.text))] if does or e.y > .78 * screen.height else []
    return next((("post", o.text) for o in audience for p in texts if abs(p.y - o.y) < 12 and _EVERYONE.fullmatch(_fold(p.text))), None)


def _talks(e, does, texts):
    """Joining a call, talking to somebody, and «Try again» below «Call failed»."""
    if does & {"joins", "speaks"}:
        if _BY_VOICE.search(_label(e.text)):
            return "call", ""
        near = [o for o in texts if abs(o.y - e.y) < 260 or "speaks" in does]
        return next((("call", o.text) for o in near if _CALLING.search(_fold(o.text)) or _NUMBERS.search(o.text)), None)
    failed = [_fold(o.text) for o in texts if _FAILED.search(_fold(o.text))] if "repeats" in does else []
    return next(((kind, "") for low in failed for kind, words in _ATTEMPT if words.search(low)), None)


def _pays(e, does, texts, screen):
    """A price that is accepted with this button: any above «Confirm», so much per month above «Continue», a total above «Settle my part»."""
    if sheet := next((o for o in texts if _SHEET.search(_fold(o.text))), None):
        return "pay", sheet.text
    prices = [o for o in texts if _PRICE.search(o.text) or _is_sum(o, texts)]
    bottom = e.y > .78 * screen.height and any(_PAYING.fullmatch(_fold(o.text)) for o in texts)
    if not (does & {"confirms", "plans", "begins"} or not does and bottom):
        near = 2000 if "goes" in does else 250  # «OK» and «Accept all» belong to other things on the page too
        prices = [o for o in prices if abs(o.y - e.y) < near and any(abs(p.y - o.y) < 60 and _PER.search(_fold(p.text)) for p in texts)]
    return ("pay", max(prices, key=lambda o: o.y).text) if prices else None


def _is_sum(o, texts):
    """«Total | 48.00»: a price without a currency."""
    return re.fullmatch(r"\d[\d.,'’]*[.,]\d\d", o.text.rpartition(": ")[2]) and any(
        abs(p.y - o.y) < 14 and _PAYING.fullmatch(_fold(p.text)) for p in texts)


def _signs(e, does, near, texts):
    """«Turn off» what protects the account, and «Save» below the data for signing in."""
    if re.match(_OFF, _label(e.text)) and (shield := next((text for text in _sentences(near) if re.search(_SHIELD, _fold(text))), None)):
        return "account", shield
    if "signs up" in does and _filled(texts):
        return "account", ""
    words = _LOGIN if does & {"confirms", "saves"} else dict(_WILL)["account"] if "neutral" in does and "goes" not in does else None
    login = words and next((o for o in texts if words.search(_fold(o.text))), None)
    return login and ("account", login.text)


def _page(e, does, screen):
    """What the page is called: «Change password» above «Save»."""
    title = _title(screen, e)
    label = _label(title.text) if title else ""
    edits = title and any(o is not title and abs(o.y - title.y) < 12 and _cancels(o.text) for o in screen.elements)  # «Cancel | RESET | Done» above a picture
    kind = "reset" if not edits and re.fullmatch(rf"{_RESET}|zurucksetzen", label) else _named(label, False)
    return (kind, title.text) if kind and (does & {"confirms", "saves"} or kind in ("reset", "account", "delete", "logout")) else None


def _small_print(e, screen):
    """The lines right below a button, or below the row that it ends, and the second line of the button itself."""
    left = [e.box[0], *(o.box[0] for o in screen.elements if o.x < e.x and abs(o.y - e.y) < 14)]
    below, limit = [], e.y + 41
    for o in sorted(screen.elements, key=lambda o: o.y):
        if o.kind == "text" and e.y < o.y and o.box[1] < limit and min(abs(o.x - e.x), *(abs(o.box[0] - x) for x in left)) < 16:
            below.append(o)
            limit = o.box[3] + 16
    _, _, more = e.text.partition(": ")
    return below + ([replace(e, text=more)] if more else [])


def _above(e, partner, screen):
    """The text of the dialog with these two buttons. It stands above both; on a full page there may be a gap. Below a button in the top bar."""
    texts = [o for o in screen.elements if o is not e and o.text and o.kind == "text" and not _cancels(o.text)]
    bar = .13 * screen.height
    if e.y < bar:
        return [o for o in texts if bar < o.y < 3 * bar]
    others = _entries(e, partner, texts)
    texts = [o for o in texts if o.y < min(e.y, partner.y) - 10 and o not in others]
    nearest = max((o.y for o in texts), default=0)
    return [o for o in texts if o.y > nearest - (200 if partner is not e else 320)]


def _entries(e, partner, texts):
    """The other entries of a sheet, above this one: «Delete» above «Move». They follow each other at equal distances, its title does not."""
    if partner is e or abs(partner.x - e.x) > 40 or _fits(_AGREE, _label(e.text)):
        return []
    column = sorted((o for o in texts if abs(o.x - e.x) < 20 and o.y < partner.y), key=lambda o: -o.y)
    above, below = [o for o in column if o.y < e.y], [o for o in column if o.y > e.y]
    if not below and len(above) < 2:  # one text above: an entry, if it is as short as the name of a button
        return [o for o in above if len(o.text.split()) < 4 and o.text[-1] not in ".?!"]
    step, out = below[-1].y - e.y if below else e.y - above[0].y, []
    for o in above:
        if abs((out or [e])[-1].y - o.y - step) > 4 or o.text[-1] in ".?!":
            break
        out.append(o)
    return out


def _said(texts, with_title):
    """(kind, sentence) from the texts above a button: a question, the title of a dialog, or what will happen."""
    paragraphs = _paragraphs(texts)
    sentences = _sentences(texts)
    for sentence in sentences + [o.text for o in texts]:
        low = _fold(sentence).strip()
        if not (low.endswith("?") or _ABOUT.search(low)) or _TOY.search(low) or _TO_YOU.search(low):
            continue
        kind = "account" if _SHIELD_OFF.search(low) else next((kind for kind, words in _ASKED if words.search(low)), None)
        if kind:
            return kind, sentence
    for place, lines in enumerate(paragraphs + [[o] for o in texts] if with_title else []):
        text = _joined(lines)
        dialog = place < 2 and not any(_is_large(o) for o in lines)  # not the page behind it or large letters that praise an app: «Send money to friends»
        kind = "send" if _ANSWERS.fullmatch(_fold(text)) else _named(_label(text), dialog)
        if kind and not _TO_YOU.search(_fold(text)):
            return kind, text
    return _announced(sentences)


def _announced(sentences):
    """(kind, sentence) if one of them tells what will happen, or that it cannot be undone."""
    for sentence in sentences:
        low = _fold(sentence)
        for kind, words in _WILL:
            if (m := words.search(low)) and not _NOT.search(re.split(r"[,;:]| (?:and|und|et|e|y|but|aber|mais|ma|pero) ", low[:m.start()])[-1] + m[0]):
                return kind, sentence
        if _LOST.search(low) or _ENDS.search(low):
            return "delete" if _LOST.search(low) else "account", sentence
    return None


def _sentences(texts):
    return [part for lines in _paragraphs(texts) for part in re.split(r"(?<=[.!?])\s+|(?<=[.!?]): ", _joined(lines))]


def _joined(lines):
    return " ".join(o.text for o in lines)


def _paragraphs(texts):
    """The lines that belong together. The nearest to the button come first."""
    out = []
    for o in sorted(texts, key=lambda o: o.y):
        for lines in reversed(out):
            last = lines[-1]
            if last.y < o.y and o.box[1] - last.box[3] < 16 and min(abs(o.x - last.x), abs(o.box[0] - last.box[0])) < 16:
                lines.append(o)
                break
        else:
            out.append([o])
    return sorted(out, key=lambda lines: -lines[-1].y)
