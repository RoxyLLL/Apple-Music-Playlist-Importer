import Foundation

struct Track: Identifiable, Codable, Equatable {
    let id: String
    let title: String
    let artist: String
    let seconds: Int
    let edition: String
    let live: Bool

    init(_ id: String, _ title: String, _ artist: String, _ seconds: Int,
         _ edition: String, live: Bool = false) {
        self.id = id
        self.title = title
        self.artist = artist
        self.seconds = seconds
        self.edition = edition
        self.live = live
    }

    var duration: String { String(format: "%d:%02d", seconds / 60, seconds % 60) }
}

struct Evidence: Codable, Identifiable {
    let track: Track
    let title: Int
    let artist: Int
    let time: Int
    let version: Int
    var id: String { track.id }
    var points: Int { max(0, title + artist + time + version) }
    var safe: Bool { title > 0 && artist > 0 && version > 0 && time >= 13 }
}

struct Match: Identifiable, Codable {
    let source: Track
    let exact: Track?
    let candidates: [Evidence]
    let automatic: Track?
    var id: String { source.id }
}

// All names are fictional. Localized titles are shown as English glosses.
enum Library {
    static let playlist = [
        Track("road", "Moonlit Road", "Mira Vale", 222, "Japanese release"),
        Track("bay", "Saltwater", "The Low Tides", 247, "US release"),
        Track("wind", "Letters to the Wind", "Yuna Moss", 195, "Korean release"),
        Track("sun", "Daybreak", "Ferry Club", 216, "UK release"),
        Track("rain", "After the Rain", "Mira Vale", 189, "Japanese release")
    ]

    static let catalog = [
        Track("a", "The Path of the Moon", "Mira Vale", 223, "Global edition"),
        Track("b", "Moonlit Road", "Paper Avenue", 222, "US edition"),
        Track("c", "The Path of the Moon", "Mira Vale", 225, "Live in Oslo", live: true),
        Track("d", "Saltwater", "The Low Tides", 247, "Global edition"),
        Track("e", "Salt Water", "Sunlit", 221, "Acoustic EP"),
        Track("f", "Postcards in the Breeze", "Y. Moss", 194, "Global edition"),
        Track("g", "Postcards in the Breeze", "Y. Moss", 264, "Extended edit"),
        Track("h", "Daybreak", "Ferry Club", 217, "Global edition"),
        Track("i", "Daybreak", "Ferry Club", 215, "Live in Seoul", live: true),
        Track("j", "Window Seat", "Mira Vale", 189, "Platform Nine · Track 02"),
        Track("k", "Clear Skies", "Mira Vale", 190, "Platform Nine · Track 07")
    ]

    static let note = "The Japanese sleeve lists “After the Rain” as track 07 on Platform Nine. The global edition kept the track order."
    static let aliases = [
        ["Moonlit Road", "The Path of the Moon"],
        ["Letters to the Wind", "Postcards in the Breeze"]
    ]
    static let artists = [["Yuna Moss", "Y. Moss"]]
    static let matches = playlist.map { Matcher.find($0, in: catalog) }
}

enum Matcher {
    static func key(_ text: String) -> String {
        let folded = text.folding(options: [.diacriticInsensitive, .widthInsensitive, .caseInsensitive],
                                  locale: Locale(identifier: "en_US_POSIX"))
        return folded.filter { $0.isLetter || $0.isNumber }
    }

    static func related(_ lhs: String, _ rhs: String, in groups: [[String]]) -> Bool {
        let a = key(lhs), b = key(rhs)
        guard !a.isEmpty, !b.isEmpty else { return false }
        return a == b || groups.contains { group in
            let keys = group.map(key)
            return keys.contains(a) && keys.contains(b)
        }
    }

    static func score(_ source: Track, _ target: Track, learnedTitle: String? = nil) -> Evidence {
        let artist = related(source.artist, target.artist, in: Library.artists)
        let literal = !key(source.title).isEmpty && key(source.title) == key(target.title)
        // Only apply a translated title within the same artist's catalog.
        let learned = learnedTitle.map { key($0) == key(target.title) } ?? false
        let alias = artist && (learned || related(source.title, target.title, in: Library.aliases))
        let gap = abs(source.seconds - target.seconds)
        let time = min(source.seconds, target.seconds) < 5 ? 0 :
            (gap <= 3 ? 15 : gap <= 6 ? 13 : gap <= 8 ? 6 : 0)
        return Evidence(track: target, title: literal ? 45 : alias ? 42 : 0,
                        artist: artist ? 30 : 0, time: time,
                        version: source.live == target.live ? 10 : -40)
    }

    static func find(_ source: Track, in catalog: [Track], learnedTitle: String? = nil) -> Match {
        let scored: [Evidence] = catalog.map { score(source, $0, learnedTitle: learnedTitle) }
        var ranked = scored.filter { $0.title > 0 || ($0.artist > 0 && $0.time > 0) }
        ranked.sort { left, right in
            if left.points == right.points { return left.id < right.id }
            return left.points > right.points
        }
        let exact = catalog.first { !$0.title.isEmpty && $0.title == source.title }
        var automatic: Track?
        if let best = ranked.first, best.safe,
           ranked.count == 1 || best.points - ranked[1].points >= 8 {
            automatic = best.track
        }
        return Match(source: source, exact: exact, candidates: ranked, automatic: automatic)
    }
}

struct Session {
    private var titles: [String: String] = [:]
    mutating func learn(_ track: Track, for row: Match) {
        guard row.candidates.contains(where: { $0.track == track && $0.artist > 0 && $0.version > 0 })
        else { return }
        titles[row.id] = track.title
    }
    func resolved(_ row: Match) -> Match {
        guard let title = titles[row.id] else { return row }
        return Matcher.find(row.source, in: Library.catalog, learnedTitle: title)
    }
    func selected(_ row: Match) -> Track? { resolved(row).automatic }
    var remaining: [Match] { Library.matches.filter { selected($0) == nil } }
    var recovered: Int {
        Library.matches.filter { row in
            guard let pick = selected(row) else { return false }
            return Matcher.key(pick.title) != Matcher.key(row.source.title)
        }.count
    }
    var export: String {
        Library.matches.compactMap { row in
            selected(row).map { "\(row.source.title) → \($0.title) — \($0.artist) [\($0.duration)]" }
        }.joined(separator: "\n")
    }
}
