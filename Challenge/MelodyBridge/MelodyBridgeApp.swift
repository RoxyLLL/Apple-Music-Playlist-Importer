import SwiftUI

@main
struct MelodyBridgeApp: App {
    var body: some Scene {
        WindowGroup { Journey().preferredColorScheme(.light) }
    }
}

struct Primary: View {
    let text: String
    let symbol: String
    let action: () -> Void
    init(_ text: String, _ symbol: String = "arrow.right", action: @escaping () -> Void) {
        self.text = text
        self.symbol = symbol
        self.action = action
    }
    var body: some View {
        Button(action: action) {
            HStack {
                Text(text).font(.headline)
                Spacer()
                Image(systemName: symbol).font(.headline).accessibilityHidden(true)
            }
            .foregroundStyle(Color.paper).padding(.horizontal, 22).frame(minHeight: 56)
            .background(Color.ink, in: Capsule())
        }.buttonStyle(.plain)
    }
}

struct Eyebrow: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View {
        Text(text.uppercased()).font(.caption.monospaced().weight(.bold))
            .tracking(1.5).foregroundStyle(Color.rust)
    }
}

extension View {
    func heading(_ size: CGFloat = 35) -> some View {
        self.font(.system(size: size, weight: .semibold, design: .serif))
            .tracking(-1).fixedSize(horizontal: false, vertical: true)
    }
    func copyStyle() -> some View {
        self.foregroundStyle(Color.muted).lineSpacing(3).fixedSize(horizontal: false, vertical: true)
    }
}

enum Page: Equatable { case cover, list, detail(Int), result }

struct Journey: View {
    @State private var page: Page = .cover
    @State private var session = Session()
    @State private var smart = false
    @State private var showMethod = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    private let rows = Library.matches

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                if page != .cover {
                    Button {
                        if page == .list { page = .cover } else { page = .list }
                    } label: {
                        Image(systemName: "chevron.left").frame(width: 38, height: 44)
                    }.accessibilityLabel("Back")
                }
                Image(systemName: "waveform").foregroundStyle(Color.rust).font(.title2.bold())
                Text("MelodyBridge").font(.headline.weight(.bold))
                Spacer()
                Button { showMethod = true } label: {
                    Image(systemName: "info.circle").font(.title3).frame(width: 44, height: 44)
                }.accessibilityLabel("How matching works")
            }.padding(.horizontal, 18).frame(maxWidth: 690)
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    switch page {
                    case .cover: cover
                    case .list: playlist
                    case .detail(let i):
                        Inspector(row: session.resolved(rows[i]), index: i, selected: session.selected(rows[i])) { choice in
                            if let choice { session.learn(choice, for: rows[i]) }
                            smart = true
                            page = .list
                        }
                    case .result: summary
                    }
                }
                .frame(maxWidth: 600, alignment: .leading)
                .padding(.horizontal, 24).padding(.vertical, 22)
                .frame(maxWidth: .infinity)
            }.id(page)
        }
        .background(Color.paper.ignoresSafeArea()).foregroundStyle(Color.ink).tint(Color.ink)
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.22), value: page)
        .sheet(isPresented: $showMethod) { Method() }
    }

    @ViewBuilder private var cover: some View {
        Record().frame(maxWidth: 358).frame(maxWidth: .infinity).padding(.vertical, 8)
            .shadow(color: Color.ink.opacity(0.13), radius: 12, y: 8)
        Eyebrow("Side A   /   05 tracks")
        Text("One song,\ntwo names.").heading(46)
        Text("You moved a playlist across borders. “Moonlit Road” is still there, but the recording you loved has a different name. Can you find it?").copyStyle()
        Primary("Check my playlist") { smart = false; page = .list }
        Label("Fictional releases · English translations · Offline", systemImage: "opticaldisc")
            .font(.footnote).foregroundStyle(Color.muted)
    }

    @ViewBuilder private var playlist: some View {
        let pending = session.remaining
        Eyebrow("Night Lines   /   05 tracks")
        Text(smart ? (pending.isEmpty ? "All tracks linked." : "One last song.") : "Titles can mislead.").heading(31)
        Picker("Matching method", selection: $smart) {
            Text("Title only").tag(false)
            Text("With aliases").tag(true)
        }.pickerStyle(.segmented)
        Text(smart ? (pending.isEmpty ? "You taught the matcher a new title. Tap “After the Rain” to see how the tie was broken." :
            "Known aliases restore two titles. One more needs a clue from the album sleeve.") :
            "Exact titles miss two songs and pick the wrong artist for “Moonlit Road”.")
            .font(.subheadline).copyStyle()
        VStack(spacing: 0) {
            ForEach(rows.indices, id: \.self) { i in
                let row = rows[i]
                let pick = smart ? session.selected(row) : row.exact
                let wrong = !smart && pick != nil && pick?.artist != row.source.artist
                let changed = pick != nil && pick?.title != row.source.title
                Button { page = .detail(i) } label: {
                    HStack(spacing: 12) {
                        Sleeve(index: i).frame(width: 46, height: 46).clipShape(RoundedRectangle(cornerRadius: 5))
                        VStack(alignment: .leading, spacing: 4) {
                            Text(row.source.title).font(.headline)
                            Text(wrong ? "Wrong artist · \(pick?.artist ?? "")" :
                                    (pick.map { changed ? "→ " + $0.title : $0.artist } ??
                                     (smart ? "Review two candidates" : "No exact title")))
                                .font(.subheadline)
                                .foregroundStyle(wrong || pick == nil ? Color.rust : changed ? Color.pine : Color.muted)
                        }.multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                        Image(systemName: wrong || pick == nil ? "exclamationmark.circle" :
                              changed ? "link" : "checkmark.circle")
                            .foregroundStyle(wrong || pick == nil ? Color.rust : Color.pine)
                        Image(systemName: "chevron.right").font(.caption.bold()).foregroundStyle(Color.muted)
                    }.padding(.vertical, 11).contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityIdentifier("track-\(i)")
                Divider()
            }
        }
        if !smart {
            Primary("Try artist & title aliases", "sparkles") { smart = true }
        } else if let next = rows.firstIndex(where: { session.selected($0) == nil }) {
            Primary("Find the missing song") { page = .detail(next) }
        } else {
            Primary("See the restored playlist") { page = .result }
        }
    }

    @ViewBuilder private var summary: some View {
        Eyebrow("Side B   /   Night Lines")
        Text("Five songs.\nStill yours.").heading(41)
        Text("\(session.recovered) songs had different titles. Artist credits, timing and your sleeve note brought them back.").copyStyle()
        ForEach(rows.indices, id: \.self) { i in
            let row = rows[i]
            if let song = session.selected(row) {
                HStack(spacing: 12) {
                    Sleeve(index: i).frame(width: 44, height: 44).cornerRadius(5)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(song.title).font(.headline)
                        Text(song.title == row.source.title ? song.artist : "From “\(row.source.title)”")
                            .font(.footnote).foregroundStyle(Color.muted)
                    }
                    Spacer()
                    Text(song.duration).font(.footnote.monospacedDigit())
                }
            }
        }
        ShareLink(item: session.export) {
            Label("Share track list", systemImage: "square.and.arrow.up").font(.headline)
                .frame(maxWidth: .infinity, minHeight: 48).overlay(Capsule().stroke(Color.ink))
        }
        Primary("Start over", "arrow.counterclockwise") { session = Session(); smart = false; page = .cover }
    }
}

struct Method: View {
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Eyebrow("Field notes")
                Text("What counts as a match?").heading()
                Text("Title only picks the first identical title. The second pass ignores punctuation and accents, then checks a local list of known release names and artist aliases.")
                Text("A title earns 45 points, or 42 for a known translation by the same artist. Matching credits add 30. A time difference of up to 3, 6 or 8 seconds adds 15, 13 or 6. Matching editions add 10. A live/studio conflict costs 40.")
                Text("Automatic links need matching credits, title evidence, a compatible edition, a gap of at most six seconds and a lead of at least eight points over any runner-up. Scores are evidence, not probabilities.")
                Text("This five-song exercise uses fictional catalog entries and English translations. It never contacts a music service. Choices stay in memory until you restart. Sharing exports text only.").copyStyle()
                Primary("Done", "checkmark") { dismiss() }
            }.padding(26)
        }.background(Color.paper).foregroundStyle(Color.ink)
    }
}
