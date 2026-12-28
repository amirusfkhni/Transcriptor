# Transcriptor user guide

[← Back to the README](../README.md)

- [Adding recordings](#adding-recordings)
- [Recording](#recording)
- [Calls and dictation](#calls-and-dictation)
- [Settings](#settings)
- [Quality and models](#quality-and-models)
- [Transcribing online](#transcribing-online)
- [Output formats](#output-formats)
- [Naming and saving transcripts](#naming-and-saving-transcripts)
- [Reading and correcting a transcript](#reading-and-correcting-a-transcript)
- [Editing tools](#editing-tools)
- [Summaries, questions and translations](#summaries-questions-and-translations)
- [Speaker labels](#speaker-labels)
- [Remembering voices](#remembering-voices)
- [Video links](#video-links)
- [Watching a folder](#watching-a-folder)
- [Stop and resume](#stop-and-resume)
- [Exporting and converting](#exporting-and-converting)
- [Library](#library)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Graphics cards](#graphics-cards)
- [Installing, updating and uninstalling](#installing-updating-and-uninstalling)
- [Updating](#updating)
- [Where things are kept](#where-things-are-kept)
- [Troubleshooting](#troubleshooting)
- [Reporting a problem](#reporting-a-problem)

## Adding recordings

- On the start page, click **Choose files** or drop them there. **Record**, **Video link** and **Folder** are below, and
  your latest transcripts under those.
- With files in the queue, click **Add files** or press `Ctrl+O`. The arrow next to it adds a whole folder (`Ctrl+Shift+O`), a folder with
  all its subfolders (`Ctrl+Shift+S`) or a [video link](#video-links) (`Ctrl+L`).
- Drag files, folders or a link from your browser onto the window.
- In File Explorer, right-click recordings and choose *Send to → Transcriptor* or *Open with → Transcriptor*.
  On a Mac, drop them on Transcriptor in the Dock, or Control-click them in the Finder and choose
  *Open With → Transcriptor*.

Supported: MP3, WAV, M4A, FLAC, OGG, OPUS, AAC, WMA, AIFF, AMR and video files (MP4, MKV, MOV, WEBM, AVI, WMV and
more). No extra software is needed.

The queue is live: add, remove and drag files into a new order while it works. The next file is always taken from
the list as it is at that moment. Right-click a file for more: run it next or last, rename its transcript, restart it
from the beginning, show it in File Explorer (the Finder on a Mac).

## Recording

Press **Record** at the bottom left (`Ctrl+Shift+R`) and choose what you are recording:

| Choice | What it records |
| --- | --- |
| **Lecture or interview** | The microphone: people in the same room |
| **Online call** | Your microphone and what comes out of the computer (Zoom, Teams, Meet). The transcript tells *You* from *Others*; headphones give the best result |
| **Computer sound** | Only what the computer plays: a webinar, a video, a call you just listen to |

Say something before you start: the bar under the microphone moves when you are heard.
Tell everyone they are being recorded: in many places the law requires it.

**Captions**, beside *Pause*, shows the live text in large letters in a small window that stays above your other
programs: for following a call, or for someone who hears less well. Drag it anywhere, pull its corner to resize it, and
point at it for larger or smaller text. If you share your whole screen, the others see it too.

The screen stays on while it records, so the computer doesn't go to sleep. Closing a laptop's lid still can.

**On a Mac**, macOS asks for your permission. The first time you record, allow the microphone. For *Online call* and
*Computer sound*, click **Allow it…** in the Record window and turn Transcriptor on under *System Settings → Privacy &
Security → Screen & System Audio Recording*, then open Transcriptor again if macOS asks for it. macOS counts the
computer's sound as part of the screen; Transcriptor keeps only the sound. After an update macOS may ask again: if
Transcriptor is already in that list but can't record, remove it with **−** and allow it once more.

While it records, the text appears as people speak: grey while a sentence is still going on, black once it is
settled. This is a quick preview made on your computer with a small model, downloaded once: Telegram's
(about 40 MB) when you have chosen the spoken language, otherwise a small Whisper model (145 MB). **Mark**
(`Ctrl+M`) flags a moment to come back to, and **Pause** leaves a gap out.

Press **Stop** and the recording is saved as an `.m4a` file (about 45 MB an hour, in *Documents › Transcriptor
recordings* unless you choose another folder), then transcribed again with the quality you chose in Settings. From
there it is like any other file: summary, corrections, exports, Library. If Settings is on an online service, the
recording waits in the queue until you press **Start online**: nothing is uploaded by itself.

The sound is written to disk as it is recorded. If the app or the computer crashes, the recording is found and added
to the queue the next time you open Transcriptor.

## Calls and dictation

Both are off until you turn them on in *Settings → Calls and dictation*. They work on Windows and on a Mac while
Transcriptor is open.

### Offer to record calls

When a call begins in Zoom, Teams, Webex, Slack, WhatsApp, a browser or another program, a small window in the corner
asks whether to record it:

- **Record** starts an *Online call* recording: your microphone and the other people. Tell everyone. Press **Stop**
  when the call is over.
- **Not now** leaves this call alone.
- **Never for this app** stops asking about that program. **Ask again** in Settings undoes it.

Nothing is recorded until you press **Record**. Transcriptor only looks, every few seconds, at which programs are using
the microphone. It doesn't listen, and it needs no new permission for this. A call that was already going on when you
opened Transcriptor isn't offered.

### Dictate into any program

Click where you want the text, in an email or a document, hold the shortcut, speak, and let go. The text is typed there.
The shortcut is `Ctrl+Alt+Space` on Windows and `⌃⇧Space` on a Mac; you can choose another, or press once to start and
once to stop. You can also choose the microphone and the language you speak: choosing the language is quicker than
detecting it.

The text is made on your computer with a small, quick model, downloaded once: Telegram's (about 40 MB) when you have
chosen the language, otherwise a small Whisper model (145 MB). So it is less exact than a
transcript. A small window shows when it is listening and writing. If the text can't be typed, for example because you
moved to another program or that program runs as administrator, it goes to the clipboard and the window says so. It is
never typed into Transcriptor's own fields for keys and passwords.

**On a Mac**, macOS lets a program type into others only when you allow it: click **Allow it…** and turn Transcriptor on
under *System Settings → Privacy & Security → Accessibility*. Until then the text goes to the clipboard. After an update
macOS may ask again: if Transcriptor is already in the list but can't type, remove it with **−** and allow it once more.

### Keep running when I close the window

With this on, closing the window leaves a small icon by the clock (in the menu bar on a Mac), so that calls and dictation
keep working. **Quit** in the icon's menu closes Transcriptor completely.

## Settings

The choices you change most are beside **Start**: quality, spoken language, formats and where transcripts are saved.

Everything else is in **Settings**, at the bottom left (`Ctrl+,`), in sections: Transcription, Accuracy, Files,
Calls and dictation, Assistant, General, Appearance and About. Not sure where something is? Type a word in **Search settings**, such as
*noise* or *folder*, and only the settings about it are shown.

**Saved settings**, under Transcription, switch everything in one click. Set things up for a kind of recording (say, Persian
lectures saved as SRT and Word, with speaker labels), press **Save as…** and give it a name such as "Lectures".
Pick it from the list next time; the bin deletes it.

| Setting | What it does |
| --- | --- |
| **Quality** | *Fast*, *Balanced* (recommended), *Best* or *Telegram*. See [quality and models](#quality-and-models). *Custom* lets you pick the model and the speed yourself. |
| **Spoken language** | *Auto-detect*, or the language of your recordings for slightly better results on short or noisy clips. |
| **Write the text** | In the *Same language*, or *In English* from speech in any language. |
| **Names and terms** | Words Whisper may not know, such as people, places and jargon, so they come out spelled right. When you correct a name in a transcript and save, it joins this list by itself (turn off **Learn from my corrections** to stop that). |
| **Remove made-up text** | Leaves out lines Whisper invents over silence or music, like "Thanks for watching", and stops it repeating itself. On by default. |
| **Reduce background noise** | Turns down a steady hum, fan, hiss or room noise before transcribing. Leave it off for clear recordings: Whisper copes with some noise by itself. |
| **Label speakers** | Marks who is talking. See [speaker labels](#speaker-labels). Off by default. |
| **Save as** | Any mix of TXT, Word, PDF, Timestamps, SRT, VTT and JSON. See [output formats](#output-formats). |
| **File name** | How transcripts are named. See [naming](#naming-and-saving-transcripts). |
| **Save to** | Next to each recording (default), or one folder for everything. Also on the main screen. |
| **Re-transcribe existing** | Replace transcripts that already exist instead of skipping those recordings. |
| **Run on** | *Automatic* uses an NVIDIA graphics card if it works, otherwise the processor. *Graphics chip (experimental)* appears when an Intel, AMD or Apple graphics chip is found: see [Graphics cards](#graphics-cards). |
| **Processor threads** | How many CPU cores to use. Automatic is right for almost everyone. |
| **Skip silence** | Faster on recordings with long pauses, but may drop very quiet speech. Off by default. |
| **Keep the computer awake** | Stops the computer from going to sleep in the middle of a long batch. |
| **Notify me when done** | A desktop notification when a batch finishes while the window is in the background. |
| **Watch a folder** | See [watching a folder](#watching-a-folder). |
| **Calls and dictation** | See [calls and dictation](#calls-and-dictation). All off by default. |
| **Appearance** | **Theme** (light, dark or the same as your computer), **Accent colour** and **Transcript text size**. |

Transcription settings are locked while a batch runs. Press Stop to change them.

## Quality and models

| Quality | Model | Download | Good for |
| --- | --- | --- | --- |
| **Fast** | Small | 484 MB | quick results on any computer, clear speech |
| **Balanced** (recommended) | Turbo | 1.6 GB | accurate and fast: right for most recordings |
| **Best** | Large | 3.0 GB | difficult audio: strong accents, noise, several people talking at once. Much slower |
| **Telegram** | Telegram's TinyASR | about 40 MB for a language | by far the quickest, on any computer; recordings in one language |

With *Custom* you can also choose Tiny (75 MB), Base (145 MB) or Medium (1.5 GB), and how hard it searches for the
best wording (*Fastest*, *Balanced* or *Accurate*).

Turbo can't translate, so when *Write the text* is set to *In English*, the Large model is used instead.

### Telegram's model

**Telegram** uses TinyASR, the speech recognition that Telegram published at the end of 2026. It works inside Transcriptor
like the other models: there is nothing else to install, no Telegram account, and nothing is sent to Telegram.

- It is very quick: an hour of speech takes a few minutes, even on a computer without a graphics card.
- It is very good for its size, and in some languages, Persian among them, much more accurate than Whisper. In English
  and most European languages, Turbo is still better: see [the comparison](#the-best-model-for-a-language).
- It knows 75 languages, among them Kurdish, Kyrgyz and Odia, which Whisper doesn't. Its file for your language, or
  for a few related ones, is downloaded the first time.
- It follows one language in each recording. For recordings where people switch between languages, use another quality.
- It can't write speech in English while it listens. Another model does that instead, or translate the finished transcript.

### Two models together

Two models that were built differently often make different mistakes. Turn on **Check with a second model** (*Settings →
Transcription*), and both a Whisper model and Telegram's listen to the recording, for one transcript:

- Where both heard the same words, those are written. In our comparison, about 97 of 100 of them were right.
- Where they differ, the app writes what the better model for that language heard, and underlines it with dots.
  Right-click it to see what the other model heard, and to use that instead.
- About 1 in 4 underlined words was wrong, and about half of all the mistakes were underlined. So the underlined words
  are the best place to start checking, but not the only place a mistake can be.
- **F8** goes to the next underlined word and plays it, so you check a few places rather than the whole recording.

The quality you chose decides which Whisper model works with Telegram's (with *Telegram* it is Turbo). It takes only a
little longer than the Whisper model alone. If Telegram's model doesn't know the language, one model works by itself.

### The best model for a language

For some languages another model is clearly better than the general one. Set *Spoken language* to one of these and the
better model is used, whichever quality you chose. It is downloaded the first time, and a switch right under the
language turns it off.

| Language | Model | Download |
| --- | --- | --- |
| Persian, Hindi, Kazakh, Azerbaijani, Tamil | Telegram's TinyASR | about 40 MB |
| Japanese | Kotoba Whisper | 1.4 GB |
| Hebrew | ivrit.ai Whisper | 1.5 GB |
| Swedish | KB Whisper | 2.9 GB |

Wrong words when we let both write down the same short, clear recordings (12 to 36 for each language, so take the
numbers as a guide):

| Language | Whisper Turbo | Telegram |
| --- | --- | --- |
| Persian | 25% | **8%** |
| Hindi | 27% | **9%** |
| Kazakh | 22% | **7%** |
| Azerbaijani | 21% | **9%** |
| Korean | 19% | **14%** |
| Urdu | 24% | **16%** |
| Arabic | 11% | **7%** |
| English | **4%** | 7% |
| German | **4%** | 7% |
| French | **4%** | 6% |
| Spanish | **3%** | 7% |
| Portuguese | **4%** | 9% |
| Russian | **7%** | 10% |
| Turkish | **9%** | 15% |
| Dutch | **5%** | 9% |
| Polish | **3%** | 5% |

In Indonesian, Romanian, Ukrainian and Vietnamese there was little between them.

A model is downloaded once, the first time you use it. *Settings → Manage models* shows which ones you have, lets you
download or delete them, and lets you keep them in another folder. Models you already have from another
faster-whisper app, in the shared Hugging Face folder (`%USERPROFILE%\.cache\huggingface\hub`), are used from there
without downloading them again.

## Transcribing online

Transcriptor normally works entirely on your computer. If your computer is slow, or you'd rather not download a
model, you can let an online service transcribe instead, with your own account:

| Service | What you get | Cost |
| --- | --- | --- |
| **OpenAI** | Whisper on OpenAI's servers. Every word is timed, so clicking a word, subtitles and uncertain words all work as usual | Paid per minute of audio from your API credit |
| **Google Gemini** | Good accuracy in many languages. Lines are timed, single words aren't, so subtitles are a little less precise and you click a line rather than a word to hear it | Keys from Google AI Studio include a free daily allowance |
| **Groq** | Whisper large v3, very fast. Every word is timed | A free daily allowance, then a few cents an hour |

**A chatbot subscription isn't the same thing.** ChatGPT Plus, Claude Pro and Gemini Advanced only work in those
companies' own apps. Other apps use an *API key*, which is billed separately (or, with Gemini and Groq, has a free
daily allowance). Claude isn't offered for transcribing because it can't listen to audio; it can still write
summaries and translations in the Assistant.

To start, open *Settings*, choose **Transcribe on → Online account**, pick the service, and paste your API key
(*Get a key* opens the right page). The first time you choose a service, Transcriptor tells you what will happen
and asks before anything is uploaded. Keys are kept in Windows Credential Manager (on a Mac, the keychain), the same place as the
Assistant's, never in the settings file.

While an online service is chosen, the main button reads **Start online**, and each waiting file says where it will
be transcribed. To keep a particular recording on your computer, right-click it in the queue and choose **Transcribe
with → This computer**; you can also send just one file online the same way while Settings stays on *This
computer*. Speaker labels, *Remove made-up text*, every output format and the Library work the same either way;
speaker labels are still worked out on your computer.

**If the service can't be used** (no internet, a wrong key, no credit left, or the account's limit reached),
Transcriptor stops, keeps everything transcribed so far, and offers to **Finish on this computer**, continuing from
exactly where the service stopped.

While a service works, a panel under the live transcript shows each step: reading the recording, how much has been
uploaded, and the service transcribing, with the part it is on and the time spent. Gemini's text appears in grey as it
is written and turns black once its part is complete; OpenAI and Groq send their text a part at a time. **Stop** takes
effect at once.

Long recordings are sent in parts of three to ten minutes, compressed without losing quality, so even a two-hour lecture
stays well under every service's size limit. Transcripts made online show *Online · OpenAI* (or Gemini, or Groq) in
the Library.

## Output formats

| Format | What you get |
| --- | --- |
| **TXT** | The transcript in readable paragraphs. |
| **Word** | A `.docx` document: the recording's name, its language, length and date, then the transcript. |
| **PDF** | The same as a PDF, with page numbers. |
| **Timestamps** | Every line with its start and end time: `[01:15.20 --> 01:18.90] …` |
| **SRT** and **VTT** | Subtitles for video players and editors. Each subtitle keeps to two lines of 42 characters and up to 7 seconds on screen, follows sentences and breaks at commas and pauses. |
| **JSON** | Every line with its timing, and each word's timing when known: for other programs. |

Persian, Arabic and Hebrew are laid out right to left in Word and PDF.

## Naming and saving transcripts

By default a transcript gets the recording's name: `Interview.mp3` → `Interview.txt`. To change that:

- **For every file:** *Settings → File name* takes a pattern. `{name}` is the recording's name, `{date}` today's
  date, `{time}` the time and `{model}` the model, so `{date} {name}` gives `2026-10-24 Interview.txt`. The example
  under the field updates as you type.
- **For one file:** right-click it in the queue and choose **Rename output…**. Before it is transcribed this sets
  the name it will be saved under; once it is done it renames the transcript on disk.

The folder choice beside Start says where transcripts go (*Next to originals* by default). Click it to choose
another folder, pick one you used recently, or open the output folder.

## Reading and correcting a transcript

There are three ways to open a finished file's transcript next to its recording:

- **Click any line of it in the live transcript.** It opens right there and plays from that line.
- **Press the round play button** on a finished file in the Queue or Library (it appears when you point at the
  file or select it). Press it again to pause.
- **Click the file** in the Queue or Library to open it without playing.

**Back to live** (or `Esc`) returns to the file being transcribed. When nothing is running it is just an arrow, which
closes the transcript.

**Listen along.** Click any word and the recording plays from that exact word. The line being played is shaded,
the word being said is highlighted, and the list follows along. Click a line's time to play it from its start. If
you scroll away to read elsewhere, the list stops following; **Back to the playing line** brings you back, and so
does moving through the recording with the time bar or the 5-second buttons.

| Control | What it does |
| --- | --- |
| **Play / Pause** (`Space`, or `Ctrl+Space` while typing) | Starts and stops. After a pause it resumes a second earlier, so you catch the last words again. Choose another line first and it plays from there. |
| **Back 5 s / Forward 5 s** (`Alt+←` / `Alt+→`) | Jumps back or ahead. |
| **Time bar** | Click anywhere on it to jump there, or drag. |
| **Repeat** | Plays the current line over and over, for a passage that is hard to make out. |
| **Speed** | 0.5× to 2×. Slowed down or sped up, the voice keeps its natural pitch. |

**Correct while it plays.** Double-click a line (or press `Enter` on it) to change the wording: the cursor lands
where you clicked. `Enter` keeps the change and `Esc` drops it. `Tab` keeps it and goes straight on to the next
line (`Shift+Tab`: the previous one). The recording keeps playing while you type. Corrected lines are marked with a dot until you save.

**Save** (`Ctrl+S`) writes the corrections into every format the transcript was saved as: TXT, Word, PDF, subtitles
and so on. **Discard** throws them away. If you leave a transcript with unsaved corrections, Transcriptor asks first.

**Find** (`Ctrl+F`) highlights the words you look for and jumps between the lines that have them. **Copy** copies the
transcript text.

Good to know:

- Listening along works with every transcript made by Transcriptor 1.3 or later, whatever formats you save as: the
  app keeps the timings of each word privately. Older transcripts saved only as TXT or Word have no timings; the app
  offers to **Transcribe again** so you can listen along.
- If you edit a transcript file in another program, Transcriptor notices, and reads the file as it is now.
- If the recording was moved or renamed, click **Find it…** to show the app where it is now.

## Editing tools

The **Edit** menu above a finished transcript, and the menu you get by right-clicking a line, hold the tools for
correcting it. Nothing is written to your files until you press **Save**, and every change can be undone with
**Undo** (`Ctrl+Z`) and **Redo** (`Ctrl+Y`).

| Tool | How |
| --- | --- |
| **Words the model wasn't sure of** | Underlined with dots, so you know where to listen. Click one to hear it, or press `F8` for the next. Turn it off in *Edit*. |
| **Find and replace** | `Ctrl+R`, or *Edit → Find and replace*. **Replace** changes the match being shown and goes on to the next; **Replace all** changes every one. |
| **Remove filler words** | *Edit → Remove filler words* takes out hesitations such as "um", "uh", "euh" or "äh" (in the recording's language) and tidies the commas around them. Real words such as "well" or "like" are left alone. |
| **Name the speakers** | *Edit → Name the speakers*: give Speaker 1, Speaker 2… their real names, with a play button to hear who is who. The names appear in every format. To say a line was spoken by someone else, right-click it and choose *Speaker*. |
| **Hide names** | *Edit → Hide names* saves a copy with names and places replaced. See [hiding names](#hiding-names). |
| **Split and join lines** | Right-click where a line should break and choose *Split the line here*; the time is divided where that word is said. *Join with the next line* does the opposite. |
| **Adjust the times** | Right-click a line: *Start it at* or *End it at* the moment being played, or *Adjust the times…* to type them. |
| **Mark a moment** | Press `M` (or the flag button beside the time bar) to mark the moment being played, with an optional note. A flag shows on its line and a mark on the time bar; the flag button lists them all to jump back. |
| **Highlight with labels** | Select a line (or several with Shift+click), right-click and choose *Highlight as*, or press `H`. A label such as "Night shifts" has one of six colours. See [highlights and quotes](#highlights-and-quotes). |
| **Save as audio** | Right-click a line, or select several with Shift+click, and choose *Save … as audio* for an M4A, MP3 or WAV clip at the recording's own quality. |
| **Check the subtitles** | *Edit → Check the subtitles* lists subtitles that would be hard to read: too fast, too short or long on screen, or overlapping. Double-click one to hear it. |

### Hiding names

*Edit → Hide names…* saves a **copy** of the transcript with people, places, email addresses and phone numbers replaced,
for example by *Person 1* and *[place]*. Your transcript and the recording stay as they are.

1. The window suggests what to replace: the speakers' names, words with a capital letter in the middle of a sentence,
   and anything that looks like an email address or a phone number. Untick what may stay. Select a line to see where it is said.
2. Double-click the last column to write something else. **Change** says that the selected ones are a place, an
   organisation, or all the same person. **Add** anything that is missing.
3. Choose the formats and press **Save the copy**.

Each name is replaced everywhere in the same way: *Maria*, *MARIA* and *Maria's*, in the speakers' names and in the
file's name too. **Suggestions can miss names**, and people can also be recognised by what they tell, so read the copy
through before you share it. In languages without capital letters (Persian, Arabic, Hebrew, Chinese, Japanese…) names
aren't suggested: add them yourself.

The copy holds only the transcript. The summary, the answers and the translation aren't in it, nor are your marks and
notes, and the sound isn't changed: people can still be recognised by their voice. *Also save a list of who is who*
makes a separate spreadsheet with every replacement. Keep it private.

### Highlights and quotes

Highlighted lines get their label's colour, and one passage can have several labels. *Highlight as* offers the labels you
used before, in other transcripts too; choosing one a second time takes it off. Marked moments can have a label as well.

*Edit → Highlights and quotes…* lists them all: filter by label, double-click one to hear it, change or remove it.
**Export quotes…** saves the ones listed as Word, a spreadsheet (CSV) or Markdown, grouped by label, each with its speaker,
time and note. For the quotes of several recordings together, select them in the Library, right-click and choose
**Export quotes…**.

## Summaries, questions and translations

A finished transcript has three tabs: **Transcript**, **Summary** and **Translation**. The player stays underneath, so
you can listen from anything the summary or the translation points to.

**Summary.** Press **Summarise** for a short summary, the key points, the decisions and action items (homework
and deadlines included), and chapters. Click a chapter's time to hear the recording from there. Choose the
language it is written in next to the button: its own language, or any other. **Copy** and **Save** (Word,
Markdown or text) are at the top; **Redo** makes it again. If you correct the transcript afterwards, the summary
says so and offers to **Update**.

**Ask about this recording.** Type a question in the box at the bottom, such as "What was decided about the
budget?" or "When is the exam?". The answer points to the moments it comes from: click a time to listen. Answers
are kept with the summary, and you can ask follow-up questions.

**Translation.** Choose a language and press **Translate**. The transcript is translated sentence by sentence (lines
that are parts of one sentence are joined first, so nothing is translated out of context), and every sentence keeps
its time: the one being played is marked as you listen, and clicking one plays it. Switch **Original** off to see only the
translation. **Save** writes it as Word, SRT or WebVTT subtitles, text, or text with timestamps; **Copy** copies it.
The *both languages* choices put the original and the translation together: two-language subtitles, or a Word document
with each paragraph followed by its translation.

Summaries, answers and translations are kept with the recording, so they are there the next time you open it.

### Where it runs

Choose in *Settings → Assistant*:

- **On this computer** (the default). Nothing leaves your computer. The first summary downloads a language model,
  once: **Better** (2.4 GB, clearer summaries, needs about 4 GB of free memory) or **Standard** (1.1 GB, quicker
  and lighter, but it more often mixes up details such as which amount was agreed in the end). Translation uses its own 640 MB model, downloaded the first time you translate. A summary of a
  one-hour lecture takes a few minutes on a typical laptop. Summaries in languages other than English are written
  in English and then translated, which gives more reliable results with these small models.
- **My AI account.** Uses your own account with **Claude**, **ChatGPT**, **Google Gemini**, **Ollama** or
  **LM Studio** on this computer, or any other service that speaks the OpenAI-compatible protocol. Paste your API
  key (*Get a key* opens the right page) and choose a model. Keys are kept in Windows Credential Manager (on a Mac, the keychain), never in
  the settings file. With an online service, the transcript is sent to that company when you use the assistant;
  the recording itself isn't (unless you [transcribe online](#transcribing-online)). With Claude, if a model declines a request, it is retried on another Claude model
  automatically.

### Automatically after transcribing

*Settings → Assistant* can also **Summarise new transcripts** and **Translate new transcripts** into a language of
your choice. These run in the background after each file is transcribed, one at a time, and the results are ready
when you open the transcript.

## Speaker labels

Turn on *Settings → Label speakers* to mark who is talking as Speaker 1, Speaker 2 and so on. Choose how many people
speak, or leave it on *Work it out*.

After a recording is transcribed, its voices are told apart and each line goes to whoever talks most during it. In
TXT, Word and PDF every change of speaker starts a new paragraph with their name, SRT names each turn, WebVTT uses
standard voice tags, and JSON stores the speaker of every line.

Two small models (35 MB together) are downloaded the first time. It works best with clear recordings where people
take turns. If labelling fails for any reason, the transcript is still saved, just without labels.

When two people talk within one line, the line is split where the voice changes. If you know how many people speak,
choose the number: left to work it out, the app is often one off, mostly when someone says only a few words.

## Remembering voices

The app can suggest the names of people it has heard before. This is off until you turn on *Settings → Accuracy →
Remember voices* (it appears when *Label speakers* is on).

1. Open a transcript, choose *Edit → Name the speakers* and give the names. Above the transcript the app asks whether
   to remember each voice. Nothing is remembered unless you press **Remember**. About 20 seconds of that person's
   speech are needed.
2. In later recordings, a voice that is clearly alike gets the name with a question mark, such as *Ana?*. The question
   mark is in the saved files too, so a suggestion never passes for a fact.
3. Open the transcript to check: press play to hear the voice, then **Yes** or **No**. *Yes* also makes that person's
   voiceprint better. Then press **Save** to update the files.

When the app isn't sure, it leaves *Speaker 1*. Suggestions can be wrong, mostly between people with similar voices
recorded in the same room, so check them. A voice remembered from a clear recording may not be recognised on the phone.

**Privacy.** What is kept is a voiceprint: a list of numbers that says how a voice sounds, not the sound itself. It can
still identify a person, so it is personal data, and in many countries the law protects it specially: ask people before
you remember their voice. Voiceprints stay in one file on this computer. They are never uploaded, and never part of
transcripts, exports, logs or problem reports. In *Settings → Accuracy → Remembered voices* you can rename or forget one
person, or forget everyone. When you turn the setting off, the app asks whether to delete them. If an update brings a
different voice model, the old voiceprints are deleted and the app shows who to remember again.

## Video links

Press `Ctrl+L` (or the arrow beside *Add files*, then *Video link…*), paste a link to a video on YouTube or most other video sites, and press
**Add**. You can also drag a link from your browser onto the window. Only the audio is downloaded. It goes to the
folder you chose for transcripts, or to your Downloads folder, and is then added to the queue under the video's
title.

Two options in the same window:

- **Use the video's own subtitles when it has them.** If the video's makers added subtitles, they become the
  transcript straight away, in every format you chose, without transcribing. Automatic captions are not used:
  Transcriptor's own transcript is better than those. With a *Spoken language* set in Settings, subtitles in that
  language are chosen.
- **Also make a copy of the video with the subtitles on it.** The picture is downloaded too, and when the
  transcript is ready, "… (subtitled).mp4" is saved next to the audio.

The first time, a small helper program that reads video links ([yt-dlp](https://github.com/yt-dlp/yt-dlp)) is
downloaded. It keeps itself up to date, so links keep working when sites change. Videos that need a sign-in can't be
downloaded.

## Watching a folder

Turn on *Settings → Watch a folder* and choose a folder, such as the one your recorder or phone app saves to. While
Transcriptor is open, every new recording saved there is added to the queue and transcribed by itself. Recordings
that arrived while the app was closed are picked up when you open it.

A file is only added once it has finished being written, so a recording still being copied is left alone.
Recordings that already have a transcript are skipped.

## Stop and resume

Press **Stop** at any time. The file that was running shows *Paused at 12:34*, and the main button becomes
**Resume**: it picks up at that exact second, keeping everything already done.

- It also works after closing the app or restarting the computer: add the same file again and it is recognised.
- Every line is written to disk the moment it is recognised, so a crash or power cut loses nothing finished.
- Progress is kept next to the transcript as `<file name>.resume.jsonl` (for example `talk.mp3.resume.jsonl`) and a
  readable `<name>.partial.*`. Both are removed when the file finishes.
- It goes on in the language and task it began with. To use other settings, restart it.
- Changed your mind? Right-click the file and choose **Restart from the beginning**.

## Exporting and converting

**Export** (`Ctrl+E`), above a finished transcript, saves it as it is now, with your corrections and speakers'
names, in any of these:

| Format | Good for |
| --- | --- |
| Plain text, Word, PDF | Reading, editing, printing and sharing |
| Markdown | Notes apps such as Obsidian or Notion; marked moments come along |
| **Web page** | One file that opens in any browser: click a line to hear it, and the line being played is shaded. Tick *Include the recording* to put the sound inside the page (about 3 MB for 10 minutes). |
| SRT, WebVTT, ASS | Subtitles for players, editors and Aegisub |
| LRC | Lines that light up in music players |
| Text with timestamps, Spreadsheet (TSV), JSON | Lists, Excel or Google Sheets, and programs |
| MAXQDA, ATLAS.ti, f4 | To code interviews: one paragraph per turn, with the speaker and the time |
| oTranscribe, ELAN | To carry on in oTranscribe, or for linguistic annotation |
| **Video with subtitles** | For a video: a copy with the subtitles burned into the picture, so they show everywhere, even on sites that don't take subtitle files. Choose the text size. It takes about as long as playing the video, or less. |

**Mark pauses** writes the silences into the text, as verbatim transcripts do: `(.)` for a pause under a second and
`(2 s)` for a longer one. Choose how long a pause must be to be written. It is for text, Word, PDF, Markdown, web pages
and MAXQDA/ATLAS.ti/f4, never for subtitles, and is off until you tick it. Pauses inside a line need the time of each
word; without them (after transcribing with Gemini, or where a line was reworded) only pauses between lines are marked.

On the Translation tab, Export saves the translation instead.

**Convert a transcript or subtitle file** (the arrow beside *Add files*, then *Convert a transcript or subtitle file…*) opens a transcript made anywhere (SRT, WebVTT,
ASS, LRC, JSON, TSV, oTranscribe, text or Word) and saves it as any of the formats above.

## Library

**Library**, on the left (`Ctrl+H`), lists everything you have transcribed, newest first and grouped by day.

- **Search** finds files by name, and also by what was said: type three letters or more and every transcript is
  searched, with the words around the match shown under the file. Open it and Find takes you straight to them.
  It doesn't matter how a word is written: *cafe* finds *café*, and Arabic and Persian letters, the half-space and digits
  of any script count as the same.
- **Tags**: right-click files and choose *Tags…* to label them, such as "Lectures" or "Week 3". Search `#lectures`
  to list them; tags and words combine, as in `#lectures thylakoid`.
- For any file, open the transcript file, its folder, or the original recording. Right-click for
  *Transcribe again*, *Rename transcript…*, *Tags…* and *Remove from the Library*.

Finished files are in the Library at once. They also stay in the queue while the app is open, until you
remove or clear them. Removing them from the Library never deletes transcripts.

### Folders

Right-click one or more recordings and choose **Folder…** to put them in a course or a project. A list above the
recordings then lets you show just that folder. Folders exist only in the Library: your files stay where they are.

### Ask your Library

Click **Ask** on the left and type a question, such as *What did we decide about the budget?* You get a short answer
from all your recordings (or one folder: choose it in the Library and press **Ask this folder**), and under it the places it comes from. Click one to open that transcript and
play that exact moment; **Back to answers** brings you back.

- **Ask** writes an answer with the assistant you chose in Settings. On this computer, nothing leaves it; with your
  own AI account, the passages found are sent to that company.
- **Find** only shows the matching moments. Nothing is sent anywhere.

It searches by meaning as well as by words, and across languages: *When is the exam?* finds *L'esame sarà il venti
giugno*. This uses a small model on your computer (135 MB, downloaded with the first question). The first question also
takes longer because your transcripts are read once; after that, only new and corrected ones are. Answers can be wrong,
so check the moments they point to.

## Keyboard shortcuts

On a Mac, use `⌘ Command` wherever the table says `Ctrl`, and `⌥ Option` for `Alt`. A few are different, because macOS
uses those keys itself: Library **`⇧⌘L`**, mark a moment **`⇧⌘M`**, play or pause while typing **`⌘P`**, redo **`⇧⌘Z`**,
next and previous match **`⌘G`** and **`⇧⌘G`**, all shortcuts **`⌘/`**. The menu bar and `⌘/` show them all.

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` / `Ctrl+Shift+O` / `Ctrl+Shift+S` | Add files / a folder / a folder with subfolders |
| `Ctrl+V` | Add files copied in File Explorer or the Finder, or a copied video link |
| `Ctrl+Shift+R` | Record |
| `Ctrl+M` | While recording: mark this moment |
| `Ctrl+L` | Add a video link |
| `Ctrl+Enter` | Start / Stop |
| `Ctrl+↑` / `Ctrl+↓` | Move the selected files up / down |
| `Delete` | Remove the selected files |
| `Ctrl+H` | Switch between Transcribe and Library |
| `Ctrl+F`, `F3` / `Shift+F3` | Find in the transcript, next / previous match |
| `Ctrl+=` / `Ctrl+-` / `Ctrl+0` (or `Ctrl`+wheel) | Larger / smaller / default transcript text |
| `Ctrl+,` | Settings |
| `F1` | All shortcuts on one page |
| `Esc` | Close Settings or Find, leave a finished transcript, or drop the change to a line |
| `Space` or `Ctrl+Space` / `Alt+←` / `Alt+→` | In a finished transcript: play or pause / back 5 s / forward 5 s |
| `Enter` / `Ctrl+S` | In a finished transcript: correct the selected line / save the corrections |
| `Ctrl+1` / `Ctrl+2` / `Ctrl+3` | In a finished transcript: the Transcript, Summary or Translation tab |
| `Ctrl+Z` / `Ctrl+Y` | In a finished transcript: undo / redo a change |
| `Ctrl+R` | In a finished transcript: find and replace |
| `Ctrl+E` | In a finished transcript: export |
| `M` (or `Ctrl+M`) | In a finished transcript: mark the moment being played |
| `H` | In a finished transcript: highlight the selected lines |

## Graphics cards

With *Run on: Automatic*, Transcriptor tries an NVIDIA graphics card first and keeps it only if a quick test run
works. That needs NVIDIA's CUDA 12 libraries (`cublas` and `cudnn`: install
[CUDA Toolkit 12](https://developer.nvidia.com/cuda-12-9-0-download-archive) and
[cuDNN 9 for CUDA 12](https://developer.nvidia.com/cudnn-downloads)) and enough video memory for the model. If anything is
missing it quietly uses the processor and says so, and if the card fails part-way through a file it carries on from
the same point on the processor.

### Intel, AMD and Apple graphics (experimental)

If your computer has an Intel or AMD graphics chip (Windows) or an Apple Silicon processor (Mac), *Run on* also offers
**Graphics chip (experimental)**. The chip then does the listening part of the work and the processor writes the words.
It helps most with *Balanced* (the Turbo model), where listening is about three quarters of the work, less with *Best*,
and only a little with *Fast*. Nothing extra is downloaded.

Each time a model is loaded, the chip is first tested against the processor. It is used only if its answer is right and
it is clearly faster; the first test of a model takes a little longer. If the chip stops working halfway, the processor
carries on with the same file from the same place, and the transcript says so. If anything seems wrong, go back to
*Automatic*.

With *Automatic*, a Mac always uses its processor. If transcribing is slow on an
older Intel Mac, try *Fast* quality. On Apple Silicon, the on-this-computer assistant runs on the GPU, through Metal.

## Installing, updating and uninstalling

- **Installer:** installs for your account, without administrator rights (or for everyone on the computer, if you
  choose that and have them). It adds a Start menu entry and,
  if you like, a desktop icon plus *Send to* and *Open with* entries. Uninstall from *Settings → Apps* in Windows.
- **Portable:** unzip anywhere (a USB stick works). Settings and models stay in a `data` folder next to the `.exe`.

**Updating:** Transcriptor tells you about a new version and updates itself (see [Updating](#updating)). By hand: run the new
installer over the old version; for the portable version, delete everything in the old `Transcriptor` folder except `data`,
then copy in what is in the new one. Either way your settings, Library and models are kept.

**Windows warnings:** the app isn't code-signed yet.

- *SmartScreen* says "Windows protected your PC": click **More info → Run anyway**.
- *Smart App Control*, on some new Windows 11 PCs, blocks unsigned apps without a "run anyway" button. Either
  [run from source](development.md), which uses your signed Python, or turn Smart App Control off in *Windows
  Security → App & browser control*.

### On a Mac

You need macOS 14 Sonoma or later. Download the disk image for your Mac: *apple-silicon* for an M1 chip or newer,
*intel* otherwise (Apple menu → *About This Mac* says *Chip* or *Processor*). Open it and drag Transcriptor onto
*Applications*.

**The first time you open it,** macOS says it can't check Transcriptor for malicious software, because the app isn't
signed by Apple yet:

1. Click **Done** (not *Move to Bin*).
2. Open **System Settings → Privacy & Security** and scroll down to *Security*.
3. Next to the message about Transcriptor, click **Open Anyway**, then **Open Anyway** again, and give your password.

The button is there for about an hour after you tried to open the app. After this it opens normally. After an update,
macOS asks once more.

- **Updating:** Transcriptor tells you about a new version and updates itself (see [Updating](#updating)).
- **Uninstalling:** drag Transcriptor from *Applications* to the Bin. To remove models, settings and the Library too,
  delete `~/Library/Application Support/Transcriptor`; saved API keys are in *Keychain Access* under *Transcriptor*.

### Checksums

Every release is built by the public CI workflow, and each one lists SHA-256 checksums.

## Updating

When a new version is out, a line at the bottom of the window says so. **What's new** shows the changes; **Update**
downloads the new version, checks it, installs it and opens Transcriptor again, usually within a minute or two. Nothing is
downloaded until you click. Your settings, Library and models are kept.

- If you are transcribing, recording or correcting, the update waits until you click **Restart and update**.
- **Not now** asks again the next time you open the app; **Skip this version** waits for the one after it.
- To look for yourself: *Settings → About → New versions → Check now*. To stop being told: *Settings → General → Tell me
  when a new version is out*.
- If the app was installed for all users of the computer, Windows asks for an administrator's permission.
- If an update doesn't finish, you still have the version you had. Try again, or get the new one from the
  [download page](https://github.com/amirusfkhni/Transcriptor/releases/latest) and install it over the old one.
- On a Mac the app has to be in *Applications* (or another folder you can change), not opened from the disk image.

Versions up to 1.13 can't do this yet: install 1.14 or later once by hand.

## Where things are kept

On Windows:

| What | Installed app | Portable app |
| --- | --- | --- |
| Settings, Library and logs | `%APPDATA%\Transcriptor` | `data\` next to the .exe |
| Speech models | `%LOCALAPPDATA%\Transcriptor\models` (changeable in *Manage models*) | `data\models\` |
| Speaker models and the link helper | `%LOCALAPPDATA%\Transcriptor\speakers` and `…\tools` | `data\speakers\`, `data\tools\` |
| Remembered voices, if you use them | `%LOCALAPPDATA%\Transcriptor\voices` | `data\voices\` |
| Assistant and translation models | `%LOCALAPPDATA%\Transcriptor\assistant` | `data\assistant\` |
| Summaries, answers and translations | `%LOCALAPPDATA%\Transcriptor\assistant-results` | `data\assistant-results\` |
| API keys for AI accounts | Windows Credential Manager | Windows Credential Manager |
| Transcripts | next to each recording, or the folder you chose | same |

The uninstaller offers to remove all this too: the models, remembered voices, your settings and saved API keys, and the
Library with its folders, tags, summaries, answers and translations. A models folder you chose yourself stays. Your recordings and
transcripts are never touched.

On a Mac, everything is in one folder, `~/Library/Application Support/Transcriptor` (in the Finder: *Go → Go to
Folder…*), with the same subfolders: `models`, `speakers`, `voices`, `tools`, `assistant` and `assistant-results`. API keys are in
your login keychain, and transcripts are next to each recording or in the folder you chose.

## Troubleshooting

- **A model download fails.** Check your internet connection and any firewall or proxy. A dropped connection is
  retried automatically, and an interrupted download continues where it stopped, so just press Start again. Every
  file is checked when it arrives, and a damaged model is repaired the next time it is used.
- **A note says part of the recording was missing or damaged.** The file has a broken spot, often from a copy or a
  recording that was interrupted. Everything else is transcribed and the times still match; if you have another copy of
  the recording, try that one.
- **A video link doesn't work.** Open it in your browser to check it plays without signing in. If it does, try again
  later: the link helper updates itself once a day.
- **The transcript has odd repeated lines or text during music.** Make sure *Remove made-up text* is on. For
  difficult audio, try *Best* quality.
- **The dictation shortcut does nothing.** Another program may use the same keys: choose others in *Settings → Calls and
  dictation*. Transcriptor has to be open, or *Keep running when I close the window* on.
- **Dictated text goes to the clipboard instead of being typed.** On a Mac, allow Transcriptor under *Accessibility*. On
  Windows, it can't type into programs that run as administrator.
- **A summary or translation fails with "not enough free memory".** Close other programs, or choose the
  **Standard** model in *Settings → Assistant*.
- **"Couldn't reach Ollama" (or LM Studio).** Start it first, and check the address in *Settings → Assistant*.
- **Online transcription says the key wasn't accepted, or there is no credit left.** Check the key in *Settings →
  Transcription*; for OpenAI, add credit on its billing page (a ChatGPT subscription doesn't include API use).
  Meanwhile, *Finish on this computer* continues the file without uploading anything.
- **Something else went wrong.** Details are saved to `error.log` and `transcriptor.log` in the settings folder
  (*Settings → About → Settings and log folder*). See [Reporting a problem](#reporting-a-problem).

## Reporting a problem

When something goes wrong, a small window says what happened and offers **Report this problem**: the error and
its technical details are already filled in. If several things go wrong at once, they are gathered in that one
window and reported together. You can also report from *Settings → Report a problem* at any time, or right-click
a failed file in the queue. If Transcriptor itself crashes, it offers to report that the next time you open it.

The report window shows **exactly what will be sent**: the error and its technical details, the Transcriptor and
Windows versions, the relevant settings and the last lines of the log. Your recordings, transcripts, API keys and
the *Names and terms* you typed are never included. Add a note about what you were doing and, if you'd like a
reply, your email. File names are included because they can help find the cause; untick **Include file names** to
remove them. Then press **Send**, or **Copy** or **Save** the report to send it yourself.
