// Runs Telegram's TinyASR (https://github.com/dkaraush/tinyasr) for Transcriptor.
// Copyright (c) 2026 amirusfkhni. Licensed under the GNU General Public License, version 3 or later
// (see licenses/TinyASR-GPL-3.0.txt), because it contains TinyASR. Transcriptor itself is a separate
// program under the MIT licence; the two only talk through a pipe.
//
// First, on stdin: three files, each as a 4-byte little-endian length and its bytes: the voice
// detector (silero_vad.onnx), the language detector (tinylid.bin, or nothing) and the recogniser
// (.tzf, or nothing). It answers "ready <language codes>".
// Then any number of requests, each one line followed by its sound (mono, 16 kHz, 32-bit floats):
//   language <samples> <codes>             -> "language <code> <probability>" ("language - 0": no speech)
//   text <samples> <code> <beam> <words>   -> "piece [[start, end, join, text, probability], ...]" for each
//                                             piece as it is ready, "at <second>" in between, then "done"
// <words>: names and terms to expect, or "-". What can't be done is answered with "error <why>".

use std::io::{self, BufRead, Read, Write};
use tinyasr::{Files, Models, Transcription, Word, lid};

fn block(input: &mut impl Read) -> io::Result<Vec<u8>> {
    let mut size = [0u8; 4];
    input.read_exact(&mut size)?;
    let mut bytes = vec![0u8; u32::from_le_bytes(size) as usize];
    input.read_exact(&mut bytes)?;
    Ok(bytes)
}

fn sound(input: &mut impl Read, samples: usize) -> io::Result<Vec<f32>> {
    let mut bytes = vec![0u8; samples * 4];
    input.read_exact(&mut bytes)?;
    Ok(bytes.chunks_exact(4).map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]])).collect())
}

fn quoted(text: &str) -> String {
    let mut out = String::from("\"");
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn piece(words: &[Word]) -> String {
    let each: Vec<String> = words
        .iter()
        .map(|w| format!("[{:.3},{:.3},{},{},{:.3}]", w.start, w.end, w.join as u8, quoted(&w.text), w.lp.exp().min(1.0)))
        .collect();
    format!("piece [{}]", each.join(","))
}

fn main() {
    if let Err(why) = run() {
        eprintln!("{why}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let threads: usize = std::env::args().nth(1).and_then(|n| n.parse().ok()).unwrap_or(1);
    let io = |e: io::Error| e.to_string();
    let (mut input, mut out) = (io::stdin().lock(), io::stdout().lock());
    let vad = block(&mut input).map_err(io)?;
    let detector = block(&mut input).map_err(io)?;
    let detector = if detector.is_empty() {
        None
    } else {
        let mut m = lid::Model::from_bytes(&detector).map_err(|e| format!("language detector: {e}"))?;
        m.set_vad(&vad).map_err(|e| format!("voice detector: {e}"))?;
        m.set_threads(threads);
        Some(m)
    };
    let recogniser = block(&mut input).map_err(io)?;
    let models = if recogniser.is_empty() {
        None
    } else {
        let mut m = Models::load(Files { asr: &recogniser, vad: &vad }).map_err(|e| format!("invalid model: {e}"))?;
        m.set_threads(threads);
        Some(m)
    };
    drop(recogniser);
    let codes = models.as_ref().map(|m| m.langs().join(",")).unwrap_or_default();
    writeln!(out, "ready {codes}").and_then(|_| out.flush()).map_err(io)?;

    let mut line = String::new();
    loop {
        line.clear();
        if input.read_line(&mut line).map_err(io)? == 0 {
            return Ok(());
        }
        let ask: Vec<&str> = line.trim_end().splitn(5, ' ').collect();
        let samples = ask.get(1).and_then(|n| n.parse().ok()).ok_or("not a request")?;
        let pcm = sound(&mut input, samples).map_err(io)?;
        match (ask[0], &detector, &models) {
            ("language", Some(detector), _) => {
                let codes: Vec<&str> = ask.get(2).unwrap_or(&"").split(',').filter(|c| !c.is_empty()).collect();
                match detector.detect(&pcm, &codes) {
                    Some((code, p)) => writeln!(out, "language {code} {p:.3}"),
                    None => writeln!(out, "language - 0"),
                }
            }
            ("text", _, Some(models)) if ask.len() == 5 => {
                match Transcription::new(models, ask[2], ask[3].parse().unwrap_or(tinyasr::DEFAULT_BEAM)) {
                    Err(why) => writeln!(out, "error {}", why.replace('\n', " ")),
                    Ok(mut heard) => {
                        if ask[4] != "-" {
                            let names: Vec<&str> = ask[4].split(',').map(str::trim).filter(|w| !w.is_empty()).collect();
                            heard.set_context_phrases(&names, 0.0);
                        }
                        // ten seconds at a time, so that hours of sound need no second copy
                        for part in pcm.chunks(160_000) {
                            heard.push(part);
                            while let Some(words) = heard.next() {
                                writeln!(out, "{}", piece(&words)).map_err(io)?;
                            }
                            writeln!(out, "at {:.2}", heard.position()).and_then(|_| out.flush()).map_err(io)?;
                        }
                        heard.finish();
                        while let Some(words) = heard.next() {
                            writeln!(out, "{}", piece(&words)).and_then(|_| out.flush()).map_err(io)?;
                        }
                        writeln!(out, "done")
                    }
                }
            }
            _ => writeln!(out, "error not possible"),
        }
        .and_then(|_| out.flush())
        .map_err(io)?;
    }
}
