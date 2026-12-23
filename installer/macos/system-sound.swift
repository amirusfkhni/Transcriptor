// transcriptor-sound: hands the Mac's own sound (a call, a video) to Transcriptor.
//
//   transcriptor-sound check     "yes" or "no": may Transcriptor record the Mac's sound?
//   transcriptor-sound ask       the same, after asking macOS to show its question the first time
//   transcriptor-sound record    32-bit float mono samples at 48 kHz on standard output, until
//                                standard input is closed; "ready" on standard error once it runs
//
// macOS only gives out the sound of other programs through ScreenCaptureKit, as part of recording
// the screen. No picture is taken from it: the smallest one macOS allows is asked for once a
// second, and thrown away.
import CoreGraphics
import CoreMedia
import Foundation
import ScreenCaptureKit

func say(_ text: String) { FileHandle.standardError.write((text + "\n").data(using: .utf8)!) }

final class Sound: NSObject, SCStreamOutput, SCStreamDelegate {
    var stream: SCStream?

    func start() async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        guard let display = content.displays.first else {
            say("no display")
            exit(5)
        }
        let config = SCStreamConfiguration()
        config.capturesAudio = true
        config.sampleRate = 48000
        config.channelCount = 2
        config.width = 2
        config.height = 2
        config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        config.showsCursor = false
        let filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        let queue = DispatchQueue(label: "sound")
        try stream.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        try await stream.startCapture()
        self.stream = stream
        say("ready")
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, buffer.isValid, CMSampleBufferGetNumSamples(buffer) > 0 else { return }
        try? buffer.withAudioBufferList { list, _ in
            let format = buffer.formatDescription?.audioStreamBasicDescription
            guard format?.mBitsPerChannel == 32 else { return }
            let frames = CMSampleBufferGetNumSamples(buffer)
            var mono = [Float](repeating: 0, count: frames)
            let total = list.reduce(0) { $0 + Int($1.mNumberChannels) }
            for part in list {                       // one buffer per channel, or all channels in one
                guard let data = part.mData?.assumingMemoryBound(to: Float.self) else { continue }
                let channels = Int(part.mNumberChannels)
                let have = min(frames, Int(part.mDataByteSize) / 4 / max(channels, 1))
                for i in 0..<have {
                    for c in 0..<channels { mono[i] += data[i * channels + c] / Float(max(total, 1)) }
                }
            }
            mono.withUnsafeBytes { raw in
                var at = 0
                while at < raw.count {
                    let n = write(1, raw.baseAddress! + at, raw.count - at)
                    if n <= 0 { exit(0) }            // Transcriptor closed its end
                    at += n
                }
            }
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        say(error.localizedDescription)
        exit(4)
    }
}

let sound = Sound()                                  // kept until the end: the stream doesn't hold on to it
signal(SIGPIPE, SIG_IGN)
let task = CommandLine.arguments.dropFirst().first ?? ""
switch task {
case "check":
    print(CGPreflightScreenCaptureAccess() ? "yes" : "no")
case "ask":
    print(CGRequestScreenCaptureAccess() ? "yes" : "no")
case "record":
    if !CGPreflightScreenCaptureAccess() {
        say("not allowed")
        exit(3)
    }
    Task {
        do { try await sound.start() } catch {
            say(error.localizedDescription)
            exit(4)
        }
    }
    DispatchQueue.global().async {                   // end with Transcriptor, even if it crashes
        while !FileHandle.standardInput.availableData.isEmpty {}
        exit(0)
    }
    dispatchMain()
default:
    say("usage: transcriptor-sound check | ask | record")
    exit(2)
}
