import Foundation
import CoreFoundation
import IOBluetooth

private let outputLock = NSLock()

func sendLine(_ line: String) {
    outputLock.lock()
    defer { outputLock.unlock() }
    FileHandle.standardOutput.write(Data((line + "\n").utf8))
}

final class Receiver: NSObject, IOBluetoothRFCOMMChannelDelegate {
    func rfcommChannelData(_ channel: IOBluetoothRFCOMMChannel!, data ptr: UnsafeMutableRawPointer!, length: Int) {
        guard let ptr = ptr, length > 0 else { return }
        let bytes = UnsafeRawBufferPointer(start: ptr, count: length)
        sendLine("RX " + bytes.map { String(format: "%02x", $0) }.joined())
    }
    func rfcommChannelClosed(_ channel: IOBluetoothRFCOMMChannel!) {
        sendLine("ERR Bluetooth channel closed")
    }
}

func decodeHex(_ hex: Substring) -> [UInt8]? {
    guard !hex.isEmpty, hex.utf8.count <= 8192, hex.utf8.count % 2 == 0 else { return nil }
    var bytes: [UInt8] = []
    var chars = hex.utf8.makeIterator()
    func nibble(_ c: UInt8) -> UInt8? {
        if (48...57).contains(c) { return c - 48 }
        if (97...102).contains(c) { return c - 87 }
        return nil
    }
    while let a = chars.next(), let b = chars.next() {
        guard let hi = nibble(a), let lo = nibble(b) else { return nil }
        bytes.append(hi << 4 | lo)
    }
    return bytes
}

final class LoopState: @unchecked Sendable {
    // Only accessed from the main run loop.
    var running = true
}

func run() -> Int32 {
    let args = CommandLine.arguments
    if args.count == 2 && args[1] == "list" {
        let devices = IOBluetoothDevice.pairedDevices() as? [IOBluetoothDevice] ?? []
        for d in devices {
            let name = d.name ?? ""
            let key = name.lowercased().filter { $0.isLetter || $0.isNumber }
            if key.contains("flowtoo"), let address = d.addressString { print("\(address)\t\(name)") }
        }
        return 0
    }
    guard args.count == 3, let number = UInt8(args[2]), (1...30).contains(number),
          let device = IOBluetoothDevice(addressString: args[1]) else {
        sendLine("ERR Specify a paired FlowToo Bluetooth address and channel")
        return 2
    }
    let receiver = Receiver()
    var opened: IOBluetoothRFCOMMChannel?
    let rc = device.openRFCOMMChannelSync(&opened, withChannelID: BluetoothRFCOMMChannelID(number),
                                          delegate: receiver)
    guard rc == kIOReturnSuccess, let channel = opened else {
        sendLine("ERR RFCOMM open failed (\(rc)); pair FlowToo with this Mac and disconnect Bluetooth audio or the phone's Divoom app if in use")
        return 2
    }
    defer { _ = channel.close() }
    sendLine("READY")
    let input = DispatchQueue(label: "flowtoo.stdin")
    let mainLoop = CFRunLoopGetCurrent()
    let state = LoopState()
    input.async {
        while let line = readLine() {
            CFRunLoopPerformBlock(mainLoop, CFRunLoopMode.defaultMode.rawValue) {
                guard line.hasPrefix("TX "), let bytes = decodeHex(line.dropFirst(3)) else {
                    sendLine("ERR Invalid transmit frame")
                    return
                }
                // Split at negotiated RFCOMM MTU while keeping byte order.
                let mtu = max(1, Int(channel.getMTU()))
                var start = 0
                while start < bytes.count {
                    let end = min(start + mtu, bytes.count)
                    var part = Array(bytes[start..<end])
                    let status = part.withUnsafeMutableBytes {
                        channel.writeSync($0.baseAddress, length: UInt16(end-start))
                    }
                    if status != kIOReturnSuccess {
                        sendLine("ERR RFCOMM write failed (\(status))")
                        return
                    }
                    start = end
                }
                sendLine("WROTE")
            }
            CFRunLoopWakeUp(mainLoop)
        }
        CFRunLoopPerformBlock(mainLoop, CFRunLoopMode.defaultMode.rawValue) { state.running = false }
        CFRunLoopWakeUp(mainLoop)
    }
    withExtendedLifetime(receiver) {
        while state.running {
            // Timer prevents a spin if the system has no run loop sources yet.
            let timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: false) { _ in }
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
            timer.invalidate()
        }
    }
    return 0
}

exit(run())
