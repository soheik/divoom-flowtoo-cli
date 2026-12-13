**English** | [日本語](README.ja.md)

# FlowToo CLI for Mac
A small CLI that shows text and still images on a Divoom FlowToo and changes its brightness, clock face and countdown. It talks to the device directly over Bluetooth Classic / RFCOMM, so you don't need Home Assistant, a background server or a cloud login.

## Getting started
1. Turn on the FlowToo and pair it with your Mac in System Settings → Bluetooth.
2. Run `git clone https://github.com/soheik/divoom-flowtoo-cli.git` and open the folder in Terminal. You need Python 3.10 or later and the Xcode Command Line Tools; if you don't have the latter, run `xcode-select --install`.
3. Replace `AA:…` below with **your FlowToo's address** as shown by `./flowtoo devices`. If the list is empty, check that the FlowToo is paired with this Mac. If you renamed the device, rename it back or pass its address by hand.

```sh
bash install.sh
./flowtoo devices
export FLOWTOO_MAC='AA:BB:CC:DD:EE:FF'
export PATH="$PWD:$PATH"
flowtoo brightness 30
```

If macOS asks whether Terminal may use Bluetooth, allow it. If the connection fails, make sure the FlowToo isn't your Mac's audio output; if needed, disconnect its Bluetooth audio connection but keep it paired. Close the Divoom app on your phone too, then try again. This CLI never disconnects the audio connection for you.

## Commands
```sh
flowtoo text "Task completed"
flowtoo image success.gif
flowtoo brightness 30
flowtoo clock 848
flowtoo countdown 25:00
flowtoo status
```

- `text`: wraps and centers the text, then sends it as **one still image**. If Japanese or other non-Latin text doesn't show, pass `--font /path/to/font.ttc` after `text`.
- `image`: PNG, JPEG, GIF and so on. Only the first frame of a GIF is sent. The image keeps its aspect ratio and is fitted onto a black background. It is sent at 128×128, as in the upstream implementation, not at the screen's physical resolution. How the device scales and positions it hasn't been checked on real hardware.
- `brightness`: 0 to 100.
- `clock`: selects a clock face by ID; it doesn't set the time. **It only switches to clock faces already installed on the device.** The device accepts any ID (it replies `bd 2a <ID>`), but IDs from the public catalog, such as 848 or 10, don't show unless the Divoom app has installed that face on the device. 848 is the example from the upstream README, and it didn't switch on real hardware.
- `countdown`: starts the device's timer, in minutes:seconds; 25:00 is 25 minutes. The CLI doesn't need to keep running after it sends the command.
- `status`: shows the device ID, current brightness and device settings (24-hour clock, auto power-off and so on). `--json` prints the JSON the device sent as is. It sends the device-info request (`0xbd 2b 00`) and collects the device's reports until they stop for about 0.5 seconds. It doesn't change the screen.
- `--mac` sets the address for one run and `--channel` sets the RFCOMM channel (default 1). Put these common options before the subcommand.

## Trying it without Bluetooth
```sh
flowtoo --dry-run --preview preview.png text "Task completed"
flowtoo --dry-run --preview preview.png image success.gif
flowtoo --dry-run clock 848
.venv/bin/python -m unittest discover -s tests -v
```

To tell connection problems apart from image-transfer problems, check the screen after `brightness 30` first, then after `text`. `RFCOMM write completed` only means the write succeeded, not that the screen changed. For images, the CLI waits for the device to ask for the data before sending chunks, and gives up if no request arrives. Only if you've confirmed that the device is connected and just isn't sending that request, you can try `flowtoo --send-without-request image success.gif` as an experiment.

Built on macOS 27 / Swift 6.4 and checked on a real FlowToo: `brightness`, `text`, `image`, `countdown` and `status` work (2026-12-13). As described above, `clock` only works for faces installed on the device. The CLI only changes what is shown and display settings; it doesn't touch custom pages or firmware.

## References
- [hass-divoom](https://github.com/d03n3rfr1tz3/hass-divoom/tree/7582d4fe56f75fe47834e063e7214a0b1ffcbff1): its FlowToo implementation and tests, for RGB565 big-endian pixels, Zstandard window log 16, transfer requests and resends, and the brightness, clock and timer commands. Its MIT license is included.
- [divoom-minitoo-osx](https://github.com/alvinunreal/divoom-minitoo-osx/tree/09143f565d091948317f90f0d60cabb51b86c2c4): how it connects over RFCOMM on macOS, and its published protocol notes. This CLI doesn't use the MiniToo's RGB888 media format.
- [Apple: IOBluetoothRFCOMMChannel](https://developer.apple.com/documentation/iobluetooth/iobluetoothrfcommchannel).

## Disclaimer
This is an unofficial tool, not affiliated with Divoom. "Divoom" and "FlowToo" are trademarks of Divoom. The protocol was worked out for interoperability from public implementations and the device's behavior. There's no warranty; use it at your own risk.

## License
MIT (see `LICENSE`). Parts derived from hass-divoom follow the included `LICENSE-hass-divoom.txt` (MIT).
