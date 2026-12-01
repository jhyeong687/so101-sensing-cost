"""Commission an explicitly selected UMIK-1 and MLX90640 on the same host."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import queue
import threading
import time
import wave

import numpy as np

RATE = 48_000


def microphone(sd, query, forced_index):
    matches = [(i, info) for i, info in enumerate(sd.query_devices())
               if info["max_input_channels"] > 0 and query.casefold() in info["name"].casefold()
               and (forced_index is None or i == forced_index)]
    if len(matches) != 1:
        raise ValueError("Select exactly one input with --mic and optionally --device-index. See --list-audio")
    index, device = matches[0]
    for count in (1, 2):
        if count > device["max_input_channels"]:
            continue
        try:
            sd.check_input_settings(device=index, channels=count, samplerate=RATE, dtype="float32")
            return index, device, count
        except sd.PortAudioError:
            continue
    raise ValueError("Selected device does not accept 48 kHz mono or stereo input")


def packed_pcm24(samples):
    values = np.rint(np.clip(samples, -1., 1.) * (2**23 - 1)).astype(np.int32)
    data = np.column_stack([(values >> n) & 255 for n in (0, 8, 16)])
    return data.astype(np.uint8).tobytes()


def run(args, sd):
    import board
    import adafruit_mlx90640 as mlx

    index, device, channels = microphone(sd, args.mic, args.device_index)
    bus = board.I2C()
    try:
        thermal = mlx.MLX90640(bus)
        thermal.refresh_rate = mlx.RefreshRate.REFRESH_8_HZ
        record(args, sd, index, device, channels, thermal)
    finally:
        bus.deinit()


def record(args, sd, index, device, channels, thermal):
    args.out.mkdir(parents=True, exist_ok=False)
    q = queue.SimpleQueue()
    write_errors = []
    frame_starts, frame_ends, thermal_images, errors = [], [], [], []
    stream_issues = []
    profile = {"kind": "physical commissioning", "status": "recording", "audio_device": device["name"],
               "portaudio_device_index": index, "input_channels": channels, "saved_channel": 0,
               "audio_hz": RATE, "thermal_serial": list(thermal.serial_number),
               "mlx_subpage_rate_setting_hz": 8, "monotonic_epoch_ns": time.monotonic_ns(),
               "packages": {name: importlib.metadata.version(name) for name in
                            ("sounddevice", "adafruit-circuitpython-mlx90640", "Adafruit-Blinka")}}
    if args.mic_calibration:
        profile["mic_calibration_filename"] = args.mic_calibration.name
        profile["mic_calibration_sha256"] = hashlib.sha256(args.mic_calibration.read_bytes()).hexdigest()
    if args.gain_note:
        profile["input_gain_setting"] = args.gain_note
    metadata = args.out / "capture.json"
    metadata.write_text(json.dumps(profile, indent=2))
    epoch = profile["monotonic_epoch_ns"]

    def callback(indata, count, stamps, status):
        q.put((time.monotonic_ns(), stamps.inputBufferAdcTime, stamps.currentTime,
               str(status), indata[:count, 0].copy()))

    def write_audio():
        try:
            cursor = 0
            with wave.open(str(args.out / "audio.wav"), "wb") as output, (args.out / "audio-timing.jsonl").open("w") as log:
                output.setparams((1, 3, RATE, 0, "NONE", "not compressed"))
                while True:
                    block = q.get()
                    if block is None:
                        break
                    host_ns, adc, current, status, samples = block
                    row = {"first_sample": cursor, "count": len(samples), "host_callback_s": (host_ns-epoch)*1e-9,
                           "pa_adc_s": adc, "pa_current_s": current, "status": status,
                           "first_sample_host_estimate_s": ((host_ns-epoch)*1e-9 + adc-current)
                           if adc > 0 and current > 0 else None}
                    if status:
                        stream_issues.append({"first_sample": cursor, "status": status})
                    if np.any(abs(samples) >= .99999):
                        stream_issues.append({"first_sample": cursor, "status": "full-scale samples"})
                    output.writeframesraw(packed_pcm24(samples))
                    log.write(json.dumps(row) + "\n")
                    cursor += len(samples)
            profile["audio_samples"] = cursor
        except Exception as exc:
            write_errors.append(repr(exc))

    writer = threading.Thread(target=write_audio, daemon=True)
    writer.start()
    interrupted = False
    try:
        with sd.InputStream(device=index, channels=channels, samplerate=RATE, dtype="float32",
                            blocksize=0, callback=callback):
            deadline = time.monotonic() + args.seconds
            pixels = [0.] * 768
            while time.monotonic() < deadline:
                start = time.monotonic_ns()
                try:
                    thermal.getFrame(pixels)
                except (ValueError, RuntimeError, OSError) as exc:
                    errors.append({"t_s": (time.monotonic_ns()-epoch)*1e-9, "error": str(exc)})
                    time.sleep(.025)
                    continue
                end = time.monotonic_ns()
                image = np.array(pixels, dtype=np.float32).reshape(24, 32)
                if not np.isfinite(image).all():
                    errors.append({"t_s": (end-epoch)*1e-9, "error": "invalid thermal pixels"})
                    continue
                frame_starts.append((start - epoch)*1e-9)
                frame_ends.append((end - epoch)*1e-9)
                thermal_images.append(image)
    except BaseException:
        interrupted = True
        raise
    finally:
        q.put(None)
        writer.join()
        np.savez_compressed(args.out / "thermal.npz", read_start_s=frame_starts, read_end_s=frame_ends,
                            apparent_C=np.asarray(thermal_images, dtype=np.float32).reshape(-1, 24, 32))
        good = bool(thermal_images) and bool(profile.get("audio_samples")) and not (errors or write_errors or interrupted or stream_issues)
        profile.update(status="completed" if good else "check_capture", thermal_frames=len(thermal_images),
                       thermal_read_errors=errors, audio_write_errors=write_errors, audio_issues=stream_issues)
        metadata.write_text(json.dumps(profile, indent=2)+"\n")
    if profile["status"] != "completed":
        raise SystemExit("Partial capture saved. Inspect capture.json before use.")
    print(f"Saved {len(thermal_images)} thermal frames and the synchronized audio block log to {args.out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-audio", action="store_true")
    parser.add_argument("--mic", help="Explicit input device name or unique substring")
    parser.add_argument("--mic-calibration", type=Path, help="Record hash and basename of the UMIK calibration file")
    parser.add_argument("--gain-note", help="Record the host input gain used on this capture")
    parser.add_argument("--device-index", type=int, help="Disambiguate identical names")
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--out", type=Path, help="A new directory for the physical recording")
    args = parser.parse_args()
    if not args.list_audio and (not args.mic or not args.out or not np.isfinite(args.seconds) or args.seconds <= 0):
        parser.error("Capture needs --mic, --out and a positive duration")
    if args.mic_calibration and not args.mic_calibration.is_file():
        parser.error("--mic-calibration must be a readable file")
    import sounddevice as sd
    if args.list_audio:
        for i, info in enumerate(sd.query_devices()):
            if info["max_input_channels"] > 0:
                print(f"{i:3d}   {info['name']}   ({info['max_input_channels']} input channels)")
        return
    run(args, sd)


if __name__ == "__main__":
    main()
