// SPDX-License-Identifier: Apache-2.0
// Read-only interactive session and default browser probe. Never reads window
// titles, uses Accessibility, requests TCC access, or dispatches a URL.
import AppKit
import CoreGraphics
import Foundation

let session = CGSessionCopyCurrentDictionary()
let display = CGMainDisplayID()
let ws = NSWorkspace.shared
let lookupOnly = URL(string: "http://127.0.0.1/")!
let browserURL = ws.urlForApplication(toOpen: lookupOnly)
let browserID = browserURL.flatMap { Bundle(url: $0)?.bundleIdentifier }
let family: String
switch browserID?.lowercased() {
case "com.apple.safari", "com.apple.safaritechnologypreview": family = "Safari"
case "com.google.chrome", "com.google.chrome.canary", "com.google.chrome.beta",
     "com.google.chrome.dev", "org.chromium.chromium": family = "Chrome"
case "com.microsoft.edgemac", "com.microsoft.edgemac.beta", "com.microsoft.edgemac.dev",
     "com.microsoft.edgemac.canary": family = "Edge"
case "org.mozilla.firefox", "org.mozilla.firefoxdeveloperedition", "org.mozilla.nightly": family = "Firefox"
default: family = "Other"
}
let browserApps = (browserID.map { NSRunningApplication.runningApplications(withBundleIdentifier: $0) } ?? [])
    .filter { !$0.isTerminated && !$0.isHidden && $0.activationPolicy == .regular }
let pids = Set(browserApps.map { Int($0.processIdentifier) })
let rawWindows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
let windows = rawWindows as? [[String: Any]]
let visible: [Int] = windows?.compactMap { rec in
    // Query owner ID, level and bounds only, not name or contents.
    guard let pid = rec[kCGWindowOwnerPID as String] as? Int, pids.contains(pid),
          let layer = rec[kCGWindowLayer as String] as? Int, layer == 0,
          let bounds = rec[kCGWindowBounds as String] as? [String: Any],
          let width = bounds["Width"] as? NSNumber, width.doubleValue >= 240,
          let height = bounds["Height"] as? NSNumber, height.doubleValue >= 120
    else { return nil }
    return pid
} ?? []
let id = Int(ws.frontmostApplication?.processIdentifier ?? 0)
let result: [String: Any] = [
    "interactive": session != nil && display != 0 && CGDisplayIsActive(display) != 0,
    "family": family,
    "pids": pids.sorted(),
    "visible": Array(Set(visible)).sorted(),
    "geometryAvailable": windows != nil,
    "front": pids.contains(id) ? id : 0,
]
let data = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
FileHandle.standardOutput.write(data + Data("\n".utf8))

