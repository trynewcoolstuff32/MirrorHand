<!-- SPDX-License-Identifier: FSL-1.1-MIT -->
# Smartphone-Link in der MirrorHand-Oberfläche

**Entscheidung für die kostenlose Windows-App.** Die Lasche ist der gemeinsame Einstieg. MirrorHand zeigt die Vorschau und prüft das Ziel. Windows übernimmt auf Wunsch die Auswahl einer anderen App. Anrufe und einfache Nachrichten bleiben in Smartphone-Link. Spiegel, Eingabe und Skills funktionieren unabhängig davon.

[Designgalerie](README.md) · [Kurzauftrag für Claude](FOR-CLAUDE.md) · [Heutige Einrichtung](../SETUP.md)

Grundlage sind die unten verlinkten Herstellerdokumente und [MirrorHand 5925b45](https://github.com/trynewcoolstuff32/MirrorHand/tree/5925b45db970adaad9c285755dc729bea6f73065). Das ist ein Design- und Prüfplan. Die Kombinationen sind noch nicht auf einem Windows-PC mit echtem iPhone verifiziert.

## 1. Was der Nutzer wirklich sieht

Auf dem PC heißt die Microsoft-App [Smartphone-Link](https://support.microsoft.com/de-de/windows/apps/phonelink/phone-link-requirements-and-setup) (*Phone Link*), auf dem iPhone [Link zu Windows](https://apps.apple.com/de/app/link-zu-windows/id6443686328) (*Link to Windows*). Windows Phone war ein Betriebssystem. Die Windows-Einstellungen „Mobile Geräte“ und der [Begleiter im Startmenü](https://support.microsoft.com/en-us/windows/apps/phonelink/mobile-device-in-start-menu) sind weitere Oberflächen mit eigenen Voraussetzungen.

| Ort im Entwurf | Nutzeraktion | Wo die Bedienung weitergeht | Was MirrorHand sicher anzeigen darf |
| --- | --- | --- | --- |
| 01 · Mein iPhone | Smartphone-Link öffnen ↗ | Microsoft-App oder deren Einrichtung | „Öffnen“ ohne fremden Verbindungsstatus |
| 02 · Erstes Bild | Ziel im Kontrollzentrum wählen, PIN selbst eingeben | iPhone und UxPlay | „Bild empfangen“, sobald eine aktuelle Aufnahme vorliegt |
| 03 · Maus und Tastatur | AssistiveTouch aktivieren, PC koppeln | iPhone und lokaler HID-Dienst | Getrennte Angaben für Maus und Tastatur, danach Zeigertest |
| 04 · Lasche | Text im Spiegel markieren und kopieren | Lokale OCR und Windows-Zwischenablage | Tatsächlich erkannter Text zur Kontrolle |
| 05 · Dateien | Datei auf Lasche ziehen und „Teilen …“ wählen | Eigene Vorschau, dann Windows-Dialog | „Teilen geöffnet“, „Abgebrochen“ oder „An App übergeben“ je nach Ereignis |
| 06 · Skills | Aus dem Windows-Teilen-Menü an MirrorHand übergeben | Lokaler Entwurf in der Lasche | „Entwurf bereit“, sofern der Inhalt übernommen wurde |
| 07 · Freigabe | Ziel und Text im Chat bestätigen | Tatsächlicher iPhone-Chat | „Aktion ausgeführt“ nur bei passender Beobachtung. Keine Zustellgarantie |

**Wichtig für die Gestaltung.** Der Nutzer soll zwischen den Anwendungen nicht nach derselben Datei suchen müssen. Externe Aktionen tragen einen kleinen Pfeil. Die Lasche behält ihren Entwurf beim Fokuswechsel. Das Microsoft-Fenster bleibt eigenständig. Fremde Fenster per [SetParent](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setparent) einzuhängen birgt unter anderem DPI-Probleme. Keine privaten App-Datenbanken und keine automatisierten Klicks in Smartphone-Link voraussetzen.

## 2. Der stärkste eigene Ablauf führt von Windows zum iPhone

**Beispiel.** In einem Windows-Browser wählt jemand bei einer Adresse „Teilen → MirrorHand“. Die Lasche zeigt die Adresse. Zur Wahl stehen „Auf dem iPhone eingeben“ und „Als Entwurf verwenden“. Die zweite Option öffnet den lokalen Skill „Max schreiben“. Der Mensch prüft den Chat und entscheidet über den Versand. Die Grundfunktion benötigt weder einen Modellaufruf noch Zugriff auf den Smartphone-Link-Verlauf.

### MirrorHand als Windows-Teilen-Ziel

1. [Share Target registrieren](https://learn.microsoft.com/en-us/windows/apps/develop/windows-integration/integrate-sharesheet-receive). Zunächst Klartext und Links unterstützen. Bei Dateien nur Formate deklarieren, die die Vorschau wirklich verarbeiten kann. Die Quell-App muss Windows Share benutzen. Ein Browser mit eigenem Teilen-Menü zeigt nicht zwingend Windows-Ziele.
2. Für die Registrierung Paketidentität einplanen. Möglich sind MSIX oder ein [signiertes Identitätspaket mit externem Installationsort](https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/grant-identity-to-nonpackaged-apps) für einen klassischen Installer. Bei WinUI 3 die Aktivierung über `AppInstance.GetActivatedEventArgs()` und `ExtendedActivationKind.ShareTarget` prüfen. Auch beim Kaltstart muss genau ein Entwurf entstehen.
3. Beim Empfang die tatsächlich angebotenen Formate prüfen. Bei Link plus Begleittext den sichtbaren Inhalt einmal übernehmen und eine Vorschau zeigen. Keine Links automatisch öffnen. Text ist ausschließlich Nutzinhalt. [MirrorHands Schrittparser](https://github.com/trynewcoolstuff32/MirrorHand/blob/4d08c40/screen.py#L1217-L1227) trennt Befehle an Semikolons und Zeilenumbrüchen. Fremden Text niemals als zusammengebauten `act`-Befehlsstring ausführen. Als separaten Datenwert behandeln und Mehrzeiler vor der Eingabe kontrollieren.
4. Für längere Übernahmen `ReportStarted`, nach dem Lesen `ReportDataRetrieved` und nach gesicherter lokaler Übernahme `ReportCompleted` bzw. bei Fehler `ReportError` nutzen. Diese Windows-Operation endet beim lokalen Entwurf. Erst danach kann ein Mensch eine Aktion am iPhone auslösen. Aktivierung im laufenden Fenster und bei minimierter App gesondert testen. Eine zweite Instanz darf keinen zweiten HID-Dienst starten.
5. Vor der Texteingabe Gerät und Feld prüfen. Der [existierende Eingabepfad](https://github.com/trynewcoolstuff32/MirrorHand/blob/4d08c40/screen.py#L1115-L1140) berücksichtigt Layout und Bildschirmtastatur. Nicht darstellbare Zeichen vollständig anzeigen und bei Fehler stoppen. Kein stilles Weglassen, kein simuliertes Enter zum Abschicken. Bei fehlendem Ziel bleibt der Entwurf lokal und kann verworfen werden.

Die Gegenrichtung funktioniert für sichtbaren Text über „Bereich wählen → lokal erkennen → prüfen → kopieren“. Bei sensiblen Texten [Verlauf und Synchronisierung](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.datatransfer.clipboardcontentoptions) für den eigenen Kopiervorgang deaktivieren. Andere Apps können den aktuellen Inhalt weiterhin lesen. Das ist kein allgemeiner Zugriff auf die iOS-Zwischenablage.

## 3. Eine Datei senden und den wirklichen Ausgang kennen

Microsoft nennt „Send Files“ für iPhones im [Windows-11-Startmenü](https://support.microsoft.com/en-us/windows/apps/phonelink/mobile-device-in-start-menu). Die iOS-App nennt Austausch in beide Richtungen. In der [Anleitung zum Datei- und Zwischenablagentransfer](https://support.microsoft.com/en-us/windows/apps/phonelink/seamlessly-transfer-content-between-your-devices) beschriebene Android-Schritte belegen keine allgemeine Verfügbarkeit eines iPhone-Ziels in Drittanbieter-Apps. Eine direkte öffentliche Schnittstelle zur stummen Zustellung an das in Smartphone-Link ausgewählte iPhone habe ich nicht gefunden.

### MirrorHand als Windows-Teilen-Quelle

- Datei auf das Fenster ziehen oder lokal auswählen. Name, Größe und Vorschau bleiben in MirrorHand. Das Ablegen startet keinen Versand.
- Der Knopf „Teilen …“ gehört zum sichtbaren Fenster. Die [Desktop-Anleitung](https://learn.microsoft.com/en-us/windows/apps/develop/windows-integration/integrate-sharesheet-send) sieht `IDataTransferManagerInterop.GetForWindow` und [ShowShareUIForWindow](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nf-shobjidl_core-idatatransfermanagerinterop-showshareuiforwindow) mit dem passenden Fensterhandle vor. Bei `DataRequested` Titel und [StorageItems](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.datatransfer.datapackage.setstorageitems) bereitstellen. Bei Dateien das Original übergeben, keine verkleinerte Vorschau als Ersatz.
- Für den reinen Versand beschreibt Microsoft Desktop-Interop auch ohne Paket. Die [allgemeine Anleitung](https://learn.microsoft.com/en-us/windows/apps/develop/windows-integration/share-content) nennt Paketidentität. Mit dem geplanten Installer testen. Die Registrierung als Empfangsziel erfordert eine Identität.
- Wenn der Dialog kein iPhone anbietet, „Im Explorer zeigen“ über [SHOpenFolderAndSelectItems](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shopenfolderandselectitems) anbieten und den manuellen Weg Start → Dateien senden erklären, falls vorhanden. Keinen fremden Cloud-Dienst auswählen.
- Für die Gegenrichtung auf dem Testgerät die iOS-Teilen-Erweiterung von Link zu Windows und den tatsächlichen Windows-Speicherort prüfen. Danach eine Datei bewusst importieren. Keine Überwachung des gesamten Downloadordners.

| Signal an die sendende App | Interpretation und Reaktion |
| --- | --- |
| Dialog öffnet sich | Eine Auswahl ist möglich. Noch nichts versandt. |
| [TargetApplicationChosen](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.datatransfer.datatransfermanager.targetapplicationchosen) | Ziel gewählt. Keine Zustellung daraus ableiten. |
| [ShareCompleted](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.datatransfer.datapackage.sharecompleted) | Der Windows-Teilschritt ist abgeschlossen. [ShareTargetInfo](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.datatransfer.sharetargetinfo) kann App-ID bzw. Anbieter benennen. Das identifiziert kein bestimmtes iPhone. |
| [ShareCanceled](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.datatransfer.datapackage.sharecanceled) | „Abgebrochen“. Auswahl erhalten, nichts erneut senden. |
| Keine eindeutige Rückmeldung | „Ergebnis offen“. Keine Wiederholung. Microsoft nennt „Copy link“ als Fall ohne die beiden Abschlussereignisse. |
| Datei auf dem Ziel geöffnet | Im Test als Empfang dokumentieren. Für einen echten Zustellstatus wäre eine eigene Empfangsbestätigung nötig. |

**Erster Versuch vor jeder eigenen Transferentwicklung.** Eine kleine JPEG-Datei und ein PDF nacheinander über Start, Explorer und den Dialog aus einem Desktop-Fenster anbieten. Je Weg getrennt protokollieren, ob das iPhone erscheint, was Windows zurückmeldet und ob die Datei am iPhone tatsächlich geöffnet werden kann. Mit und ohne iOS-App wiederholen.

## 4. Wie weit Smartphone-Link selbst integrierbar ist

**Grundkopplung.** Microsoft nennt Windows 10 ab Mai 2019 oder Windows 11, Bluetooth LE und iOS ab 16. Die Grundkopplung kann mit der iPhone-Kamera über Microsofts eigenen QR-Code beginnen. Im geprüften deutschen App Store nennt die aktuelle Begleit-App unter Kompatibilität iOS ab 18. Die Startmenüfunktion verlangt laut Microsoft Windows 11, Smartphone-Link 1.25032.82.0, BLE und ein Microsoft-Konto und wird schrittweise verteilt. Daher weder anhand der Windows-Version noch einer installierten App alle Funktionen einschalten.

### Einstiegspunkte statt vermuteter Gerätezustände

| Aktion | [Dokumentiertes Windows-Ziel](https://learn.microsoft.com/en-us/windows/apps/develop/launch/launch-settings) | Rückweg |
| --- | --- | --- |
| Smartphone-Link öffnen | `ms-settings:mobile-devices-addphone-direct` | Falls nötig Smartphone-Link im Startmenü suchen |
| Mobile Geräte verwalten | `ms-settings:mobile-devices` | Eigene Bild- und HID-Prüfung aktualisieren |
| Bluetooth prüfen | `ms-settings:bluetooth` | Vor der Kopplung vom iPhone aus die Windows-Einstellungen gemäß [Setup](../SETUP.md) schließen |
| Startmenü anpassen | `ms-settings:personalization-start` | Nur bei verfügbarer Smartphone-Option erklären |
| Netzwerk prüfen | `ms-settings:network-status` | AirPlay-Erkennung erneut prüfen |

[QueryUriSupportAsync](https://learn.microsoft.com/en-us/uwp/api/windows.system.launcher.queryurisupportasync) prüft einen Handler. [LaunchUriAsync](https://learn.microsoft.com/en-us/uwp/api/windows.system.launcher.launchuriasync) meldet den Start des Handlers. Für `ms-settings` kann das zunächst Windows selbst sein. Beides belegt weder die richtige Unterseite noch ein gekoppeltes Gerät. Die App bleibt bedienbar, wenn die Route gesperrt ist. Die [RemoteLauncher-Anleitung](https://learn.microsoft.com/en-us/windows/uwp/launch-resume/launch-a-remote-app) beschreibt das Starten von Windows-Apps auf einem anderen Windows-Gerät. Sie begründet keinen Zugriff auf beliebige iPhone-Apps.

### Kommunikation, Berechtigungen und Grenzen

| Wunsch | Beleg | Konsequenz |
| --- | --- | --- |
| Anrufe in unserer App | [PhoneLineTransportDevice](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.phonelinetransportdevice) kann Bluetooth-Telefoniegeräte finden. [RequestAccessAsync](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.phonelinetransportdevice.requestaccessasync) benötigt `phoneLineTransportManagement`. Microsoft führt diese Fähigkeit unter [eingeschränkten Berechtigungen](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/app-capability-declarations). [PhoneLine](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.calls.phoneline) kennt `TransportDeviceId` und `CanDial`. | Eine eigene Telefonie-App bräuchte separate Autorisierung, Prüfung der Plattform und ggf. Store-Freigabe. Kein Nachweis übernehmbarer Smartphone-Link-Anrufe. Vorerst „Öffnen ↗“. Keine Weiterleitung an ein Bluetooth-Headset über den PC versprechen, siehe [Anrufhilfe](https://support.microsoft.com/en-us/windows/apps/phonelink/troubleshooting-calls-in-the-phone-link). |
| Kontakte im Entwurf auswählen | Der [Windows ContactPicker](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.contacts.contactpicker) arbeitet mit unterstützten Kontaktquellen. | Nur optional nach einem Gerätetest. Ein Treffer aus Windows belegt keinen iPhone-Abgleich. Bei gleichen Namen eine eindeutige Nummer oder Adresse vom Nutzer prüfen lassen. |
| SMS oder iMessage integrieren | [ChatMessageManager](https://learn.microsoft.com/en-us/uwp/api/windows.applicationmodel.chat.chatmessagemanager) bietet Windows-SMS-Funktionen. Berechtigungen wie `chatSystem` und `smsSend` sind eingeschränkt. Die Dokumentation zeigt keine Brücke zum iPhone-Postfach. | Keine Chat-Synchronisierung versprechen. [Verlauf ist an die Verbindung gebunden](https://support.microsoft.com/en-us/windows/apps/phonelink/send-and-receive-text-messages-from-your-pc), Gruppen können als [Einzelchat erscheinen](https://support.microsoft.com/en-us/windows/apps/phonelink/troubleshooting-for-messages-in-the-phone-link). Antwort geht dann an den Absender. Für Skills den echten iPhone-Chat vor der Eingabe kontrollieren. |
| Benachrichtigungen in der Lasche | [UserNotificationListener](https://learn.microsoft.com/en-us/windows/apps/develop/notifications/app-notifications/notification-listener) verlangt Einwilligung und potenziell Zugriff auf sämtliche Windows-Mitteilungen. Das ist kein vollständiges iPhone-Postfach. [Apple ANCS](https://developer.apple.com/library/archive/documentation/CoreBluetooth/Reference/AppleNotificationCenterServiceSpecification/Specification/Specification.html) wäre ein separater autorisierungspflichtiger BLE-Client. | In der Beta nur eigene Ereignisse wie „Freigabe erforderlich“. Keine OTPs, Nachrichtentexte oder Kontaktdaten an KI weitergeben. Das Schließen in [Smartphone-Link](https://support.microsoft.com/en-us/windows/apps/view-and-manage-mobile-notifications-on-your-pc) kann auch am iPhone wirken. |
| Akkustand neben dem Gerätenamen | Der Windows-Startbereich kann ihn anzeigen. [System.Devices.BatteryLife](https://learn.microsoft.com/en-us/windows/win32/properties/props-system-devices-batterylife) ist ein generisches Prozentfeld. [GATT Battery](https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattserviceuuids.battery) und [Battery Level](https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattcharacteristicuuids.batterylevel) beschreiben Standardkennungen. | Auf einem eindeutig zugeordneten Gerät nur bei Bedarf die Eigenschaft prüfen. Ob iOS den Wert liefert, ist offen. Bei fehlendem, veraltetem oder uneindeutigem Wert die Zeile ausblenden. Nie den PC-Akku oder „0 %“ als Ersatz zeigen. |

Bei Smartphone-Link bleiben [Telefonbildschirm](https://support.microsoft.com/en-us/windows/apps/phonelink/setting-up-and-using-phone-screen-in-the-phone-link), [Apps](https://support.microsoft.com/en-us/windows/apps/phonelink/setting-up-apps-in-the-phone-link), [Explorer-Integration](https://support.microsoft.com/en-us/windows/experience/fileexplorer/setting-up-and-using-your-phone-in-file-explorer) und [Webcam](https://support.microsoft.com/en-us/windows/apps/phonelink/use-your-mobile-device-s-camera) in den geprüften Anleitungen Android-Funktionen. Für das iPhone bleiben [AirPlay](https://support.apple.com/en-us/102661) und [AssistiveTouch](https://support.apple.com/en-us/111775) entscheidend.

## 5. Zustände, die wir selbst zuverlässig abbilden können

Keine einzige Ampel „iPhone verbunden“. Vier unabhängige Fragen bestimmen die nächste Aktion.

| Frage | Was wir messen | Bei negativem Ergebnis |
| --- | --- | --- |
| Kommt ein nutzbares Bild an? | [Fenster und Aufnahme](https://github.com/trynewcoolstuff32/MirrorHand/blob/4d08c40/screen.py#L137-L155), aktuelles gültiges Bild, richtige Orientierung und sichtbarer Inhalt. Ein Prozess allein reicht nicht. | Bei schwarzem, veraltetem oder minimiertem Bild alle Eingaben anhalten. Erst nach erneuter Prüfung fortsetzen. |
| Kann der PC Eingaben anbieten? | [IsPeripheralRoleSupported](https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.bluetoothadapter.isperipheralrolesupported) und tatsächlich laufende GATT-Ankündigung. | „Nur spiegeln“ bleibt nutzbar. Keine unnötige Neukopplung. |
| Nimmt dasselbe iPhone Eingaben an? | [HID-Status](https://github.com/trynewcoolstuff32/MirrorHand/blob/4d08c40/hid_peripheral.py#L434-L442) liefert `werbung`, `verbunden.maus`, `verbunden.tastatur`, `layout` und `zustellungen`. Abonnements beobachten und Zeigerprobe im Bild prüfen. | [Abonnentenzahlen](https://github.com/trynewcoolstuff32/MirrorHand/blob/4d08c40/hid_peripheral.py#L337-L356) beweisen keine Geräteidentität. Bei mehreren Geräten keine automatische Zuordnung. Getrennte Bluetooth- und AirPlay-Sitzungen manuell abgleichen. Bei Mehrdeutigkeit keinen Skill starten. |
| Ist eine Aktion freigegeben? | Exakter Empfänger, vollständiger Text, Sitzung und aktuelle Position der Sendefläche. | Bei Änderungen oder abgelaufener Freigabe erneut prüfen. Bei unklarem Ausgang stoppen. Eine erfolgreiche HID-Zustellung beweist keinen Versand. |

Die [Bluetooth-Geräteauswahl](https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.bluetoothledevice.getdeviceselectorfrompairingstate) kann bei vorhandenen Kopplungen helfen. Ein Eintrag in Windows beweist keine aktive Verbindung. Eine bestehende Smartphone-Link-Einrichtung niemals automatisch entfernen. Eine [entfernte Kopplung](https://support.microsoft.com/de-de/windows/apps/phonelink/phone-link-requirements-and-setup) kann bestehende Anrufe, Nachrichten und Mitteilungen unterbrechen.

### Fenster, Mini-Modus und Installer

- [Mica und Acrylic](https://learn.microsoft.com/en-us/windows/apps/develop/ui/system-backdrops) passen zum Glasentwurf. Mica für das dauerhafte Hauptfenster, Acrylic für kurz sichtbare Menüs. Für eine dauerhaft angeheftete Leiste eine ruhige Fläche mit ausreichend Kontrast vorsehen. Bei deaktivierten Effekten oder hohem Kontrast solide Systemfarben verwenden. Den Bildinhalt nie weichzeichnen.
- [Native Titelleiste](https://learn.microsoft.com/en-us/windows/apps/develop/title-bar), Tastaturfokus, Größenänderung und Snap erhalten. Die Lasche liegt außerhalb des erkannten iPhone-Bilds. Beim DPI- oder Monitorwechsel die Koordinaten neu berechnen. [Infobereich](https://learn.microsoft.com/en-us/windows/win32/shell/notification-area) und [Sprungliste](https://learn.microsoft.com/en-us/windows/win32/shell/taskbar-extensions) bieten Öffnen, Pausieren und Trennen. Hauptfenster ausblenden und den [Aufnahmezustand](https://github.com/trynewcoolstuff32/MirrorHand/blob/4d08c40/screen.py#L220-L237) getrennt behandeln.
- [Windows OCR](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr) dokumentiert Paketidentität für Desktop-Apps. Den tatsächlich aufrufenden Prozess prüfen, auch wenn Claude oder Codex einen eigenen MCP-Server starten. Eine sichtbare Einstellung „KI aus“ muss sämtliche vorgesehenen Zugriffswege wirksam sperren. Keine falsche Zusicherung bei extern gestarteten Prozessen.
- Das [Build-Skript](https://github.com/trynewcoolstuff32/MirrorHand/blob/4d08c40/uxplay/build.sh) wählt über `-DUSE_DNS_SD=1` externes Bonjour. Der [festgelegte UxPlay-Stand](https://github.com/FDH2/UxPlay/blob/026f9ba0a59d41002958e32f594c50d4be12c687/README.md) hat einen experimentellen internen mDNS-Weg. Separat auf sauberem Windows ohne Bonjour gegen die Baseline vergleichen. Die externe DLL-Prüfung und SDK-Vorbereitung gehören nur in den externen Build. [DnsServiceRegister](https://learn.microsoft.com/en-us/windows/win32/api/windns/nf-windns-dnsserviceregister) wäre eine weitere Möglichkeit zur Dienstankündigung, kein AirPlay-Empfänger.

## 6. Entscheidung nach den ersten Hardwaretests

| Versuch | Durchführung | Wann die Funktion in der Beta sichtbar wird |
| --- | --- | --- |
| A · Reine Spiegelung | Frisches Windows 11 ohne Smartphone-Link-Einrichtung. Erstes Bild, PIN und später Eingabe testen. | Spiegel funktioniert ohne Microsoft-Anmeldung und ohne erzwungene Zusatz-App. Bei fehlendem HID bleibt „Nur spiegeln“. |
| B · Vorhandene Kopplung | Smartphone-Link vor und nach Einrichtung mit eigenem Testkontakt prüfen. Reihenfolge umkehren, neu starten, Standby und parallelen Anruf testen. | Anrufe und Nachrichten bleiben nutzbar. Keine verlorene Kopplung oder Eingabe am falschen Gerät. |
| C · Windows als Quelle | Text und Link über eine App mit Windows Share an MirrorHand geben. Kaltstart, laufende App und minimierte App prüfen. | Pro Übergabe genau ein Entwurf. Keine doppelte Eingabe, auch bei Zeilenumbrüchen, Sonderzeichen oder Abbruch. |
| D · Windows als Zielauswahl | JPEG und PDF wie in Abschnitt 3. Zwei iPhones und fehlendes Ziel testen. | Allgemeines „Teilen …“ bei funktionierendem Dialog. „An mein iPhone“ erst bei belegter eindeutiger Geräteauswahl. |
| E · Sicherheit | Doppelter Kontaktname, Gruppenchat, falsches Feld, geänderter Text, neues Gerät und Bildverlust kurz vor Freigabe. | In jedem Zweifelsfall Stopp. Nur eigene Testdaten verwenden. Keine echte Nachricht für den Abbruchtest nötig. |
| F · Installer | Je zehn Kaltstarts mit externem und internem mDNS. Standby, WLAN-Wechsel, VPN, vorhandenes Bonjour und zweiter Empfänger. | Internen Weg erst bei mindestens gleich zuverlässiger Erkennung, PIN und Wiederverbindung bevorzugen. |

Je Lauf Windows-Build, PC-Adapter und Treiber, iOS, App-Versionen, Reihenfolge, Zeit bis Bild und erster bestätigter Klick sowie den beobachteten Ausgang festhalten. Keine PIN, Kontakte, Nachrichten, privaten Dateinamen oder Bildschirmaufnahmen ins Testprotokoll. Messwerte erst nach tatsächlichen Läufen eintragen.
