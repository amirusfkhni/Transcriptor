# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/) and the project uses [Semantic Versioning](https://semver.org/).

## [1.15.0] - 2026-12-28

### Added
- **Telegram's speech recognition (TinyASR), inside the app.** The new *Telegram* quality is by far the quickest: an
  hour of speech in a few minutes, on any computer, with a download of about 40 MB. In our small comparison on clear
  speech it wrote 8% of the Persian words wrong, where Turbo got 25% wrong; in English, Turbo stays ahead. It knows 75 languages, among them Kurdish,
  Kyrgyz and Odia, which are new in Transcriptor. Nothing else to install, and nothing is sent to Telegram.
- **Two models for one transcript.** *Settings → Transcription → Check with a second model* lets a Whisper model and
  Telegram's both listen. Where they differ, the app writes what the better one for that language heard and underlines
  it, and a right-click shows what the other one heard and lets you use it. About half of the mistakes that are left are
  among the underlined words.
- **F8 goes to the next word worth checking** and plays it.

### Improved
- **Persian, Hindi, Kazakh, Azerbaijani and Tamil** use Telegram's model when you choose them as the spoken language. For
  Persian it replaces a special Whisper model that turned out no better than Turbo, and slower; if you have that one
  (1.5 GB), you can delete it in *Settings → Manage models*. A switch under the language turns this off.
- **Live text and dictation** use Telegram's model when you have chosen the spoken language: quicker and more accurate
  than the small model before, and a smaller download.

## [1.14.0] - 2026-12-26

### Added
- **Transcriptor updates itself.** When a new version is out, a line in the window says so, with what's new. One click
  downloads it, checks it, installs it and opens the app again: the installed app, the portable one and the Mac app. It
  waits while you transcribe, record or correct, and nothing is downloaded before you click. *Settings → About → Check
  now* looks for a new version on the spot. (Earlier versions can't do this yet: install this one by hand, once.)
- **Offers to record calls.** When a call begins in Zoom, Teams, your browser or another program, a small window can ask
  whether to record it. Nothing is recorded until you say so. Off until you turn it on in *Settings → Calls and dictation*.
- **Dictate into any program.** Hold a shortcut, speak, and the text is typed where your cursor is, made on your
  computer. Text that can't be typed goes to the clipboard. Off until you turn it on.
- **Remembered voices.** The app can suggest the name of somebody it has heard before, marked *Ana?* until you say yes.
  Voices stay on your computer, and it remembers only the people you choose. Off until you turn it on.
- **Live captions**: while you record, *Captions* shows the live text in large letters, in a small window that stays above
  your other programs.
- **Hide names**: *Edit → Hide names…* saves a copy with people, places, email addresses and phone numbers replaced.
- **Highlights with labels and colours**, and **quotes** of one or several recordings exported by label, with who said
  them and when, as Word, a spreadsheet or Markdown.
- **Pauses marked in the text**, `(.)` and `(2 s)`, for verbatim transcripts.
- **Both languages in one file**: subtitles or a Word document with the original and its translation.
- **A graphics chip can help on ordinary laptops (experimental).** *Settings → General → Run on → Graphics chip* lets an
  Intel, AMD or Apple graphics chip do the listening part of the work. It is tested first and used only when it is right
  and clearly faster, and the processor takes over if it stops working. Off unless you choose it.
- Transcriptor can keep running as a small icon when you close its window. Off by default.
- If Transcriptor crashes, it offers to report what happened the next time you open it.

### Improved
- **Search finds a word however it is written**: with or without accents, with Arabic or Persian letters, the half-space
  or any digits, in transcripts, in the Library and in Find and replace.
- **The window stays responsive** while speakers are told apart and while a large Library is searched, and *Stop* works
  at once.
- **Long transcripts** open, zoom and undo two or more times faster.
- When files fail, the window says how many, and offers *Try again*. *Clear finished* keeps failed files.
- Problems are explained in plain words, with what to do: a full disk, a folder that can't be written to, a USB stick
  taken out, an empty file, too little memory. A folder that can't be written to is noticed before the work, not after.
- Screen recordings that keep the microphone in a second sound track are transcribed from the track that has sound.
- An NVIDIA card with too little memory for a model tries a smaller version of it before the processor is used.
- All downloads carry on where they stopped, and the computer stays awake while a model downloads.
- The Library and the queue keep your place and selection, and removing something from the Library can be undone.
- Export asks before it replaces a file.
- Clearer focus rings and better contrast in dark mode, names for screen readers, and every shortcut on one page (`F1`).

### Fixed
- **On a Mac, recording from a microphone works.** In 1.13 the microphone couldn't be opened.
- **Stereo recordings whose two channels cancel each other out** are no longer transcribed as silence.
- One file with a very long name, or on a drive that stopped answering, no longer ends the whole batch.
- A damaged model download is always noticed and fetched again.
- Another recording of exactly the same size is no longer continued from the earlier one's progress.
- Damaged settings or a damaged line in the Library list no longer stop the app from opening.
- Pressing Enter in the Models window no longer changes the model.
- Long file names no longer push messages out of the window.
- Marking a moment when the recording is missing marks the selected line, not 0:00, and removing one of two marks at the
  same time leaves the other.
- A mistyped email address no longer keeps a problem report from being sent, and the same error happening over and over no
  longer keeps opening the problem window. The Mac app keeps a log, so its reports can say what went wrong.
- Ollama and LM Studio on this computer are reached directly when the system uses a proxy.
- The hidden "._" files a Mac leaves on USB sticks are ignored.

## [1.13.0] - 2026-12-23

### Added
- **Transcriptor for Mac.** A native app for macOS 14 Sonoma or later, for Apple Silicon and for Intel Macs, with
  everything the Windows app does. Open the disk image and drag Transcriptor onto Applications.
- **Records calls on a Mac too.** *Online call* and *Computer sound* record what the Mac plays, without extra software,
  once you allow it in *System Settings → Privacy & Security*. Only the sound is recorded, never the screen.
- **At home on the Mac**: a menu bar with every command, the shortcuts Mac users expect (⌘, ⇧, ⌥), recordings dropped on
  the Dock icon or opened with *Open With*, the Finder, your accent colour, Reduce Motion, and API keys in the keychain.
- The assistant on your computer runs on the graphics chip of Apple Silicon Macs.

The Mac app isn't signed by Apple yet, so macOS asks you to allow it the first time: *System Settings → Privacy &
Security → Open Anyway*.

### Changed
- **While you record, the text gets the whole window**; the empty queue and *Start* wait until you stop.
- In the Library, a transcript's title stays beside the back arrow, with its buttons evenly spaced.
- The Translation tab highlights the line being played, and every row is as tall as its text.

### Fixed
- Switching between light and dark no longer resets the transcript's text size.

## [1.12.0] - 2026-12-23

### Added
- **Corrections survive a crash.** What you typed and hadn't saved is back the next time you open the transcript.
- **The Record window shows that you are heard**: a level bar for the chosen microphone, before you start.
- **Export for MAXQDA, ATLAS.ti and f4**: an interview with its speakers and times, ready to code.
- **Speakers in their own colours**, and a wider column when their names are long.
- **Delete a line** from its right-click menu; undo brings it back.
- `F1` shows every shortcut; `Ctrl+V` adds copied files or a copied video link.
- A finished file says so, with an **Open** button; clicking the Windows notification opens it too.

### Improved
- **Recordings are sturdier.** A microphone or headphones that stop answering are picked up again, the computer's sound
  is followed when it moves to other headphones, marks are written as you go, and a slow disk no longer costs sound.
- **Saving never stops halfway.** If Word or another program holds one of the files, the others are saved and the app
  names the one that wasn't. A transcript changed in another program is kept beside yours instead of overwritten.
- **Downloads carry on where they stopped** after a weak connection, and are checked when they arrive.
- Finished files are in the Library at once, and *Start* leaves files that are already done alone.
- Opening Transcriptor a second time brings the open window forward instead of starting another one.
- Persian and Arabic lines sit on the right-hand side, and lines stay a comfortable length in a wide window.
- **Keyboard and screen readers**: a clear ring shows where the keyboard is, everything can be reached with it, buttons
  have names, colours have enough contrast, and animations stop when Windows is set to show none.
- Long transcripts are edited faster, and questions to a Library of thousands of recordings are answered sooner.
- **Summaries you can rely on more**: speakers appear under the names you gave them, a decision that was changed later is
  given as it ended, open questions are marked as open, and every time in a summary is checked against the transcript.
- **Stop** answers at once while the assistant works, and its memory is freed when you transcribe or leave it alone.
- Several recordings with the same name can go to one folder: each keeps its own transcript.

### Fixed
- **A damaged spot in a recording no longer ends the transcript there.** The rest is transcribed, the gap is kept in the
  times, and a note says how much was missing.
- **Translations on this computer no longer leave out sentences.**
- A summary, an answer and a translation made at the same time no longer replace one another, and a result always goes to
  the recording it was made for.
- Pressing *Stop* and asking again straight away could close the app.
- Very long recordings no longer overflow the assistant, and an answer that was cut off is never kept as if complete.
- A stopped file continues in the language and task it began with.
- A busy or damaged Library list is never overwritten.
- Sentences repeated on purpose, and numbers read aloud, are no longer removed as made-up text.
- Subtitles never overlap, fit the screen in Chinese and Japanese, and leave room for the speaker's name. Videos filmed
  with the phone upright stay upright when subtitles are drawn on them.
- Newer ChatGPT models work with the assistant, and messages about missing credit say so.
- Problem reports leave out file names with spaces when you ask for that, and never contain an API key.
- Undo after saving, and emptying a line, no longer lose track of what was changed.
- Uninstalling can remove the saved API keys, and says exactly what it deletes.
- The licences of everything the download contains now come with it.

## [1.11.0] - 2026-12-23

### Added
- **A new look.** A bar on the left leads to *Transcribe*, *Library*, *Ask*, *Record* and *Settings*, with calmer
  colours, clearer text and more room for what you are reading.
- **A start page**: drop files, record, paste a video link or add a folder, and go back to your latest transcripts.
- **Quality, language, formats and folder beside Start**, to change for the next run without opening Settings.
- **Settings on a full page**, in sections, with a search box that finds any setting by what it does.

### Improved
- The Library shows its folder list and buttons only when they are useful, and *Ask* has the whole window.
- Summaries and answers are easier to read, with smaller headings and more space between lines.
- **Speaker labels**: when two people talk within one line, the line is split where the voice changes, so each keeps
  their own words.

## [1.10.0] - 2026-12-23

### Added
- **Ask your Library**: one question to all your recordings, answered with links that play the exact moment. *Find*
  shows the matching moments without a written answer.
- **Search by meaning**, also across languages: ask in English and find what was said in an Italian lecture. It runs
  on your computer (a 135 MB download, the first time).
- **Folders** in the Library for a course or a project; ask a question to just one of them. Files stay where they are.
- **Learns the names you correct.** Fix a name, an acronym or a technical term in a transcript, save, and it joins
  *Names and terms*, so the next recording gets it right. Turn it off with *Learn from my corrections* in Settings.

## [1.9.0] - 2026-12-23

### Added
- **Record lectures, meetings and calls.** *Record* at the top records the microphone, the computer's sound (Zoom,
  Teams, a webinar), or both at once. When you stop, the recording is transcribed with your chosen quality and lands
  in the Library like any other file.
- **Text while people speak**: grey while a sentence is going on, black once it is settled. Made on your computer.
- **You and Others**: in an online call, the transcript says who spoke, from where the sound came.
- **Mark** a moment while recording and find it flagged in the transcript; **Pause** leaves a gap out.
- Recordings are written to disk as they are made: one cut off by a crash is recovered the next time the app opens.

## [1.8.3] - 2026-12-23

### Added
- **See what an online service is doing.** A panel under the live transcript shows every step while OpenAI, Gemini
  or Groq works: reading the recording, how much has been uploaded, and the service transcribing, with a progress
  bar, the part it is on and the time spent. If the connection drops, it says so and counts down to the next try.
- **Gemini's text appears as it is written**, in grey, and turns black once its part is complete.

### Changed
- OpenAI and Groq get shorter parts (three and five minutes instead of ten), so the first text arrives sooner.
- **Stop** takes effect at once instead of waiting for the online service to answer.

## [1.8.2] - 2026-12-17

### Fixed
- **Google Gemini stopped working** with "doesn't offer that model to your account" for both models in Settings:
  Google shut down Gemini 2.5 Flash and Pro on 1 December 2026. The list now offers *Gemini Flash* and *Gemini Pro*
  using Google's own "latest" names, which always point to a current model, plus Gemini 3.8 Flash. A choice saved
  for a retired model moves to the current default by itself, and if Google retires a model later, the app asks
  Google which models the key can use and carries on with the closest current one.
- Gemini 3 models are no longer forced to temperature 0, which Google advises against.
- The Assistant with Gemini uses the current Flash model when its saved model was retired.

### Added
- **Find models** next to the online model list: asks the service which models your key can use and lists them,
  best for transcribing first.

### Changed
- Online error messages now quote the service's own explanation and tell more cases apart: a free key's limit per
  minute or per day (no longer mistaken for "no credit"), a key that isn't valid, a key not allowed to use the
  service, a region where it isn't offered, and a model that was retired.

## [1.8.1] - 2026-12-16

### Fixed
- **Transcribing online with Google Gemini** failed at once with "URL can't contain control characters": the model's
  shown name ("Gemini 2.5 Flash") was saved instead of its id (gemini-2.5-flash). The id is now saved, and a name
  saved by 1.8.0 is repaired when the settings load.
- When an online service couldn't be used, the run stopped with "TypeError: BatchRunner._emit() got multiple values
  for argument 'kind'" instead of the service's own message and the offer to **Finish on this computer**.
- **Report a problem**: sending tries again once after a dropped connection, and a failure now says why (cut off,
  no answer in time, a certificate problem). The message under the report no longer runs over the report box.

## [1.8.0] - 2026-12-16

### Added
- **Transcribe online with your own account**: OpenAI (Whisper), Google Gemini or Groq, for a slow computer or when
  you'd rather not download a model. Choose it in *Settings → Transcribe with*. It is off until you choose it, a
  notice explains that the audio is uploaded before the first time, and keys stay in Windows Credential Manager.
  OpenAI and Groq time every word, so clicking a word, subtitles and uncertain words work as usual; Gemini times
  each line.
- Right-click a file in the queue › **Transcribe with** to keep one recording on your computer, or send just one
  online. Each waiting file says where it will be transcribed, and the button reads **Start online** when something
  will be uploaded.
- If the online service can't be used (no internet, a wrong key, no credit, a limit reached), the run stops with
  everything so far kept, and **Finish on this computer** continues from exactly where it stopped.
- Transcripts made online show *Online · OpenAI* (or Gemini, or Groq) in the Library.
- Groq can also be used for the Assistant.
- Command line: `--online openai|gemini|groq` and `--online-model`, with the key from `OPENAI_API_KEY`,
  `GEMINI_API_KEY` or `GROQ_API_KEY`.

### Changed
- Transcriptor is now open source on GitHub, so the notice about new versions is switched on: once a day it checks
  whether a newer version is out, and offers *Download*, *Not now* or *Skip this version* (*Settings → Tell me when a
  new version is out* turns it off).

## [1.7.1] - 2026-12-08

### Fixed
- A long file name above a transcript no longer runs into the buttons beside it: it is shortened in the middle to
  fit, and the full path shows when you point at it.
- On the Translation tab, long sentences were sometimes cut off at the end of their row. Every row now grows to
  show the whole sentence, with a little more space between them.
- Stray spaces at the start or end of a live line are removed.
- A message about a transcript that couldn't be saved now points to the Library, where the History used to be.

### Changed
- New screenshots in the README showing the Library, the player, summaries, translation and Export.

## [1.7.0] - 2026-12-08

### Added
- **Models made for one language**: Japanese (Kotoba Whisper), Hebrew (ivrit.ai), Swedish (KB Whisper) and
  Persian (experimental). When *Spoken language* is set to one of them, its model is used, noticeably more accurate
  for that language; a switch right under the language turns it off. *Manage models* lists them. Command line: used
  with `-l`, or the general model with `--general-model`.
- A notice when a new version is out, with *Download*, *Not now* and *Skip this version* (switched on once the app
  is published).

### Changed
- **Translations go sentence by sentence.** Whisper cuts lines by time, often in the middle of a sentence, and a
  half sentence translated on its own can lose its meaning. Lines are now joined into whole sentences before they
  are translated, so the translation reads naturally; each sentence keeps its time.
- **The player follows your headphones.** Connect Bluetooth headphones (or unplug them) while Transcriptor is open
  and the sound moves to them straight away, without losing your place.
- The interface is ready to be translated into other languages.

## [1.6.0] - 2026-12-08

### Added
- **Export** (`Ctrl+E`) above a finished transcript: one place for every format, with your corrections and the
  speakers' names. New formats: Markdown, a **web page** that plays the recording (click a line to hear it), ASS
  and LRC subtitles, a spreadsheet (TSV), oTranscribe and ELAN.
- **A copy of a video with the subtitles burned in**, so they show in any player and on any site. Persian, Arabic
  and other scripts are drawn correctly.
- **Convert a transcript or subtitle file** from anywhere (SRT, WebVTT, ASS, LRC, JSON, TSV, oTranscribe, text or
  Word) into any format (*Add files → Convert…*).
- **The Library** (formerly History) **searches what was said** in every transcript, shows the words around each
  match and opens the transcript right at them. **Tags** label files; search `#tag` to list them.
- **Saved settings** at the top of Settings: save a set-up under a name ("Lectures", "Interviews") and switch to
  it in one click.
- Video links can **use the video's own subtitles** instead of transcribing, and can **also make a copy of the
  video with subtitles**.
- **Reduce background noise** before transcribing: turns down a steady hum, fan, hiss or room noise. Command
  line: `--denoise`.

## [1.5.0] - 2026-12-08

### Added
- **Editing tools** for a finished transcript, in the new *Edit* menu and in the menu you get by right-clicking
  a line. Every change can be undone (`Ctrl+Z`) and redone (`Ctrl+Y`), and nothing is written until you save.
  - **Words the model wasn't sure of are underlined**, so you know where to listen.
  - **Find and replace** (`Ctrl+R`).
  - **Remove filler words** such as "um", "uh", "euh" or "äh", in the recording's language.
  - **Name the speakers**, with a play button to hear who is who; the names appear in every format. Any line
    can be given to another speaker.
  - **Split and join lines**, and **adjust their times** to the moment being played or to times you type.
  - **Mark moments** with a note (`M`): a flag on the line, a mark on the time bar, and a list to jump back.
  - **Save a line, or several, as audio**: M4A, MP3 or WAV, at the recording's own quality.
  - **Check the subtitles** for lines that are too fast to read, too short or long on screen, or overlapping.
- Word timings now survive corrections: a corrected line keeps the timing of every word that is still there.

### Changed
- **Errors open a small window with "Report this problem"**, the error already filled in. Several errors at
  once are gathered in one window and reported together.
- The JSON format includes how sure the model was of each word, and speakers' names and numbers.
- The play button on finished files sits under the recording's length, with its triangle centred.

## [1.4.1] - 2026-12-08

### Fixed
- The play button on a finished file in the Queue and History no longer covers the recording's length: it sits
  centred on the right and the text makes room for it.

## [1.4.0] - 2026-12-08

### Added
- **Summary.** A finished transcript has a Summary tab: a short summary, the key points, decisions and action
  items (homework and deadlines included), and chapters whose times you can click to hear the recording from there.
  Written in the recording's own language or any other you choose. Copy it, or save it as Word, Markdown or text.
- **Ask about this recording.** Type a question under the summary and get an answer that points to the moments
  it comes from. Follow-up questions remember the conversation.
- **Translation.** A Translation tab translates the transcript into another language line by line, keeping every
  time: the line being played is marked, any line can be played, and the translation saves as Word, SRT or WebVTT
  subtitles, or text. The original can be shown beside it.
- **On this computer, or with your own AI account.** The assistant runs entirely on your computer by default
  (a Qwen3 language model through llama.cpp, Better or Standard, and Meta's NLLB-200 for translation, each
  downloaded once), or with your Claude, ChatGPT, Gemini, Ollama or LM Studio account, or any OpenAI-compatible
  service. API keys are kept in Windows Credential Manager.
- **Automatically after transcribing:** optionally summarise and translate each new transcript in the background.
- **Report a problem.** Wherever an error appears (a failed file, an unexpected error, the assistant) there is a
  *Report this problem* button, and *Settings → Report a problem* is always there. It shows exactly what will be
  sent: the error, technical details, versions, relevant settings and recent log lines, never recordings or
  transcripts. Add a note and an email for a reply; file names can be left out.
- **Easier to find the player.** Click any line of a finished file in the live transcript to open it and play from
  that line, or press the round play button that appears on finished files in the Queue and History.
- Command line: `--summary` and `--translate-to LANG`.
- `Ctrl+1`, `Ctrl+2` and `Ctrl+3` switch between the Transcript, Summary and Translation tabs.

### Changed
- **One click on the time bar jumps there**; before, it only moved when dragged.
- **The player buttons are compact**, so the time bar is longer and easier to aim at.
- **The playing line is never lost.** After scrolling away with the mouse wheel, a *Back to the playing line*
  button appears, and moving through the recording with the time bar or the 5-second buttons brings the view back
  to the line being played.

## [1.3.1] - 2026-12-08

### Fixed
- **Long recordings could fail with "Unable to allocate 1.59 GiB for an array".** Whisper analysed the whole
  recording at once, which for a lecture of an hour and a half needs well over a gigabyte of memory in one block.
  Long recordings are now transcribed ten minutes at a time, each part cut at a quiet moment so no word is split,
  with the language of the first part kept for the rest. Memory use stays small whatever the length.

## [1.3.0] - 2026-12-08

### Added
- **Listen while you correct.** Click a finished file and its transcript opens next to its recording, ready to
  play: click any word to hear the recording from that exact word. The line being played is shaded, the word being
  said is highlighted, and the view follows along. Double-click a line, or press Enter, to correct it while it keeps
  playing; Save writes the correction into every format.
- **A proper player:** play and pause (Space, or Ctrl+Space while typing), back and forward 5 seconds (Alt+← / →),
  a seek bar, repeat the current line, and speeds from 0.5× to 2× that keep the voice's natural pitch. Playback
  resumes a second before where it paused, so no words are missed.
- Find highlights what you look for in a finished transcript too, and Copy copies it.

### Changed
- **Listening along works for every new transcript, whatever formats you save as.** Before, it needed SRT, VTT,
  JSON or Timestamps; plain TXT (the default) had no timings. The app now keeps each transcript's word timings
  privately, and notices if a transcript file was edited in another program.
- There is no separate Edit mode any more: a finished transcript can always be played and corrected.
- Playback uses Qt's own media player, which reads every format Transcriptor transcribes. Older transcripts
  without timings offer to be transcribed again; a recording that was moved can be found again.

## [1.2.0] - 2026-10-27

### Added
- **One Quality choice: Fast, Balanced or Best.** It picks the model and the speed together (Small, Turbo or
  Large). Custom still lets you choose both yourself.
- **Remove made-up text** (on by default). Whisper sometimes writes subtitle credits or "Thanks for watching" over
  silence or music, or gets stuck repeating a line. Those lines are now left out, and each part of the recording is
  decoded afresh so one slip can't start a loop. Names and terms still apply to the whole recording.
- **Word and PDF transcripts.** Choose *Word* or *PDF* under Save as: a clean document with the recording's name,
  its language, length and date, then the transcript in paragraphs. Persian, Arabic and Hebrew are laid out right
  to left, and the PDF uses your system fonts for every script.
- **Speaker labels** (off by default). Marks who is talking as Speaker 1, Speaker 2… in every format: paragraphs
  in text, Word and PDF, voice tags in WebVTT, names on each turn in SRT. Set how many people speak, or let it work
  it out. Two small models (35 MB) are downloaded the first time; it runs offline after that.
- **Correct a transcript while listening.** Open a finished transcript and press *Edit*: click a time to hear
  that line, double-click a line to fix it, and *Save* writes the correction into every format it was saved as.
  The audio plays inside the app.
- **Video links.** *Add > Video link* (Ctrl+L), or drag a link from the browser: the audio of a YouTube video (or
  one from most other sites) is downloaded and added to the queue. The helper that reads links is fetched on first
  use and keeps itself up to date.
- **Watch a folder** (Settings > General). New recordings saved there are transcribed automatically while the app
  is open, including any that arrived while it was closed.
- **A short welcome on first launch:** pick the language your recordings are usually in, and Fast, Balanced or
  Best. It can be skipped.
- **Read finished transcripts in the app.** Click a finished file in the queue or in History to read it; "Back to
  live" returns to the file being transcribed.
- **Resizable panes.** Drag the gap between the queue and the transcript; double-click it to reset. The width is
  remembered.
- **Progress on the Windows taskbar button.**

### Changed
- **Subtitles are easier to read.** SRT and WebVTT cues now follow the words' own timings, keep to two lines of at
  most 42 characters and 7 seconds on screen, follow sentences, and break at commas and pauses rather than in the
  middle of a phrase.
- **New installs start on Balanced (the Turbo model)** instead of Medium: about as accurate, and much faster.
  Existing settings are kept as they were.
- **Translating into English uses the Large model** when Turbo is chosen, since Turbo can't translate.
- **Copy copies only the transcript**, without status lines.
- JSON transcripts include each word's timing when it is known.

### Fixed
- Timestamps beyond 100 minutes showed wrongly in the live transcript.

## [1.1.1] - 2026-10-27

### Fixed
- **"Could not load the Turbo model: Variable 'decoder/embeddings/weight' has an invalid payload size".** A model file
  could be the right size yet contain the wrong bytes, for example when a download resumed at the wrong position,
  and only its size was checked. Now:
  - `model.bin` is verified against the SHA-256 checksum published by Hugging Face, and fetched again if it does
    not match;
  - a resumed download must continue at exactly the right byte, otherwise that file starts over;
  - a model that fails to load is checked and repaired automatically, whatever the error says, as long as the
    graphics card is not the cause. A copy that is fine is never downloaded again.
- The app shows "Checking the model…" while it verifies a download.

## [1.1.0] - 2026-10-27

### Fixed
- **The Windows app could fail as soon as it started transcribing.** A windowed `.exe` has no console, so any
  library that printed something (such as a download progress bar) crashed with
  `'NoneType' object has no attribute 'write'`. Such output now goes to a log file, and native crashes leave a
  trace too.
- **Every file failed with "open() got an unexpected keyword argument 'metadata_errors'"** with current versions of
  the PyAV audio library. Transcriptor now decodes audio itself, compatible with old and new PyAV, and explains
  files it can't read (damaged, or without an audio track) in plain words.
- **A model download interrupted by a network change was saved as if it were complete**, and every run then failed
  with "File model.bin is incomplete". Each downloaded file is now checked against its expected size, dropped
  connections are retried automatically and resumed where they stopped, and a model only counts as downloaded
  once all its files are verified. A damaged copy left by the earlier version is repaired automatically: only the
  missing part is downloaded.
- Selected options in Settings turn bold, and the bold label could spill over both edges of its button. Buttons
  now leave room for the bold text, and the panel is a little wider.
- The drop-down arrow kept its old colour after switching between light and dark mode.

### Added
- **An installer** (`Transcriptor-x.y.z-setup.exe`): installs without administrator rights, with a Start menu
  entry, an optional desktop icon, *Send to* and *Open with* entries, and a clean uninstall that offers to
  remove downloaded models. The zip is now a true **portable** version that keeps everything in its own folder.
- **History** tab next to the queue: every transcribed file, newest first and grouped by day, with search and
  buttons to open the transcript or show it, or the original recording, in File Explorer. Right-click to transcribe
  again, rename the transcript or remove the entry. Files stay in the queue until they leave it, and each entry is
  saved the moment a file finishes, so nothing is missing even if the app is closed unexpectedly.
- **Name your transcripts**: a file name pattern in Settings (`{name}`, `{date}`, `{time}`, `{model}`, for example
  `{date} {name}`) and **Rename output…** for a single file, before or after it is transcribed. Names are made
  safe for Windows automatically.
- **Choose where transcripts go from the main screen**: the folder button next to Start switches between "next to
  the originals", recently used folders and any folder you pick, and opens the output folder.
- **Model manager** (*Settings → Manage models*): see which models are on the computer and how much space they
  use, download them ahead of time, delete them, and choose where they are kept.
- **Download progress** for models, with a working Stop. Interrupted downloads resume where they left off.
- Models already downloaded by Transcriptor 1.0 or another faster-whisper app (in the shared Hugging Face folder)
  are found and used instead of being downloaded again; the model manager shows where each one is.
- **WebVTT and JSON** output, and **several formats at once** (for example TXT and SRT in one run).
- **Translate into English** from any language.
- **Names and terms** hint, so names, places and jargon are spelled correctly.
- **Speed or accuracy** preset (Fastest, Balanced, Most accurate).
- Choice of **processor or graphics card**, and of the number of **processor threads**.
- **Find in the transcript** (`Ctrl+F`), adjustable **text size** (`Ctrl` `+`/`-`, `Ctrl`+wheel) and a
  **timestamps** on/off toggle.
- **Double-click a finished file** (or right-click → *Open transcript*) to open its transcript.
- **Keeps the computer awake** during long batches (can be turned off), and the completion notification can be
  turned off.
- All 100 languages Whisper supports in the language list.
- Model names are capitalized (Tiny, Base, Small, Medium, Turbo, Large).
- Command line: `--format` takes several formats (`-f txt,srt`), plus `--name`, `--translate`, `--prompt`,
  `--quality`, `--device`, `--threads`, `--models-dir`, `--models` and `--download`.
- Links to check for updates, report a problem and open the log folder, under *Settings → About*.

### Changed
- New downloads go to Transcriptor's own folder (`%LOCALAPPDATA%\Transcriptor\models`) instead of the shared
  Hugging Face cache, so they are easy to find, move and remove. Models already in the shared cache are still used.
- Every build is now tested on Windows by running a real transcription with the finished `.exe`, and by
  installing and uninstalling it.
- Settings are reorganised into Transcription, Output, Speed, General and Appearance, and are saved atomically.

## [1.0.0] - 2026-10-09

First public release.

### Added
- Desktop app built on Qt (PySide6) with a Windows 11 Fluent design, light / dark / system themes and a configurable accent colour.
- Live, editable queue: add, remove and drag-to-reorder files while transcription is running.
- Live transcript with right-to-left support for Persian, Arabic and Hebrew.
- Stop and resume: a stopped file continues from the exact timestamp where it left off, even after restarting the app (`.resume.jsonl` progress file, "Paused at" queue state, Resume button, "Restart from the beginning").
- Crash-safe output: every segment is flushed to a `.partial` file immediately.
- Three output formats (paragraph text, timestamps, SRT) with distinct file names.
- Recursive folder scan, drag-and-drop from Explorer, desktop notification on completion.
- Command-line interface (`transcriptor-cli`).
- Windows `.exe` build via PyInstaller and a GitHub Actions release workflow.

### Fixed
- A graphics card without the NVIDIA CUDA libraries (error `cublas64_12.dll is not found`) made every file fail. The GPU is now tested before use, and any GPU failure, even part-way through a file, switches to the CPU and carries on from the same point.
- A false "The file changed since it was paused" message for files that had no real saved progress, or whose timestamp was only touched by OneDrive. Only a real size change now counts.

### Changed
- Transcription now uses faster-whisper (int8 on CPU), several times faster than the reference Whisper implementation.
- "Skip silence" is off by default so that no speech is dropped.

[1.11.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.11.0
[1.10.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.10.0
[1.9.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.9.0
[1.8.3]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.8.3
[1.8.2]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.8.2
[1.8.1]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.8.1
[1.8.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.8.0
[1.7.1]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.7.1
[1.7.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.7.0
[1.6.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.6.0
[1.5.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.5.0
[1.4.1]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.4.1
[1.4.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.4.0
[1.3.1]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.3.1
[1.3.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.3.0
[1.2.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.2.0
[1.1.1]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.1.1
[1.1.0]: https://github.com/amirusfkhni/Transcriptor/releases/tag/v1.1.0
[1.0.0]: https://github.com/amirusfkhni/Transcriptor/commits/v1.0.0
