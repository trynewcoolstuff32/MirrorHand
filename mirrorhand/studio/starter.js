// SPDX-License-Identifier: FSL-1.1-MIT
/**
 * The skills that come with MirrorHand, in German. Their files are in English, because AI programs read them as well.
 *
 * Each key is a text of these files: title, description, or what an input is for. Once a file says something else, its English
 * text shows here until somebody translates it again, so that nothing outdated can stay.
 */

import { local, LOCALE } from "./words.js";

const GERMAN = {
  "New alarm": "Neuer Wecker",
  "Open a new alarm in the Clock app and give it a name. Ends before the time is set and saved.": "Öffnet in der Uhr-App einen neuen Wecker und gibt ihm einen Namen. Endet, bevor die Zeit eingestellt und gesichert ist.",
  "New event": "Neuer Termin",
  "Open a new event in the Calendar app and type its title. Ends before day and time are set and saved.": "Öffnet in der Kalender-App einen neuen Termin und schreibt seinen Titel. Endet, bevor Tag und Zeit eingestellt und gesichert sind.",
  "Today in the calendar": "Heute im Kalender",
  "Read the events of today in the Calendar app.": "Liest die Termine von heute in der Kalender-App.",
  "Call back": "Zurückrufen",
  "Call somebody back from the list of missed calls. Asks before it calls.": "Ruft jemanden aus der Liste der verpassten Anrufe zurück. Fragt vor dem Anruf.",
  "Missed calls": "Verpasste Anrufe",
  "Read the list of missed calls. Calls nobody.": "Liest die Liste der verpassten Anrufe. Ruft niemanden an.",
  "Fitness today": "Fitness heute",
  "Read the rings, the steps and the last workout in the Fitness app.": "Liest in der Fitness-App die Ringe, die Schritte und das letzte Training.",
  "Gallery for a story": "Galerie für eine Story",
  "Open the gallery for a new Instagram story. Choosing and publishing is left to you.": "Öffnet die Galerie für eine neue Instagram-Story. Auswählen und Veröffentlichen bleibt dir überlassen.",
  "News on LinkedIn": "Neues auf LinkedIn",
  "Read the notifications and the invitations on LinkedIn. Answers none of them.": "Liest die Mitteilungen und die Einladungen auf LinkedIn. Beantwortet keine davon.",
  "Mails from somebody": "Mails von jemandem",
  "Search the Mail app for a sender and read the list of what was found.": "Sucht in der Mail-App nach einem Absender und liest die Liste der Treffer.",
  "Inbox": "Posteingang",
  "Read the newest mails in the inbox: sender, time, subject and first lines.": "Liest die neuesten Mails im Posteingang: Absender, Zeit, Betreff und erste Zeilen.",
  "Reply to a mail": "Auf eine Mail antworten",
  "Reply to the newest mail of a sender in the inbox. Asks before it is sent.": "Beantwortet die neueste Mail eines Absenders im Posteingang. Fragt vor dem Senden.",
  "Recent messages": "Letzte Nachrichten",
  "Read the list of conversations in Messages: names, times and last messages.": "Liest die Liste der Gespräche in der Nachrichten-App: Namen, Zeiten und letzte Nachrichten.",
  "Write a message": "Nachricht schreiben",
  "Write to somebody in an existing conversation of Messages. Asks before it is sent.": "Schreibt jemandem in einem bestehenden Gespräch der Nachrichten-App. Fragt vor dem Senden.",
  "Morning briefing": "Überblick am Morgen",
  "Read the weather, the events of today and the newest mails.": "Liest das Wetter, die Termine von heute und die neuesten Mails.",
  "New note": "Neue Notiz",
  "Write a new note in the Notes app.": "Schreibt eine neue Notiz in der Notizen-App.",
  "New reminder": "Neue Erinnerung",
  "Write a new reminder. Ends before it is saved.": "Schreibt eine neue Erinnerung. Endet, bevor sie gesichert ist.",
  "Reminders of today": "Erinnerungen von heute",
  "Read the reminders that are due today.": "Liest die Erinnerungen, die heute fällig sind.",
  "Play a song": "Lied abspielen",
  "Search a song in Spotify and play it.": "Sucht ein Lied in Spotify und spielt es ab.",
  "Friends on Strava": "Freunde auf Strava",
  "Read the newest activities of the people you follow on Strava.": "Liest die neuesten Aktivitäten der Leute, denen du auf Strava folgst.",
  "TikTok feed": "TikTok-Feed",
  "Read who posted the next 5 videos on TikTok, with caption and counts.": "Liest, von wem die nächsten 5 Videos auf TikTok sind, mit Text und Zahlen.",
  "TikTok inbox": "TikTok-Posteingang",
  "Read the TikTok inbox: messages, new followers and activity.": "Liest den Posteingang von TikTok: Nachrichten, neue Follower und Aktivitäten.",
  "Start the timer": "Timer starten",
  "Start the timer of the Clock app with the time that was set there last.": "Startet den Timer der Uhr-App mit der Zeit, die dort zuletzt eingestellt war.",
  "Travel time": "Reisezeit",
  "Look up a place in Apple Maps and read its address, the distance and the time it takes by car.": "Sucht einen Ort in Apple Karten und liest seine Adresse, die Entfernung und die Fahrzeit mit dem Auto.",
  "Add a city to the weather": "Stadt zum Wetter hinzufügen",
  "Look up a city in the Weather app. Ends before it is added to the list.": "Sucht eine Stadt in der Wetter-App. Endet, bevor sie zur Liste kommt.",
  "Weather today": "Wetter heute",
  "Read the weather of today and of the next days in the Weather app.": "Liest in der Wetter-App das Wetter von heute und den nächsten Tagen.",
  "Recent chats": "Letzte Chats",
  "Read the list of chats in WhatsApp: names, times and last messages.": "Liest die Liste der Chats in WhatsApp: Namen, Zeiten und letzte Nachrichten.",
  "Write in WhatsApp": "In WhatsApp schreiben",
  "Write to somebody in an existing WhatsApp chat. Asks before it is sent.": "Schreibt jemandem in einem bestehenden Chat auf WhatsApp. Fragt vor dem Senden.",

  // What the inputs are for
  "the name of the alarm": "Name des Weckers",
  "the title of the event": "Titel des Termins",
  "the name or number as it stands in the list": "Name oder Nummer, genau wie in der Liste",
  "a name or an address": "Ein Name oder eine Adresse",
  "the name as it stands in the inbox": "Name, genau wie im Posteingang",
  "the reply, in one line": "Die Antwort, in einer Zeile",
  "the name as it stands in the list of conversations": "Name, genau wie in der Liste der Gespräche",
  "the name as it stands in the list of chats": "Name, genau wie in der Liste der Chats",
  "the message, in one line": "Die Nachricht, in einer Zeile",
  "first line of the note": "Erste Zeile der Notiz",
  "everything else, in one line": "Alles Weitere, in einer Zeile",
  "what you want to be reminded of": "Woran du erinnert werden möchtest",
  "the title as Spotify writes it": "Titel, wie Spotify ihn schreibt",
  "who sings it": "Wer es singt",
  "what is typed into the search, for example Bern": "Was in die Suche getippt wird, zum Beispiel Bern",
  "the line to touch in the list below it, as it stands there, for example Bern, Switzerland": "Die richtige Zeile in der Liste darunter, genau wie sie dort steht, zum Beispiel Bern, Schweiz",
};

export const known = (text) => Object.hasOwn(GERMAN, text);

/** The skill in the language of the person. Only with title and description as in our file: whoever changes them has words of their own. */
export function translated(skill) {
  const { title, description, inputs } = skill, german = (text) => (known(text) ? local(GERMAN[text]) : text);
  if (!LOCALE.startsWith("de") || !known(title) || !known(description)) return skill;
  return { ...skill, title: german(title), description: german(description), inputs: Object.fromEntries(Object.entries(inputs).map(([name, about]) => [name, german(about)])) };
}
