# Command line

[← Back to the README](../README.md)

Transcriptor also comes as a command-line tool, `transcriptor-cli`, for scripts and batch jobs. It is installed
with the Python package (see [run from source](development.md)) and uses the same engine, models and settings
as the app.

```bash
transcriptor-cli recording.mp3                          # one file, next to the recording as .txt
transcriptor-cli ./interviews -r -f srt,vtt             # a folder and its subfolders, as two kinds of subtitles
transcriptor-cli talk.mp4 --model large --lang en -o ./out
transcriptor-cli lecture.mp4 --translate --prompt "Fourier, Nyquist"
transcriptor-cli meeting.m4a --speakers --people 3 -f docx,pdf
transcriptor-cli ./calls --name "{date} {name}"         # name the transcripts with a pattern
transcriptor-cli lecture.mp4 --summary --translate-to fa -f srt   # plus a summary and Persian subtitles
OPENAI_API_KEY=sk-... transcriptor-cli talk.mp3 --online openai   # with your own OpenAI account (uploads the audio)
transcriptor-cli --models                               # which models are downloaded, and where
transcriptor-cli --download turbo                       # get a model ready for offline use
transcriptor-cli                                        # no arguments: a short interactive menu
```

## Options

| Option | Meaning |
| --- | --- |
| `paths` | Files or folders. Default: the current folder. |
| `-r`, `--recursive` | Include subfolders. |
| `-m`, `--model` | `tiny`, `base`, `small`, `medium`, `turbo` (default) or `large`. Translation uses `large` instead of `turbo`. |
| `-f`, `--format` | `txt` (default), `docx`, `pdf`, `time`, `srt`, `vtt`, `json`. Several at once: `-f txt,srt` or `-f txt -f srt`. |
| `-l`, `--lang` | The spoken language, such as `en`, `fr` or `fa`. Default: detect it. |
| `--online SERVICE` | Transcribe with your own online account instead of on this computer: `openai`, `gemini` or `groq`. The audio is uploaded to that service. The key comes from `OPENAI_API_KEY`, `GEMINI_API_KEY` or `GROQ_API_KEY`, or the one saved in the app. If the service can't be used, the progress is kept: run again without `--online` to finish on this computer. |
| `--online-model MODEL` | The online model: `whisper-1` (OpenAI), `gemini-flash-latest` (Gemini), `whisper-large-v3-turbo` (Groq) by default. |
| `-o`, `--out` | Output folder. Default: next to each recording. |
| `-n`, `--name` | File name pattern: `{name}`, `{date}`, `{time}` and `{model}` are filled in. |
| `--translate` | Write speech in any language in English. |
| `--prompt` | Names and terms that help recognition. |
| `--quality` | Search width: `fast`, `balanced` (default) or `accurate`. |
| `--two-models` | Let a Whisper model and Telegram's both listen, and follow the [better one](guide.md#two-models-together) where they differ. |
| `--speakers` | Label who is talking. Add `--people N` if you know how many people speak. |
| `--known-voices` | Like `--speakers`, and suggest the names of people whose voice is [remembered in the app](guide.md#remembering-voices). A suggested name ends in a question mark: `Ana?`. |
| `--keep-all` | Keep lines that may have been made up over silence (they are left out by default). |
| `--device` | `auto` (default), `cpu`, `cuda` (NVIDIA) or `graphics` (experimental: Intel, AMD or Apple graphics). |
| `--threads` | Processor threads. Default: automatic. |
| `--models-dir` | Where models are stored. |
| `--overwrite` | Transcribe again even when a transcript exists. |
| `--skip-silence` | Skip silent parts: faster, but may drop very quiet speech. |
| `--general-model` | With a language that has [a better model](guide.md#the-best-model-for-a-language), such as `ja` or `fa`: use the chosen model anyway. |
| `--denoise` | Turn down steady background noise (a hum, a fan, hiss) before transcribing. |
| `--summary` | Also write a summary, with key points, decisions and action items and chapters, as `<name> summary.md`. Made on this computer. |
| `--summary-model` | `better` (default, 2.4 GB) or `standard` (1.1 GB): the assistant model for `--summary`, downloaded once. |
| `--translate-to LANG` | Also translate each transcript into `LANG` (such as `fa` or `es`), saved as `<name> (Language)` in the same formats. Made on this computer. |
| `-q`, `--quiet` | Don't print the text as it is recognised. |
| `--models` | List the models and whether they are downloaded. |
| `--download MODEL` | Download a model now. |

Stopping with `Ctrl+C` keeps what was finished; running the same command again continues where it stopped.
The command ends with exit code 0 when every file worked and 1 when any failed, so scripts can tell.
