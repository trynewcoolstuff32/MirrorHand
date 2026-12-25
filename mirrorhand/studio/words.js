// SPDX-License-Identifier: FSL-1.1-MIT
/**
 * Everything the studio says, in English and German, and how it writes numbers and times.
 *
 * key: [English, German, words that the search should find as well]. {0} and {1} stand for values. With «|» the first
 * half is for exactly one. German is written with ß; in Switzerland and Liechtenstein it becomes ss. Quotes: “English”, «German».
 * Labels and buttons in English use Title Case, sentences do not.
 */

const WORDS = {
  // Around the pages
  pages: ["Pages", "Seiten"],
  sidebar: ["Show Sidebar", "Seitenleiste einblenden"],
  "sidebar.hide": ["Hide Sidebar", "Seitenleiste ausblenden"],
  back: ["Back", "Zurück"],
  forward: ["Forward", "Vorwärts"],
  search: ["Search", "Suchen"],
  "search.clear": ["Clear Search", "Suche löschen"],
  "search.found": ["{0} result|{0} results", "{0} Treffer|{0} Treffer"],
  "search.none": ["No Results", "Keine Treffer"],
  "search.none.note": ["Try another word.", "Versuche es mit einem anderen Wort."],
  loading: ["Loading", "Lädt"],
  again: ["Try Again", "Erneut versuchen"],
  cancel: ["Cancel", "Abbrechen"],
  "keys.none": ["None", "Keines"],
  "keys.press": ["Press Keys", "Tasten drücken"],
  "keys.more": ["and one more key", "und eine Taste"],
  "key.Ctrl": ["Ctrl", "Strg"],
  "key.Shift": ["Shift", "Umschalt"],
  "key.Space": ["Space", "Leertaste"],

  // When something is missing or goes wrong
  lost: ["MirrorHand Is Not Running", "MirrorHand läuft nicht"],
  "lost.note": ["As soon as it is back, this window continues by itself.", "Sobald es wieder da ist, geht es hier von selbst weiter."],
  out: ["Open the Studio Again", "Öffne das Studio neu"],
  "out.note": ["This window is no longer signed in. Close it and open the studio from MirrorHand.", "Dieses Fenster ist nicht mehr angemeldet. Schließe es und öffne das Studio aus MirrorHand."],
  missing: ["Not Part of This Version", "In dieser Version nicht dabei"],
  "missing.note": ["This MirrorHand comes without this part.", "Dieses MirrorHand kommt ohne diesen Teil."],
  failed: ["That did not work.", "Das hat nicht geklappt."],
  TOO_MANY: ["Too many programs use MirrorHand at the moment.", "Im Moment benutzen zu viele Programme MirrorHand."],
  NOT_RUNNING: ["MirrorHand does not answer.", "MirrorHand antwortet nicht."],
  TOO_LATE: ["This question has already been answered.", "Diese Frage ist schon beantwortet."],

  // The iPhone and who uses it
  human: ["You", "Du"],
  ai: ["AI", "KI"],
  "by.skill": ["Automation “{0}”", "Automation «{0}»"],
  "by.site": ["Website Test", "Website-Test"],
  "state.ready": ["Connected", "Verbunden"],
  "state.ai": ["Connected", "Verbunden"],
  "state.approval": ["Connected", "Verbunden"],
  "state.human": ["Connected", "Verbunden"],
  "state.offline": ["Not Connected", "Nicht verbunden"],
  "no.control": ["Control Is Not Ready", "Bedienung nicht bereit"],
  phone: ["iPhone", "iPhone"],
  "phone.picture": ["Live picture of the iPhone", "Livebild des iPhones"],
  "in.control": ["You Are in Control", "Du steuerst"],
  "in.control.note": ["The AI waits until you let it continue.", "Die KI wartet, bis du sie weiterarbeiten lässt."],
  pause: ["Pause", "Pause"],
  resume: ["Resume", "Fortsetzen"],
  yes: ["Allow", "Erlauben"],
  no: ["Deny", "Ablehnen"],
  asks: ["{0} Asks", "{0} fragt"],

  // What an AI does with it, step by step. The window with the iPhone says the same
  thinks: ["is thinking", "überlegt"],
  "does.open.what": ["opens {0}", "öffnet {0}"],
  "does.home": ["goes to the Home Screen", "geht zum Home-Bildschirm"],
  "does.back": ["goes back", "geht zurück"],
  "does.apps": ["opens the App Switcher", "öffnet den App-Umschalter"],
  "does.tap": ["taps", "tippt"],
  "does.tap.what": ["taps “{0}”", "tippt auf «{0}»"],
  "does.hold": ["holds a finger down", "hält den Finger gedrückt"],
  "does.hold.what": ["holds “{0}”", "hält «{0}» gedrückt"],
  "does.double": ["double-taps", "tippt doppelt"],
  "does.double.what": ["double-taps “{0}”", "tippt doppelt auf «{0}»"],
  "does.type.what": ["types {0} character|types {0} characters", "schreibt {0} Zeichen"],
  "does.paste.what": ["pastes {0} character|pastes {0} characters", "fügt {0} Zeichen ein"],
  "does.clear": ["clears the text field", "leert das Textfeld"],
  "does.key.what": ["presses {0}", "drückt {0}"],
  "does.set": ["flips a switch", "stellt einen Schalter um"],
  "does.set.what": ["sets “{0}”", "stellt «{0}» um"],
  "does.scroll": ["scrolls", "scrollt"],
  "does.scroll.what": ["scrolls to “{0}”", "scrollt zu «{0}»"],
  "does.flick": ["swipes", "wischt"],
  "does.swipe": ["swipes", "wischt"],
  "does.pinch": ["zooms", "zoomt"],
  "does.drag": ["moves something", "verschiebt etwas"],
  "does.drag.what": ["moves “{0}”", "verschiebt «{0}»"],
  "does.expect.what": ["waits for “{0}”", "wartet auf «{0}»"],
  "does.gone.what": ["waits until “{0}” is gone", "wartet, bis «{0}» weg ist"],
  "does.wait": ["waits", "wartet"],
  "does.look": ["looks at the screen", "schaut auf den Bildschirm"],
  "does.status": ["checks the connection", "prüft die Verbindung"],
  "does.connect": ["connects the iPhone", "verbindet das iPhone"],
  "does.pick": ["turns a wheel", "dreht an einem Rad"],
  "does.pick.what": ["turns the wheel to “{0}”", "dreht das Rad auf «{0}»"],
  "does.rotate": ["turns the app", "dreht die App"],
  "does.close": ["closes the app in front", "schliesst die App, die vorne ist"],
  "does.close.what": ["closes “{0}”", "schliesst «{0}»"],
  "does.pause": ["leaves the iPhone to you", "überlässt dir das iPhone"],
  "does.read": ["reads the screen", "liest den Bildschirm"],
  "does.find": ["searches the screen", "sucht auf dem Bildschirm"],
  "does.name": ["remembers an icon", "merkt sich ein Symbol"],

  // Overview
  overview: ["Overview", "Übersicht", "home start status live"],
  quiet: ["No AI at Work", "Keine KI am Werk"],
  "quiet.note": ["When an AI uses your iPhone, you see every step here.", "Wenn eine KI dein iPhone bedient, siehst du hier jeden Schritt."],
  connect: ["Connect Your iPhone", "iPhone verbinden", "airplay screen mirroring bildschirmsynchronisierung"],
  "connect.1": ["Open Control Center", "Kontrollzentrum öffnen"],
  "connect.1.note": ["Swipe down from the top right", "Von oben rechts nach unten wischen"],
  "connect.2": ["Tap Screen Mirroring", "Auf Bildschirmsynchronisierung tippen"],
  "connect.2.note": ["Two rectangles, one behind the other", "Zwei Rechtecke hintereinander"],
  "connect.3": ["Choose MirrorHand", "MirrorHand wählen"],
  "connect.3.note": ["Your iPhone appears here", "Dein iPhone erscheint hier"],
  "connect.help": ["Does Not Work?", "Klappt nicht?"],
  recent: ["Recent Sessions", "Letzte Sitzungen"],

  // Automations
  skills: ["Automations", "Automationen", "skills shortcuts kurzbefehle ablauf flow"],
  "skills.mine": ["Yours", "Eigene", "my automations meine automationen skills shortcuts kurzbefehle"],
  "skills.included": ["Included", "Dabei", "mitgeliefert starter examples beispiele weather wetter mail calendar kalender whatsapp messages nachrichten"],
  "skills.unchecked": ["{0} of {1} has not been checked on an iPhone yet.|{0} of {1} have not been checked on an iPhone yet.", "{0} von {1} ist noch nicht auf einem iPhone geprüft.|{0} von {1} sind noch nicht auf einem iPhone geprüft."],
  "skill.reads": ["reads only", "liest nur"],
  "skill.writes": ["writes", "schreibt"],
  "skill.unchecked": ["Not checked on an iPhone yet.", "Noch nicht auf einem iPhone geprüft."],
  "skill.checked": ["Checked: {0}", "Geprüft: {0}"],
  "skill.copy": ["When you save, MirrorHand makes a copy of your own. If you delete it later, the included one comes back.", "Beim Sichern legt MirrorHand eine eigene Kopie an. Löschst du sie später, kommt die mitgelieferte zurück."],
  "skill.copied": ["Saved as your own copy.", "Als eigene Kopie gesichert."],
  "skills.none": ["Show It Once, MirrorHand Repeats It", "Einmal vormachen, MirrorHand macht es nach"],
  "skills.none.note": ["An automation runs on your iPhone at the press of a button, without an AI and without the internet.", "Eine Automation läuft auf Knopfdruck an deinem iPhone, ohne KI und ohne Internet."],
  "skill.problem": ["Cannot Run", "Lässt sich nicht ausführen"],
  "skill.draft": ["Not saved yet: one trial run is missing", "Noch nicht gespeichert: Ein Probelauf fehlt"],
  "skill.gone": ["This Automation Is No Longer Here", "Diese Automation gibt es hier nicht mehr"],
  "skill.file": ["File", "Datei"],
  "skill.title": ["Name", "Name"],
  "skill.title.hint": ["For example Wi-Fi Off", "Zum Beispiel WLAN aus"],
  "skill.about": ["What It Is For", "Wofür sie gut ist"],
  "skill.about.note": ["Optional. An AI reads this and knows when to use it.", "Freiwillig. Eine KI liest das und weiß, wann sie passt."],
  "skill.about.hint": ["Turns Wi-Fi off", "Schaltet WLAN aus"],
  "skill.delete": ["Delete Automation", "Automation löschen"],
  "skill.delete.ask": ["Delete “{0}”?", "«{0}» löschen?"],
  "skill.delete.note": ["Everything that runs it by itself ends as well.", "Auch ihr Zeitplan endet damit."],
  "skill.draft.note": ["It has not been saved yet.", "Sie ist noch nicht gespeichert."],
  teach: ["Record an Automation", "Automation vormachen", "record recorder aufnehmen aufzeichnen macro makro teach new neu"],
  "teach.note": ["You do it once, MirrorHand repeats it.", "Du machst es einmal, MirrorHand macht es nach."],
  "teach.start": ["Record", "Vormachen"],
  "teach.1": ["MirrorHand goes to the Home Screen of your iPhone, so that the automation can start from anywhere.", "MirrorHand geht am iPhone zum Home-Bildschirm, damit die Automation überall beginnen kann."],
  "teach.2": ["Do what it should do, with mouse and keyboard in the iPhone window. MirrorHand does not see what you touch on the iPhone itself.", "Mach vor, was sie tun soll, mit Maus und Tastatur im iPhone-Fenster. Was du am iPhone selbst berührst, sieht MirrorHand nicht."],
  "teach.3": ["Come back and click Done.", "Komm zurück und klicke auf Fertig."],
  "teach.on": ["Recording", "Aufnahme"],
  "teach.on.note": ["Show it once in the iPhone window. You can take your time.", "Mach es im iPhone-Fenster einmal vor. Du kannst dir Zeit lassen."],
  "teach.done": ["Done", "Fertig"],
  "teach.cancel": ["Discard", "Verwerfen"],
  "teach.cancel.ask": ["Discard the recording?", "Aufnahme verwerfen?"],
  "teach.nothing": ["Nothing was recorded.", "Es wurde nichts aufgenommen."],
  "teach.name": ["Name the Automation", "Automation benennen"],
  "trial.skill": ["Now Without You", "Jetzt ohne dich"],
  "trial.skill.note": ["MirrorHand repeats it once by itself. If that works, the automation is saved. It stops before a step that sends, buys or deletes something, but it recognizes only words and no symbols. So look at the steps first.", "MirrorHand macht es einmal allein. Klappt das, ist die Automation gespeichert. Vor einem Schritt, der etwas sendet, kauft oder löscht, hört es auf. Es erkennt aber nur Wörter, keine Symbole. Sieh die Schritte darum vorher durch."],
  "trial.skill.parts": ["It Works, but Not Yet in One Go", "Es klappt, aber noch nicht am Stück"],
  "trial.skill.parts.note": ["One more trial run from the beginning, then the automation is saved.", "Noch ein Probelauf von Anfang an, dann ist die Automation gespeichert."],
  "trial.skill.start": ["Trial Run", "Probelauf"],
  "trial.skill.ok": ["“{0}” Is Saved", "«{0}» ist gespeichert"],
  "trial.skill.bad": ["It is not saved yet. Change the step or record it again.", "Gespeichert ist sie noch nicht. Ändere den Schritt oder mach es noch einmal vor."],
  ONLY_ONCE: ["The trial run ended before a step that sends, buys or deletes something. You have just done that yourself.", "Der Probelauf hat vor einem Schritt aufgehört, der etwas sendet, kauft oder löscht. Den hast du eben selbst gemacht."],
  run: ["Run", "Ausführen"],
  runs: ["Running", "Läuft"],
  ran: ["“{0}” Is Done", "«{0}» ist fertig"],
  stop: ["Stop", "Anhalten"],
  stopped: ["Stopped.", "Angehalten."],
  "run.begins": ["It is about to begin.", "Es geht gleich los."],
  "run.stopped": ["Stopped at Step {0} of {1}", "Angehalten bei Schritt {0} von {1}"],
  "run.fixes": ["The App Has Changed", "Die App hat sich verändert"],
  "run.fixes.note": ["MirrorHand managed anyway. Adapt these steps, so that it works next time, too:", "Es ging trotzdem. Passe diese Schritte an, damit es auch nächstes Mal klappt:"],
  "run.fixes.take": ["Adapt", "Anpassen"],
  "run.busy": ["“{0}” is still running.", "«{0}» läuft noch."],
  "ran.not": ["“{0}” stopped before its end.", "«{0}» ist nicht bis zum Ende gekommen."],
  "run.failed": ["This Did Not Work", "Das hat nicht geklappt"],
  "run.here": ["Continue from Here", "Ab hier weiter"],
  "run.over": ["Start Over", "Von vorn"],
  "run.skip": ["Skip This Step", "Schritt überspringen"],
  "run.next": ["Go On with the Next Step", "Weiter mit dem nächsten Schritt"],
  "run.again": ["Do This Step Again", "Schritt noch einmal"],
  "run.sent": ["This step may already have been done. Look at the iPhone first.", "Vielleicht ist dieser Schritt schon ausgeführt. Schau zuerst auf das iPhone."],
  NOT_FOUND: ["This is not on the screen.", "Das steht nicht auf dem Bildschirm."],
  AMBIGUOUS: ["This is on the screen more than once.", "Das steht mehrmals auf dem Bildschirm."],
  NOT_REACHED: ["The next page did not appear.", "Die nächste Seite ist nicht erschienen."],
  NO_EFFECT: ["The iPhone did not do what it should.", "Das iPhone hat nicht getan, was es sollte."],
  NOTHING_DONE: ["Nothing on this page fits the automation.", "Auf dieser Seite passt nichts zur Automation."],
  NOT_APPROVED: ["You did not allow this step.", "Du hast diesen Schritt nicht erlaubt."],
  STOPPED: ["You have taken over.", "Du hast übernommen."],
  NO_PICTURE: ["No iPhone is connected.", "Es ist kein iPhone verbunden."],
  BAD_SKILL: ["MirrorHand does not understand this.", "Das versteht MirrorHand nicht."],
  BAD_INPUT: ["Something is missing.", "Es fehlt etwas."],
  SKILL_EXISTS: ["There already is an automation with this name.", "Es gibt schon eine Automation mit diesem Namen."],
  SKILL_NOT_SAVED: ["Windows did not let MirrorHand save the file.", "Windows hat das Speichern verhindert."],
  edit: ["Edit", "Bearbeiten"],
  "edit.note": ["Click a step to change it. Drag it by the grip on the right, or move it there with the arrow keys.", "Klicke auf einen Schritt, um ihn zu ändern. Ziehe ihn rechts am Griff, oder verschiebe ihn dort mit den Pfeiltasten."],
  save: ["Save", "Sichern"],
  saved: ["Saved.", "Gesichert."],
  done: ["Done", "Fertig"],
  next: ["Next", "Weiter"],
  change: ["Change", "Ändern"],
  "change.what": ["Change: {0}", "Ändern: {0}"],

  // What a step does, in the list and in the editor
  "step.quoted": ["“{0}”", "«{0}»"],
  "step.place": ["a place on the screen", "eine Stelle auf dem Bildschirm"],
  "step.maybe": ["Only If It Is There", "Nur, wenn es da ist"],
  "step.maybe.note": ["Otherwise the automation goes on with the next step.", "Sonst geht es mit dem nächsten Schritt weiter."],
  "step.open": ["Open {0}", "{0} öffnen"],
  "step.home": ["Go to the Home Screen", "Zum Home-Bildschirm"],
  "step.back": ["Go back", "Zurück"],
  "step.apps": ["Open the App Switcher", "App-Umschalter öffnen"],
  "step.tap": ["Tap {0}", "Auf {0} tippen"],
  "step.hold": ["Touch and hold {0}", "Auf {0} gedrückt halten"],
  "step.double": ["Double-tap {0}", "Doppelt auf {0} tippen"],
  "step.type": ["Type {0}", "{0} schreiben"],
  "step.paste": ["Paste {0}", "{0} einfügen"],
  "step.clear": ["Clear the text field", "Textfeld leeren"],
  "step.key": ["Press {0}", "Taste {0} drücken"],
  "step.set.on": ["Turn on {0}", "{0} einschalten"],
  "step.set.off": ["Turn off {0}", "{0} ausschalten"],
  "step.scroll.down": ["Scroll down", "Nach unten scrollen"],
  "step.scroll.up": ["Scroll up", "Nach oben scrollen"],
  "step.scroll.to": ["Scroll to {0}", "Bis {0} scrollen"],
  "step.flick.left": ["Swipe left", "Nach links wischen"],
  "step.flick.right": ["Swipe right", "Nach rechts wischen"],
  "step.flick.up": ["Swipe up", "Nach oben wischen"],
  "step.flick.down": ["Swipe down", "Nach unten wischen"],
  "step.swipe": ["Swipe across the screen", "Über den Bildschirm wischen"],
  "step.drag": ["Move {0} to {1}", "{0} auf {1} ziehen"],
  "step.pinch.out": ["Zoom in", "Vergrößern"],
  "step.pinch.in": ["Zoom out", "Verkleinern"],
  "step.expect": ["Wait for {0}", "Auf {0} warten"],
  "step.gone": ["Wait until {0} is gone", "Warten, bis {0} weg ist"],
  "step.wait": ["Wait {0} s", "{0} s warten"],
  "step.close": ["Close {0}", "{0} schliessen"],
  "step.close.front": ["Close the app in front", "Die App schliessen, die vorne ist"],
  "step.pick": ["Turn the wheel to {0}", "Das Rad auf {0} drehen"],
  "step.rotate.left": ["Turn the app to the left", "Die App nach links drehen"],
  "step.rotate.right": ["Turn the app to the right", "Die App nach rechts drehen"],
  "step.rotate.upright": ["Turn the app upright", "Die App ins Hochformat drehen"],
  "step.pause": ["Leave the iPhone to the person", "Das iPhone dem Menschen überlassen"],
  "step.status": ["Check the connection", "Verbindung prüfen"],
  "step.connect": ["Connect the iPhone", "iPhone verbinden"],
  "step.look": ["Look at the screen", "Bildschirm ansehen"],
  "step.read": ["Read the screen", "Bildschirm lesen"],
  "step.find": ["Look for {0}", "Nach {0} suchen"],
  "step.skill": ["Run {0}", "{0} ausführen"],
  "step.name": ["Name the symbol {0}", "Symbol {0} benennen"],
  "step.add": ["Add Step", "Schritt hinzufügen"],
  "step.change": ["Change Step", "Schritt ändern"],
  "step.remove": ["Remove: {0}", "Entfernen: {0}"],
  "step.move": ["Move: {0}", "Verschieben: {0}"],
  "step.kind": ["Step", "Schritt"],
  "step.way": ["How", "Wie"],
  "step.what": ["Text on the Screen", "Text auf dem Bildschirm"],
  "step.what.hint": ["For example Done", "Zum Beispiel Fertig"],
  "step.app": ["App or Web Address", "App oder Webadresse"],
  "step.app.hint": ["For example Settings", "Zum Beispiel Einstellungen"],
  "step.text": ["Text", "Text"],
  "step.text.note": ["Write {title}, and the automation asks for this text at every run.", "Schreib {titel}, dann fragt die Automation bei jedem Lauf nach diesem Text."],
  "step.switch": ["Name of the Switch", "Name des Schalters"],
  "step.switch.hint": ["For example Wi-Fi", "Zum Beispiel WLAN"],
  "step.key.which": ["Keys", "Tasten"],
  "step.key.which.note": ["Such as enter, esc, tab or cmd+a", "Etwa enter, esc, tab oder cmd+a"],
  "step.time": ["How Long", "Wie lange"],
  "step.seconds": ["{0} s", "{0} s"],
  "step.other.line": ["Line", "Zeile"],
  "step.other.line.note": ["In the language of the file. The automation is checked when you save it.", "In der Sprache der Datei. Beim Sichern wird die Automation geprüft."],
  "kind.tap": ["Tap", "Tippen"],
  "kind.open": ["Open App", "App öffnen"],
  "kind.type": ["Type Text", "Text schreiben"],
  "kind.set": ["Flip a Switch", "Schalter stellen"],
  "kind.scroll": ["Scroll", "Scrollen"],
  "kind.expect": ["Wait for a Text", "Auf einen Text warten"],
  "kind.gone": ["Wait until a Text Is Gone", "Warten, bis ein Text weg ist"],
  "kind.wait": ["Wait", "Zeit abwarten"],
  "kind.key": ["Press Keys", "Tasten drücken"],
  "kind.home": ["Home Screen", "Home-Bildschirm"],
  "kind.back": ["Back", "Zurück"],
  "kind.apps": ["App Switcher", "App-Umschalter"],
  "kind.hold": ["Touch and Hold", "Gedrückt halten"],
  "kind.double": ["Double-Tap", "Doppelt tippen"],
  "kind.clear": ["Clear Text Field", "Textfeld leeren"],
  "kind.paste": ["Paste Text", "Text einfügen"],
  "kind.other": ["Another Step", "Anderer Schritt"],
  "way.on": ["On", "Ein"],
  "way.off": ["Off", "Aus"],
  "way.down": ["Down", "Nach unten"],
  "way.up": ["Up", "Nach oben"],
  "way.to": ["To a Text", "Bis zu einem Text"],

  // When a skill runs by itself
  plan: ["Schedule", "Zeitplan"],
  "plan.note": ["Runs only while MirrorHand is open, the iPhone is mirrored and nobody is using it. What is missed is not made up for.", "Läuft nur, wenn MirrorHand offen ist, das iPhone gespiegelt wird und es gerade niemand benutzt. Verpasstes wird nicht nachgeholt."],
  "plan.none": ["Not Possible Here", "Hier nicht möglich"],
  "plan.none.note": ["This automation asks for a password or a code. MirrorHand never stores one.", "Diese Automation fragt nach einem Passwort oder einem Code. So etwas speichert MirrorHand nie."],
  "plan.add": ["Add Schedule", "Zeitplan hinzufügen"],
  "plan.change": ["Change Schedule", "Zeitplan ändern"],
  "plan.delete": ["Delete", "Löschen"],
  "plan.at": ["At a Time", "Zu einer Zeit"],
  "plan.again": ["Again and Again", "Immer wieder"],
  "plan.time": ["Time", "Uhrzeit"],
  "plan.each": ["Every", "Alle"],
  "plan.days": ["Days", "Tage"],
  "plan.daily": ["Every Day", "Jeden Tag"],
  "plan.weekdays": ["On Weekdays", "Montag bis Freitag"],
  "plan.every": ["Every {0}", "Alle {0}"],
  "plan.next": ["Next: {0}", "Nächstes Mal: {0}"],
  "plan.done": ["Last: {0}", "Zuletzt: {0}"],
  "plan.missed": ["{0}: did not run.", "{0}: nicht gelaufen."],
  "plan.failed": ["{0}: stopped.", "{0}: angehalten."],
  BAD_SCHEDULE: ["This schedule does not work.", "Dieser Zeitplan geht nicht."],

  // What has happened
  history: ["History", "Verlauf", "sessions sitzungen log journal protokoll replay film video wiedergabe compare vergleichen bug report issue github fehlerbericht problem melden"],
  "history.note": ["Everything that an AI or you did on the iPhone with MirrorHand, step by step. It stays on this PC.", "Alles, was eine KI oder du mit MirrorHand am iPhone gemacht hast, Schritt für Schritt. Es bleibt auf diesem PC."],
  replay: ["Replay", "Wiedergabe"],
  compare: ["Comparison", "Vergleich"],
  "compare.with": ["Compare", "Vergleichen"],
  "compare.note": ["Shows both sessions side by side and marks what has changed.", "Zeigt beide Sitzungen nebeneinander und markiert, was sich geändert hat."],
  "compare.to": ["Compared with: {0}", "Verglichen mit: {0}"],
  "compare.end": ["End Comparison", "Vergleich beenden"],
  report: ["Bug Report", "Fehlerbericht"],
  "report.about": ["MirrorHand writes a draft from the last steps of this session, with pictures. It sends nothing.", "MirrorHand schreibt aus den letzten Schritten dieser Sitzung einen Entwurf mit Bildern. Gesendet wird nichts."],
  "report.title": ["What Went Wrong?", "Was ging schief?"],
  "report.title.note": ["Optional. This becomes the title.", "Freiwillig. Das wird der Titel."],
  "report.title.hint": ["The app shows an empty page", "Die App zeigt eine leere Seite"],
  "report.film": ["Film of the Last Steps", "Film der letzten Schritte"],
  "report.film.note": ["Shows everything that was on the screen.", "Zeigt alles, was auf dem Bildschirm war."],
  "report.make": ["Write Draft", "Entwurf schreiben"],
  "report.made": ["Read it before you publish it: pictures and texts can hold something private. On GitHub, paste the text into a new issue and drag the pictures from the folder into it.", "Lies ihn, bevor du ihn veröffentlichst: Bilder und Texte können Privates enthalten. Auf GitHub fügst du den Text in ein neues Issue ein und ziehst die Bilder aus dem Ordner dazu."],
  "report.show": ["Open Folder", "Ordner öffnen"],
  copy: ["Copy Text", "Text kopieren"],
  copied: ["Copied.", "Kopiert."],
  NOT_WRITTEN: ["Windows did not let MirrorHand save the file.", "Windows hat das Speichern verhindert."],

  // Usage and speed
  usage: ["Usage & Speed", "Verbrauch & Tempo", "tokens cost kosten sessions sitzungen history verlauf statistics statistik"],
  sessions: ["Sessions", "Sitzungen", "history verlauf"],
  "sessions.none": ["No Sessions Yet", "Noch keine Sitzungen"],
  "sessions.none.note": ["Every time an AI uses your iPhone, a session appears here.", "Jedes Mal, wenn eine KI dein iPhone bedient, erscheint hier eine Sitzung."],
  "session.gone": ["This Session Is No Longer Here", "Diese Sitzung gibt es hier nicht mehr"],
  typical: ["Typical", "Typisch"],
  "tokens.session": ["Tokens per Session", "Tokens pro Sitzung", "usage verbrauch cost kosten"],
  "tokens.step": ["Tokens per Step", "Tokens pro Schritt"],
  "tokens.note": ["Estimated. Only the maker of the AI knows the exact number.", "Geschätzt. Die genaue Zahl kennt nur der Hersteller der KI."],
  speed: ["Time per Step", "Zeit pro Schritt", "speed tempo delay verzögerung latency quick schnell"],
  "speed.note": ["From the start of a step until the finger touches, the picture changes and stands still.", "Vom Beginn eines Schritts, bis der Finger tippt, das Bild sich ändert und stillsteht."],
  "speed.touch": ["Touch", "Berührung"],
  "speed.change": ["First Change", "Erste Änderung"],
  "speed.still": ["Standstill", "Stillstand"],
  "session.by": ["Session with {0}", "Sitzung mit {0}"],
  "session.own": ["Your Session", "Deine Sitzung"],
  steps: ["{0} step|{0} steps", "{0} Schritt|{0} Schritte"],
  tokens: ["{0} token|{0} tokens", "{0} Token|{0} Tokens"],
  errors: ["{0} error|{0} errors", "{0} Fehler|{0} Fehler"],

  // Settings
  settings: ["Settings", "Einstellungen", "preferences options optionen"],
  general: ["General", "Allgemein"],
  language: ["Language", "Sprache", "deutsch german english englisch"],
  "language.note": ["Automatic follows Windows.", "Automatisch folgt Windows."],
  "language.auto": ["Automatic", "Automatisch"],
  autostart: ["Start with Windows", "Mit Windows starten", "autostart login anmelden boot"],
  auto_connect: ["Connect Automatically", "Automatisch verbinden", "bluetooth mirroring spiegeln"],
  "auto_connect.note": ["After a short break, while your iPhone is unlocked.", "Nach einem kurzen Unterbruch, solange dein iPhone entsperrt ist."],
  type_pin: ["Enter the PIN Automatically", "PIN automatisch eingeben", "code mirroring airplay spiegeln"],
  "type_pin.note": ["When your iPhone asks for it while you connect.", "Wenn dein iPhone beim Verbinden danach fragt."],
  media: ["Picture and Sound", "Bild und Ton"],
  picture: ["Picture", "Bild", "size größe resolution auflösung quality qualität delay verzögerung"],
  "picture.note": ["Smaller is quicker, larger is sharper.", "Kleiner ist schneller, größer ist schärfer."],
  "picture.fast": ["Fast", "Schnell"],
  "picture.balanced": ["Balanced", "Ausgewogen"],
  "picture.sharp": ["Sharp", "Scharf"],
  sound: ["Play Sound on This PC", "Ton am PC abspielen", "audio lautsprecher speaker music musik volume"],
  brightness: ["Dim the iPhone", "iPhone abdunkeln", "brightness helligkeit battery akku display"],
  "brightness.note": ["Only while it is mirrored. Saves battery.", "Nur beim Spiegeln. Das spart Akku."],
  "brightness.level": ["Brightness", "Helligkeit"],
  keyboard: ["Keyboard", "Tastatur"],
  shortcuts: ["Shortcuts", "Tastenkürzel"],
  "shortcuts.note": [
    "Click a shortcut and press the new keys, with Ctrl, Alt or an F key. Esc cancels, Backspace removes it. “Show or Hide” works everywhere, the others in the iPhone window.",
    "Klicke auf ein Kürzel und drücke die neuen Tasten, mit Strg, Alt oder einer F-Taste. Esc bricht ab, die Rücktaste entfernt es. «Ein- und ausblenden» gilt überall, die anderen im iPhone-Fenster.",
  ],
  "shortcut.window": ["Show or Hide the iPhone", "iPhone ein- und ausblenden", "hotkey shortcut tastenkürzel"],
  "shortcut.home": ["Home Screen", "Home-Bildschirm", "hotkey shortcut tastenkürzel"],
  "shortcut.apps": ["App Switcher", "App-Umschalter", "hotkey shortcut tastenkürzel"],
  "shortcut.search": ["Search on the iPhone", "Suche am iPhone", "hotkey shortcut tastenkürzel spotlight"],
  "shortcut.lock": ["Lock", "Sperren", "hotkey shortcut tastenkürzel"],
  "shortcut.quieter": ["Quieter", "Leiser", "hotkey shortcut tastenkürzel volume lautstärke"],
  "shortcut.louder": ["Louder", "Lauter", "hotkey shortcut tastenkürzel volume lautstärke"],
  "shortcut.taken": ["These keys already belong to “{0}”.", "Diese Tasten gehören schon zu «{0}»."],
  notify: ["Notifications", "Mitteilungen"],
  "notify.note": ["For example, when your iPhone is connected.", "Zum Beispiel, wenn dein iPhone verbunden ist."],
  "notify.phone": ["Notify on the iPhone", "Am iPhone melden", "notifications mitteilungen benachrichtigungen"],
  "notify.pc": ["Notify on This PC", "An diesem PC melden", "notifications mitteilungen benachrichtigungen toast"],
  rest: ["When Nobody Is Here", "Wenn niemand da ist"],
  idle_pause: ["Pause AIs", "KI pausieren", "idle inactive inaktiv break pause security sicherheit"],
  "idle_pause.note": ["Once neither you nor an AI has used the iPhone for this long. After that, an AI needs your “Resume”.", "Sobald so lange weder du noch eine KI das iPhone benutzt hat. Danach braucht eine KI dein «Fortsetzen»."],
  never: ["Never", "Nie"],
  chat: ["Chat in the iPhone Window", "Chat im iPhone-Fenster"],
  "chat.ai": ["Who Answers", "Wer antwortet", "claude codex chat ai ki"],
  "chat.claude.model": ["Claude: Model", "Claude: Modell", "chat fable opus sonnet haiku"],
  "chat.claude.effort": ["Claude: Thinking", "Claude: Denkaufwand", "chat effort speed tempo tokens"],
  "chat.codex.model": ["Codex: Model", "Codex: Modell", "chat gpt"],
  "chat.codex.effort": ["Codex: Thinking", "Codex: Denkaufwand", "chat effort speed tempo tokens"],
  "chat.note": ["More thinking takes longer and uses more tokens.", "Mehr Denkaufwand dauert länger und braucht mehr Tokens."],
  "chat.same.claude": ["As in Claude Code", "Wie in Claude Code"],
  "chat.same.codex": ["As in Codex", "Wie in Codex"],
  "chat.none": ["Connect an AI Program", "KI-Programm verbinden"],
  "chat.none.note": ["The chat needs Claude Code or Codex.", "Der Chat braucht Claude Code oder Codex."],
  "effort.minimal": ["Minimal", "Minimal"],
  "effort.low": ["Low", "Niedrig"],
  "effort.medium": ["Medium", "Mittel"],
  "effort.high": ["High", "Hoch"],
  "effort.xhigh": ["Very High", "Sehr hoch"],
  "effort.max": ["Maximum", "Maximal"],

  // Approvals and privacy
  approvals: ["Approvals & Privacy", "Freigaben & Datenschutz", "permissions berechtigungen security sicherheit allow erlauben"],
  may: ["What an AI May Do", "Was eine KI darf"],
  "may.note": ["With “Ask”, the AI stops before it does this and waits for your answer.", "Bei «Fragen» hält die KI vorher an und wartet auf deine Antwort."],
  "may.ask": ["Ask", "Fragen"],
  "may.allow": ["Allow", "Erlauben"],
  "may.never": ["Never", "Nie"],
  "may.send": ["Send Messages", "Nachrichten senden", "mail whatsapp sms reply antworten"],
  "may.pay": ["Buy and Pay", "Kaufen und bezahlen", "money geld order bestellen book buchen"],
  "may.delete": ["Delete", "Löschen", "remove entfernen"],
  "may.post": ["Publish", "Veröffentlichen", "post share teilen story"],
  "may.call": ["Make Calls", "Anrufen", "phone facetime telefonieren"],
  "may.account": ["Change Accounts", "Konten ändern", "password passwort login anmelden"],
  "may.account.note": ["Create, change or delete them", "Anlegen, ändern oder löschen"],
  "may.logout": ["Sign Out", "Abmelden", "logout"],
  "may.reset": ["Reset", "Zurücksetzen", "erase"],
  "may.limit": ["Ignore Screen Time", "Bildschirmzeit ignorieren", "limit downtime auszeit"],
  "may.connection": ["Cut the Connection", "Verbindung trennen", "bluetooth wlan wi-fi network netzwerk airplane flugmodus"],
  "may.connection.note": ["After that, MirrorHand cannot use the iPhone any more", "Danach kann MirrorHand das iPhone nicht mehr bedienen"],
  hide: ["Hidden from AIs", "Vor KIs verborgen"],
  "hide.note": ["The AI gets a placeholder such as [mail 1]. It can tap it, but never learns what is behind it.", "Die KI bekommt einen Platzhalter wie [mail 1]. Sie kann ihn antippen, erfährt aber nie, was dahintersteht."],
  "hide.phone": ["Phone Numbers", "Telefonnummern", "mask privacy verbergen"],
  "hide.mail": ["E-mail Addresses", "E-Mail-Adressen", "mask privacy verbergen"],
  "hide.card": ["Card Numbers", "Kartennummern", "mask privacy verbergen credit kredit"],
  "hide.iban": ["Account Numbers", "Kontonummern", "mask privacy verbergen iban bank"],
  "hide.id": ["Social Security Numbers", "Sozialversicherungsnummern", "mask privacy verbergen ahv ssn"],
  "hide.code": ["Codes and Passwords", "Codes und Passwörter", "mask privacy verbergen pin tan"],
  "hide.notice": ["Notifications on the Screen", "Mitteilungen auf dem Bildschirm", "mask privacy verbergen banner lock screen sperrbildschirm"],
  kept: ["On This PC", "Auf diesem PC"],
  journal: ["Record Sessions", "Sitzungen aufzeichnen", "history verlauf log protokoll"],
  "journal.note": ["For 7 days, at most 500 MB. They stay on this PC.", "7 Tage lang, höchstens 500 MB. Sie bleiben auf diesem PC."],
  "journal.typed": ["Record Typed Texts", "Getippte Texte aufzeichnen", "history verlauf log protokoll"],
  "journal.typed.note": ["Otherwise only how long they were.", "Sonst nur, wie lang sie waren."],
  notices: ["Read Notifications", "Mitteilungen lesen", "notifications benachrichtigungen bluetooth app apps"],
  "notices.note": ["From the iPhone over Bluetooth. MirrorHand does not store them.", "Vom iPhone über Bluetooth. MirrorHand speichert sie nicht."],
  music: ["Music and Battery", "Musik und Akku", "bluetooth playing track song titel lied charge level ladestand akkustand"],
  "music.note": ["What the iPhone plays and how full it is, over Bluetooth. MirrorHand does not store it.", "Was das iPhone spielt und wie voll es ist, über Bluetooth. MirrorHand speichert es nicht."],
  "notices.apps": ["Notifications by App", "Mitteilungen je App"],
  "notices.apps.note": ["An app appears here with its first notification. MirrorHand stores only its name.", "Eine App erscheint hier mit ihrer ersten Mitteilung. MirrorHand speichert nur ihren Namen."],
  "notices.apps.none": ["No notification has come yet.", "Noch ist keine Mitteilung gekommen."],
  messages: ["Messages", "Nachrichten", "sms imessage bluetooth send senden phone link smartphone-link"],
  "messages.note": ["Read and send them on this PC. MirrorHand does not store them, and an AI has to ask you each time. On the iPhone: Settings > Bluetooth > (i) next to this PC > Show Notifications.", "Auf diesem PC lesen und senden. MirrorHand speichert sie nicht, und eine KI muss dich jedes Mal fragen. Am iPhone: Einstellungen > Bluetooth > (i) neben diesem PC > Mitteilungen anzeigen."],
  contacts: ["Contacts", "Kontakte", "names numbers namen nummern bluetooth address book adressbuch"],
  "contacts.note": ["Names and numbers, to find who gets a message. MirrorHand does not store them. On the iPhone: Settings > Bluetooth > (i) next to this PC > Sync Contacts.", "Namen und Nummern, um Empfänger zu finden. MirrorHand speichert sie nicht. Am iPhone: Einstellungen > Bluetooth > (i) neben diesem PC > Kontakte synchronisieren."],

  // AI programs
  clients: ["AI Programs", "KI-Programme", "claude codex chatgpt gemini cursor mcp agent"],
  programs: ["On This PC", "Auf diesem PC", "claude codex chatgpt gemini cursor mcp connect verbinden"],
  "programs.note": ["Connect a program, then ask it for something on your iPhone, for example “What does the weather app say about tomorrow?”", "Verbinde ein Programm und bitte es dann um etwas an deinem iPhone, zum Beispiel «Was sagt die Wetter-App über morgen?»."],
  "programs.missing": ["Not on This PC", "Nicht auf diesem PC"],
  "programs.none": ["No AI Program Found", "Kein KI-Programm gefunden"],
  "programs.none.note": ["MirrorHand works with {0}. Install one of them and come back.", "MirrorHand arbeitet mit {0}. Installiere eines davon und komm wieder."],
  "client.connected": ["Connected", "Verbunden"],
  "client.open": ["Not Connected", "Nicht verbunden"],
  "client.outdated": ["Uses an Older MirrorHand", "Benutzt ein älteres MirrorHand"],
  "client.problem": ["Cannot Be Connected", "Lässt sich nicht verbinden"],
  "client.connect": ["Connect", "Verbinden"],
  "client.disconnect": ["Disconnect", "Trennen"],
  "client.renew": ["Update", "Erneuern"],
  AI_NOT_INSTALLED: ["Install this program and start it once.", "Installiere dieses Programm und starte es einmal."],
  NAME_TAKEN: ["This program already has another server called “mirrorhand”.", "Dieses Programm hat schon einen anderen Server namens «mirrorhand»."],
  SETTINGS_BUSY: ["Another program is using these settings. Close it and try again.", "Ein anderes Programm benutzt diese Einstellungen gerade. Schließe es und versuche es noch einmal."],
  SETTINGS_DAMAGED: ["The settings of this program cannot be read. MirrorHand leaves them as they are.", "Die Einstellungen dieses Programms sind nicht lesbar. MirrorHand lässt sie, wie sie sind."],

  // Diagnosis
  doctor: ["Diagnosis", "Diagnose", "help hilfe repair reparieren trouble störung"],
  "doctor.fix": ["Fix Problem", "Problem beheben", "help hilfe repair reparieren bluetooth firewall wlan wi-fi vpn"],
  "doctor.again": ["Check Again", "Erneut prüfen"],
  "doctor.ok": ["All Is Well", "Alles in Ordnung"],
  "doctor.ok.note": ["MirrorHand sees your iPhone and can use it.", "MirrorHand sieht dein iPhone und kann es bedienen."],
  "doctor.works": ["This can take a few minutes. Windows may ask you for permission.", "Das kann ein paar Minuten dauern. Vielleicht fragt Windows dich um Erlaubnis."],
  "doctor.fixed": ["Repaired: {0}", "Behoben: {0}"],
  "doctor.failed": ["The repair did not work.", "Die Reparatur hat nicht geklappt."],
  "doctor.hints": ["Worth a Look", "Hinweise"],
  trial: ["Test the Connection", "Verbindung testen", "speed tempo delay verzögerung touch typing tippen"],
  "trial.note": ["MirrorHand opens the search on your iPhone, types and touches. This takes about 5 seconds.", "MirrorHand öffnet am iPhone die Suche, schreibt und tippt. Das dauert etwa 5 Sekunden."],
  "trial.start": ["Test", "Testen"],
  "trial.ok": ["The connection works.", "Die Verbindung funktioniert."],
  "trial.bad": ["Something did not work.", "Etwas hat nicht funktioniert."],
  "doctor.checks": ["All Checks", "Alle Prüfungen", "bluetooth firewall wlan wi-fi vpn"],
  "doctor.count": ["{0} of {1} passed", "{0} von {1} bestanden"],

  // About and update
  about: ["About & Update", "Über & Update", "version"],
  version: ["Version {0}", "Version {0}"],
  update: ["Look for Updates", "Nach Updates suchen", "new neu version aktualisieren"],
  "update.note": ["Only this button asks GitHub for a new version. MirrorHand never does it by itself.", "Nur dieser Knopf fragt GitHub nach einer neuen Version. Von selbst tut MirrorHand das nie."],
  "update.none": ["MirrorHand is up to date.", "MirrorHand ist auf dem neuesten Stand."],
  "update.found": ["Version {0} is here.", "Version {0} ist da."],
  "update.size": ["{0} MB. MirrorHand restarts afterwards.", "{0} MB. Danach startet MirrorHand neu."],
  "update.install": ["Update Now", "Jetzt aktualisieren"],
  "update.loads": ["Loading Version {0}", "Version {0} wird geladen"],
  "update.loads.note": ["MirrorHand then installs it and comes back by itself.", "Danach installiert MirrorHand sie und kommt von selbst wieder."],
  UPDATE_FAILED: ["GitHub cannot be reached. Try again later.", "GitHub ist nicht erreichbar. Versuche es später noch einmal."],
  UPDATE_REFUSED: ["This update is damaged or not genuine. Nothing was installed.", "Dieses Update ist beschädigt oder nicht echt. Es wurde nichts installiert."],
  licence: ["License", "Lizenz", "licence source code quelltext copyright"],
  "licence.note": ["Source available: you may read, use and change it, but not build a competing product with it.", "Source available: Du darfst den Quellcode lesen, benutzen und ändern, aber kein Konkurrenzprodukt daraus machen."],

  // Devices
  devices: ["Devices", "Geräte", "iphone"],
  mine: ["My iPhones", "Meine iPhones"],
  "mine.none": ["No iPhone yet. Connect one, and it appears here.", "Noch kein iPhone. Verbinde eines, dann erscheint es hier."],
  "connect.more": ["Connect Another iPhone", "Weiteres iPhone verbinden"],
  layout: ["Keyboard Layout", "Tastaturbelegung", "qwerty qwertz language sprache type tippen"],
  "layout.note": ["The same as on the iPhone under General › Keyboard › Hardware Keyboard", "Dieselbe wie auf dem iPhone unter Allgemein › Tastatur › Hardwaretastatur"],
  "device.model": ["Model", "Modell"],
  "device.display": ["Display", "Display"],
  "device.last": ["Last Connected", "Zuletzt verbunden"],
  "device.use": ["Use This iPhone", "Dieses iPhone benutzen"],
  "device.used": ["{0} is in use now.", "{0} wird jetzt benutzt."],
  "device.forget": ["Remove iPhone", "iPhone entfernen"],
  "device.forget.ask": ["Remove {0}?", "{0} entfernen?"],
  "device.forget.note": ["MirrorHand forgets this iPhone and its keyboard layout. When you connect it again, it comes back to the list.", "MirrorHand vergisst dieses iPhone und seine Tastaturbelegung. Wenn du es wieder verbindest, kommt es zurück in die Liste."],
  "device.forgotten": ["iPhone removed.", "iPhone entfernt."],
  NO_DEVICE: ["This iPhone is no longer in the list.", "Dieses iPhone ist nicht mehr in der Liste."],
  "device.gone": ["This iPhone Is No Longer Here", "Dieses iPhone gibt es hier nicht mehr"],
};

export const LOCALE = document.documentElement.lang;
const GERMAN = LOCALE.startsWith("de");
const SHARP_S = !/-(CH|LI)$/.test(LOCALE);

/** say("steps", 3) is «3 steps». Numbers are written as usual in the region. */
export function say(key, ...values) {
  const text = WORDS[key][GERMAN ? 1 : 0];
  const [one, many = one] = text.split("|");
  const filled = (values[0] === 1 ? one : many).replace(/\{(\d)\}/g, (_, i) => (typeof values[i] === "number" ? number(values[i]) : values[i]));
  return local(filled);
}

/** German as it is written where the person lives. */
export const local = (text) => (SHARP_S ? text : text.replaceAll("ß", "ss"));

/** The right one of two texts that come from MirrorHand, { en, de }. */
export const either = (texts) => (GERMAN ? texts.de : texts.en);

export const known = (key) => Object.hasOwn(WORDS, key);

/** [words, detail] for «CODE detail», as MirrorHand writes a mistake down. Without words for this code, everything stays as it is. */
export function explain(problem) {
  const [code, ...detail] = problem.split(" ");
  return known(code) ? [say(code), detail.join(" ")] : [problem, ""];
}

/** What the search looks through for a row: its words, its remark and what else people might call it. */
export const findable = (key) => [say(key), known(`${key}.note`) ? say(`${key}.note`) : "", WORDS[key][2] ?? ""];

const FORMATS = {};
const format = (kind, options) => (FORMATS[JSON.stringify(options)] ??= new Intl[kind](LOCALE, options));

export const number = (value, digits = 0) => format("NumberFormat", { maximumFractionDigits: digits }).format(value);

/** «30 %», from 0.3 */
export const percent = (share) => format("NumberFormat", { style: "percent" }).format(share);

/** «64 ms» or «1.4 s» */
export const moment = (ms) => (ms < 1000 ? `${number(ms)}\u00a0ms` : `${number(ms / 1000, 1)}\u00a0s`);

/** «Today, 18:08 · 24 s · 1 error»: what is missing is left out, and a line ends only between two of them. */
export const facts = (...said) => said.filter(Boolean).map((words) => words.replaceAll(" ", "\u00a0")).join(" · ");

/** «3 min 20 s» */
export function duration(seconds) {
  const unit = (value, name) => format("NumberFormat", { style: "unit", unit: name, unitDisplay: "short", maximumFractionDigits: 0 }).format(value);
  if (seconds < 60) return unit(Math.max(1, seconds), "second");
  if (seconds < 3600) return unit(Math.round(seconds / 60), "minute");
  const minutes = Math.floor((seconds % 3600) / 60);
  return [unit(Math.floor(seconds / 3600), "hour"), minutes && unit(minutes, "minute")].filter(Boolean).join(" ");
}

/** «Today», «Tomorrow» or «Sat 20 Dec», from seconds since 1970. */
export function day(seconds) {
  const then = new Date(seconds * 1000);
  const midnight = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const days = Math.round((midnight(then) - midnight(new Date())) / 86400000);
  if (Math.abs(days) > 1) return format("DateTimeFormat", { weekday: "short", day: "numeric", month: "short" }).format(then);
  const near = format("RelativeTimeFormat", { numeric: "auto" }).format(days, "day");
  return near[0].toUpperCase() + near.slice(1);
}

/** «18:08» */
export const clock = (seconds) => format("DateTimeFormat", { hour: "numeric", minute: "2-digit" }).format(new Date(seconds * 1000));

/** «Today, 18:08» */
export const when = (seconds) => `${day(seconds)}, ${clock(seconds)}`;

/** Who uses the iPhone: the name of an AI, or what works there without one. */
export function actor(who) {
  if (!who) return say("ai");
  if (who.startsWith("Skill ")) return say("by.skill", who.slice(6));
  return who === "human" ? say("human") : who === "Website test" ? say("by.site") : who;
}

/** What an AI is doing, as the end of a sentence that begins with its name. Other programs may send a text of their own instead of a step. */
export function doing({ step, what, text }) {
  const key = `does.${step}`;
  if (what && known(`${key}.what`)) return say(`${key}.what`, step === "type" || step === "paste" ? Number(what) : what); // of a text only its length
  return known(key) ? say(key) : text || say("thinks");
}
